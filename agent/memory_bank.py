"""Dual-layer Memory Bank & Context Engineering Engine for Nix-Agent-2 (stdlib only).

Implements Google-style Context Engineering & Memory Bank patterns:
  1. Working Memory (Session): tracks active task goals, <current_plan> steps,
     and compressed turn summaries to prevent context rot.
  2. Long-Term Declarative Memory: persistent project/user facts & conventions
     backed by SQLite WAL + FTS5 BM25 search via UnifiedCoalaMemory.
  3. Long-Term Procedural Memory: reusable playbooks and failure->fix
     reflections (Self-Improvement Memory) backed by FTS5 BM25 search.
  4. Progressive Context Compiler: builds a per-section-budgeted context block
     without mid-XML slicing.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

try:
    from memory_fts import UnifiedCoalaMemory, _fit_tagged_block
except ImportError:  # pragma: no cover - package import fallback
    from .memory_fts import UnifiedCoalaMemory, _fit_tagged_block

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "data" / "memory_bank.db"


class MemoryBank:
    """SQLite WAL + FTS5 backed Working, Declarative, and Procedural Memory Bank."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path else DEFAULT_DB
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.fts = UnifiedCoalaMemory(self.db_path)
        self._init_tables()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=30000;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_tables(self) -> None:
        with self._lock, self._connect() as c:
            c.execute(
                """
                CREATE TABLE IF NOT EXISTS working_memory (
                    session_id TEXT PRIMARY KEY,
                    goal TEXT NOT NULL DEFAULT '',
                    plan_json TEXT NOT NULL DEFAULT '[]',
                    summary TEXT NOT NULL DEFAULT '',
                    updated_at REAL NOT NULL
                )
                """
            )
            c.execute(
                """
                CREATE TABLE IF NOT EXISTS declarative_memory (
                    namespace TEXT NOT NULL,
                    key TEXT NOT NULL,
                    value TEXT NOT NULL,
                    tags TEXT NOT NULL DEFAULT '[]',
                    confidence REAL NOT NULL DEFAULT 1.0,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (namespace, key)
                )
                """
            )
            c.execute(
                """
                CREATE TABLE IF NOT EXISTS procedural_memory (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    domain TEXT NOT NULL,
                    pattern TEXT NOT NULL,
                    root_cause TEXT NOT NULL DEFAULT '',
                    fix_recipe TEXT NOT NULL,
                    success_count INTEGER NOT NULL DEFAULT 1,
                    updated_at REAL NOT NULL
                )
                """
            )
            # Backfill FTS index once if legacy rows exist before upgrade
            fts_count = c.execute("SELECT COUNT(*) FROM coala_memory WHERE invalidated_at IS NULL").fetchone()[0]
            legacy_decl = c.execute(
                "SELECT namespace, key, value, tags, confidence FROM declarative_memory"
            ).fetchall() if fts_count == 0 else []
            legacy_proc = c.execute(
                "SELECT id, domain, pattern, root_cause, fix_recipe, success_count FROM procedural_memory"
            ).fetchall() if fts_count == 0 else []

        for r in legacy_decl:
            try:
                tags = json.loads(r["tags"] or "[]")
            except Exception:  # noqa: BLE001
                tags = []
            self.fts.upsert(
                "semantic",
                r["key"],
                r["value"],
                namespace=r["namespace"],
                tags=tags,
                confidence=float(r["confidence"]),
            )
        for r in legacy_proc:
            content = f"{r['pattern']} | {r['root_cause']} -> {r['fix_recipe']}"
            self.fts.upsert(
                "procedural",
                f"{r['domain']}::{r['pattern']}",
                content,
                namespace=r["domain"],
                tags=[r["domain"]],
                confidence=min(1.0, 0.6 + 0.1 * int(r["success_count"])),
                meta={"proc_id": r["id"]},
            )

    # ------------------------------------------------------------------ #
    # 1. Working Memory (Session Plan & Summary)
    # ------------------------------------------------------------------ #
    def update_working_memory(
        self,
        session_id: str,
        *,
        goal: str | None = None,
        plan_steps: list[dict[str, str]] | None = None,
        summary: str | None = None,
    ) -> dict[str, Any]:
        """Upsert working memory for an active session."""
        now = time.time()
        with self._lock, self._connect() as c:
            row = c.execute(
                "SELECT goal, plan_json, summary FROM working_memory WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            cur_goal = goal if goal is not None else (row["goal"] if row else "")
            cur_plan = (
                json.dumps(plan_steps, ensure_ascii=False)
                if plan_steps is not None
                else (row["plan_json"] if row else "[]")
            )
            cur_sum = summary if summary is not None else (row["summary"] if row else "")
            c.execute(
                """
                INSERT INTO working_memory (session_id, goal, plan_json, summary, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    goal = excluded.goal,
                    plan_json = excluded.plan_json,
                    summary = excluded.summary,
                    updated_at = excluded.updated_at
                """,
                (session_id, cur_goal, cur_plan, cur_sum, now),
            )
        return self.get_working_memory(session_id)

    def get_working_memory(self, session_id: str) -> dict[str, Any]:
        with self._lock, self._connect() as c:
            row = c.execute(
                "SELECT session_id, goal, plan_json, summary, updated_at FROM working_memory WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        if not row:
            return {"session_id": session_id, "goal": "", "plan": [], "summary": "", "updated_at": 0.0}
        try:
            plan = json.loads(row["plan_json"])
        except json.JSONDecodeError:
            plan = []
        return {
            "session_id": row["session_id"],
            "goal": row["goal"],
            "plan": plan,
            "summary": row["summary"],
            "updated_at": row["updated_at"],
        }

    # ------------------------------------------------------------------ #
    # 2. Declarative Memory (Facts & Conventions)
    # ------------------------------------------------------------------ #
    def set_fact(
        self,
        namespace: str,
        key: str,
        value: str,
        *,
        tags: list[str] | None = None,
        confidence: float = 1.0,
    ) -> dict[str, Any]:
        """Store or update a declarative fact and mirror it into FTS5 semantic memory."""
        now = time.time()
        tags_list = list(tags or [])
        tags_json = json.dumps(tags_list, ensure_ascii=False)
        conf = float(confidence)
        with self._lock, self._connect() as c:
            c.execute(
                """
                INSERT INTO declarative_memory (namespace, key, value, tags, confidence, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(namespace, key) DO UPDATE SET
                    value = excluded.value,
                    tags = excluded.tags,
                    confidence = excluded.confidence,
                    updated_at = excluded.updated_at
                """,
                (namespace, key, value, tags_json, conf, now),
            )
        if key and value:
            self.fts.upsert(
                "semantic",
                key,
                value,
                namespace=namespace,
                tags=tags_list,
                confidence=conf,
            )
        return {"status": "success", "namespace": namespace, "key": key, "value": value}

    def query_facts(self, namespace: str | None = None, query: str = "", limit: int = 12) -> list[dict[str, Any]]:
        """Retrieve declarative facts using FTS5 BM25 search when a query is supplied."""
        q_clean = (query or "").strip()
        if q_clean:
            hits = self.fts.search(q_clean, tier="semantic", namespace=namespace, limit=limit)
            return [
                {
                    "namespace": h["namespace"],
                    "key": h["key"],
                    "value": h["content"],
                    "tags": h["tags"],
                    "confidence": h["confidence"],
                    "updated_at": h["valid_from"],
                }
                for h in hits
            ]

        with self._lock, self._connect() as c:
            if namespace:
                rows = c.execute(
                    "SELECT namespace, key, value, tags, confidence, updated_at FROM declarative_memory "
                    "WHERE namespace = ? ORDER BY updated_at DESC LIMIT ?",
                    (namespace, max(1, limit)),
                ).fetchall()
            else:
                rows = c.execute(
                    "SELECT namespace, key, value, tags, confidence, updated_at FROM declarative_memory "
                    "ORDER BY updated_at DESC LIMIT ?",
                    (max(1, limit),),
                ).fetchall()
        return [
            {
                "namespace": r["namespace"],
                "key": r["key"],
                "value": r["value"],
                "tags": json.loads(r["tags"] or "[]"),
                "confidence": r["confidence"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    # ------------------------------------------------------------------ #
    # 3. Procedural Memory (Playbooks & Failure->Fix Reflections)
    # ------------------------------------------------------------------ #
    def record_reflection(
        self,
        domain: str,
        pattern: str,
        fix_recipe: str,
        *,
        root_cause: str = "",
    ) -> dict[str, Any]:
        """Record a reusable playbook or failure->fix reflection and mirror into FTS5."""
        now = time.time()
        with self._lock, self._connect() as c:
            existing = c.execute(
                "SELECT id, success_count FROM procedural_memory WHERE domain = ? AND pattern = ?",
                (domain, pattern),
            ).fetchone()
            if existing:
                new_count = existing["success_count"] + 1
                c.execute(
                    """
                    UPDATE procedural_memory
                    SET root_cause = ?, fix_recipe = ?, success_count = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (root_cause, fix_recipe, new_count, now, existing["id"]),
                )
                rid = existing["id"]
            else:
                new_count = 1
                cur = c.execute(
                    """
                    INSERT INTO procedural_memory (domain, pattern, root_cause, fix_recipe, success_count, updated_at)
                    VALUES (?, ?, ?, ?, 1, ?)
                    """,
                    (domain, pattern, root_cause, fix_recipe, now),
                )
                rid = cur.lastrowid

        content = f"{pattern} | {root_cause} -> {fix_recipe}" if root_cause else f"{pattern} -> {fix_recipe}"
        self.fts.upsert(
            "procedural",
            f"{domain}::{pattern}",
            content,
            namespace=domain,
            tags=[domain],
            confidence=min(1.0, 0.6 + 0.1 * new_count),
            meta={
                "proc_id": rid,
                "domain": domain,
                "pattern": pattern,
                "root_cause": root_cause,
                "fix_recipe": fix_recipe,
                "success_count": new_count,
            },
        )
        return {"status": "success", "id": rid, "domain": domain, "pattern": pattern}

    def query_reflections(self, domain: str = "", query: str = "", limit: int = 8) -> list[dict[str, Any]]:
        """Retrieve procedural lessons/reflections using FTS5 BM25 ranking when queried."""
        q_clean = (query or "").strip()
        if q_clean:
            hits = self.fts.search(
                q_clean,
                tier="procedural",
                namespace=domain or None,
                limit=limit,
            )
            out: list[dict[str, Any]] = []
            for h in hits:
                m = h.get("meta") or {}
                out.append({
                    "id": m.get("proc_id", h["id"]),
                    "domain": m.get("domain", h["namespace"]),
                    "pattern": m.get("pattern", h["key"]),
                    "root_cause": m.get("root_cause", ""),
                    "fix_recipe": m.get("fix_recipe", h["content"]),
                    "success_count": int(m.get("success_count", 1)),
                    "updated_at": h["valid_from"],
                })
            return out

        with self._lock, self._connect() as c:
            if domain:
                rows = c.execute(
                    "SELECT id, domain, pattern, root_cause, fix_recipe, success_count, updated_at "
                    "FROM procedural_memory WHERE domain = ? ORDER BY success_count DESC, updated_at DESC LIMIT ?",
                    (domain, max(1, limit)),
                ).fetchall()
            else:
                rows = c.execute(
                    "SELECT id, domain, pattern, root_cause, fix_recipe, success_count, updated_at "
                    "FROM procedural_memory ORDER BY success_count DESC, updated_at DESC LIMIT ?",
                    (max(1, limit),),
                ).fetchall()
        return [
            {
                "id": r["id"],
                "domain": r["domain"],
                "pattern": r["pattern"],
                "root_cause": r["root_cause"],
                "fix_recipe": r["fix_recipe"],
                "success_count": r["success_count"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    # ------------------------------------------------------------------ #
    # 4. Context Engineering Compiler (Per-Section Budgeted Prompt Block)
    # ------------------------------------------------------------------ #
    def compile_context_block(
        self,
        *,
        session_id: str = "",
        namespace: str = "global",
        query: str = "",
        max_chars: int = 2400,
    ) -> str:
        """Build a compact, per-section-budgeted memory context block without mid-XML slicing."""
        max_chars = max(120, int(max_chars))
        sep_reserve = 4  # "\n\n" between up to 3 sections
        usable = max_chars - sep_reserve

        plan_budget = int(usable * 0.40) if session_id else 0
        decl_budget = int(usable * (0.35 if session_id else 0.55))
        proc_budget = usable - plan_budget - decl_budget

        parts: list[str] = []

        if session_id:
            wm = self.get_working_memory(session_id)
            if wm["goal"] or wm["plan"] or wm["summary"]:
                plan_lines: list[str] = []
                if wm["goal"]:
                    plan_lines.append(f"Goal: {wm['goal']}")
                if wm["plan"]:
                    plan_lines.append("Steps:")
                    for s in wm["plan"][:8]:
                        plan_lines.append(f"  - [{s.get('status', 'pending')}] {s.get('title', '')}")
                if wm["summary"]:
                    plan_lines.append(f"Summary: {wm['summary']}")
                plan_block = _fit_tagged_block("current_plan", plan_lines, plan_budget)
                if plan_block:
                    parts.append(plan_block)
                    decl_budget += max(0, plan_budget - len(plan_block))
                else:
                    decl_budget += plan_budget
            else:
                decl_budget += plan_budget

        facts = self.query_facts(namespace=namespace, query=query, limit=6)
        if facts:
            fact_lines = [f"- {f['key']}: {f['value']}" for f in facts]
            decl_block = _fit_tagged_block("declarative_memory", fact_lines, decl_budget)
            if decl_block:
                parts.append(decl_block)
                proc_budget += max(0, decl_budget - len(decl_block))
            else:
                proc_budget += decl_budget
        else:
            proc_budget += decl_budget

        lessons = self.query_reflections(query=query, limit=5)
        if lessons:
            lesson_lines = [
                f"- [{l['domain']}] {l['pattern']} -> {l['fix_recipe']}"
                for l in lessons
            ]
            proc_block = _fit_tagged_block("procedural_memory", lesson_lines, proc_budget)
            if proc_block:
                parts.append(proc_block)

        return "\n\n".join(parts)


_DEFAULT_BANK: MemoryBank | None = None


def get_memory_bank() -> MemoryBank:
    global _DEFAULT_BANK
    if _DEFAULT_BANK is None:
        _DEFAULT_BANK = MemoryBank()
    return _DEFAULT_BANK
