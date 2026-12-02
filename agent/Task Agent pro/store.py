"""Crash-proof SQLite WAL Store for Task Agent pro (100% offline, stdlib only).

Persists:
- tasks: autonomous goal runs with full state machine & checkpointing
- steps: DAG execution steps with dependencies, retries, and outputs
- approvals: immutable HITL approval records (action_snapshot_json, decision)
- artifacts: created files, reports, and verified deliverables
- triggers: offline recurring interval, one-off, and folder-watch schedules
- memory_entries (+ FTS5 index): persistent offline cross-task knowledge
- events: structured real-time audit/progress event stream
"""

from __future__ import annotations

import contextlib
import json
import math
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional


MAX_EVENT_PAYLOAD_BYTES = 16384
MAX_MEMORY_IMPORT_BATCH = 1000
MAX_MEMORY_KEY_CHARS = 512
MAX_MEMORY_CONTENT_BYTES = 65536
MAX_MEMORY_TAGS = 64
VALID_MEMORY_LAYERS = frozenset({"working", "episodic", "semantic", "procedural"})
DEFAULT_MEMORY_LAYER = "semantic"


class TaskAgentStore:
    """Thread-safe SQLite WAL persistence engine for Task Agent pro."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._fts_enabled = False
        self._init_schema()

    @staticmethod
    def _safe_json_loads(raw: Any, default: Any) -> Any:
        if raw is None or raw == "":
            return default() if callable(default) else default
        try:
            return json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return default() if callable(default) else default

    @contextlib.contextmanager
    def _connect(self):
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, check_same_thread=False)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout=15000;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    goal TEXT NOT NULL,
                    workspace TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued',
                    mode TEXT NOT NULL DEFAULT 'autonomous_offline',
                    priority INTEGER NOT NULL DEFAULT 5,
                    plan_json TEXT NOT NULL DEFAULT '{}',
                    state_json TEXT NOT NULL DEFAULT '{}',
                    result_json TEXT NOT NULL DEFAULT '{}',
                    error TEXT DEFAULT '',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    completed_at REAL
                );

                CREATE TABLE IF NOT EXISTS steps (
                    step_id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    seq INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    tool TEXT NOT NULL,
                    args_json TEXT NOT NULL DEFAULT '{}',
                    depends_on_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    max_retries INTEGER DEFAULT NULL,
                    output_json TEXT NOT NULL DEFAULT '{}',
                    error TEXT DEFAULT '',
                    started_at REAL,
                    completed_at REAL,
                    FOREIGN KEY (task_id) REFERENCES tasks(task_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS approvals (
                    approval_id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    step_id TEXT NOT NULL,
                    tool TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    action_snapshot_json TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    approver TEXT DEFAULT '',
                    note TEXT DEFAULT '',
                    created_at REAL NOT NULL,
                    decided_at REAL,
                    FOREIGN KEY (task_id) REFERENCES tasks(task_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS artifacts (
                    artifact_id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    path TEXT NOT NULL,
                    meta_json TEXT NOT NULL DEFAULT '{}',
                    created_at REAL NOT NULL,
                    FOREIGN KEY (task_id) REFERENCES tasks(task_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS triggers (
                    trigger_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    goal TEXT NOT NULL,
                    workspace TEXT NOT NULL,
                    config_json TEXT NOT NULL DEFAULT '{}',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    last_run_at REAL,
                    next_run_at REAL,
                    run_count INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS memory_entries (
                    memory_id TEXT PRIMARY KEY,
                    namespace TEXT NOT NULL DEFAULT 'general',
                    key TEXT NOT NULL,
                    content TEXT NOT NULL,
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    memory_layer TEXT NOT NULL DEFAULT 'semantic',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    UNIQUE(namespace, key)
                );

                CREATE TABLE IF NOT EXISTS events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    level TEXT NOT NULL DEFAULT 'info',
                    kind TEXT NOT NULL,
                    message TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at REAL NOT NULL,
                    FOREIGN KEY (task_id) REFERENCES tasks(task_id) ON DELETE CASCADE
                );

                CREATE UNIQUE INDEX IF NOT EXISTS idx_memory_ns_key ON memory_entries(namespace, key);

                CREATE INDEX IF NOT EXISTS idx_steps_task ON steps(task_id, seq);
                CREATE INDEX IF NOT EXISTS idx_events_task ON events(task_id, event_id);
                CREATE INDEX IF NOT EXISTS idx_approvals_status ON approvals(status);
                """
            )
            step_cols = {r["name"] for r in conn.execute("PRAGMA table_info(steps)").fetchall()}
            if "max_retries" not in step_cols:
                conn.execute("ALTER TABLE steps ADD COLUMN max_retries INTEGER DEFAULT NULL")
            mem_cols = {r["name"] for r in conn.execute("PRAGMA table_info(memory_entries)").fetchall()}
            if "memory_layer" not in mem_cols:
                conn.execute("ALTER TABLE memory_entries ADD COLUMN memory_layer TEXT NOT NULL DEFAULT 'semantic'")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_memory_layer ON memory_entries(memory_layer)")
            try:
                conn.execute(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts
                    USING fts5(memory_id UNINDEXED, namespace, key, content);
                    """
                )
                conn.execute(
                    """
                    INSERT INTO memory_fts (memory_id, namespace, key, content)
                    SELECT m.memory_id, m.namespace, m.key, m.content
                    FROM memory_entries m
                    WHERE m.memory_id NOT IN (SELECT memory_id FROM memory_fts)
                    """
                )
                self._fts_enabled = True
            except sqlite3.OperationalError:
                self._fts_enabled = False

    # -- Tasks --
    def create_task(
        self,
        goal: str,
        workspace: str,
        *,
        task_id: Optional[str] = None,
        priority: int = 5,
        state: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        tid = task_id or f"tap_{uuid.uuid4().hex[:12]}"
        ts = time.time()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tasks (task_id, goal, workspace, status, priority, state_json, created_at, updated_at)
                VALUES (?, ?, ?, 'queued', ?, ?, ?, ?)
                """,
                (tid, goal, str(workspace), int(priority), json.dumps(state or {}), ts, ts),
            )
        self.emit_event(tid, "task_created", f"Queued offline task: {goal[:120]}")
        return self.get_task(tid) or {}

    def update_task(
        self,
        task_id: str,
        *,
        status: Optional[str] = None,
        plan: Optional[Dict[str, Any]] = None,
        state: Optional[Dict[str, Any]] = None,
        result: Optional[Dict[str, Any]] = None,
        error: Optional[str] = None,
        completed: bool = False,
    ) -> None:
        fields: List[str] = ["updated_at = ?"]
        vals: List[Any] = [time.time()]
        if status is not None:
            fields.append("status = ?")
            vals.append(status)
        if plan is not None:
            fields.append("plan_json = ?")
            vals.append(json.dumps(plan))
        if state is not None:
            fields.append("state_json = ?")
            vals.append(json.dumps(state))
        if result is not None:
            fields.append("result_json = ?")
            vals.append(json.dumps(result))
        if error is not None:
            fields.append("error = ?")
            vals.append(error)
        if completed:
            fields.append("completed_at = ?")
            vals.append(time.time())
        vals.append(task_id)
        with self._lock, self._connect() as conn:
            conn.execute(f"UPDATE tasks SET {', '.join(fields)} WHERE task_id = ?", vals)

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            if not row:
                return None
            return self._row_to_task(row)

    def list_tasks(self, status: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM tasks WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                    (status, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
            return [self._row_to_task(r) for r in rows]

    @staticmethod
    def _row_to_task(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "task_id": row["task_id"],
            "goal": row["goal"],
            "workspace": row["workspace"],
            "status": row["status"],
            "mode": row["mode"],
            "priority": row["priority"],
            "plan": TaskAgentStore._safe_json_loads(row["plan_json"], dict),
            "state": TaskAgentStore._safe_json_loads(row["state_json"], dict),
            "result": TaskAgentStore._safe_json_loads(row["result_json"], dict),
            "error": row["error"] or "",
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "completed_at": row["completed_at"],
        }

    # -- Steps --
    def replace_steps(self, task_id: str, steps: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM steps WHERE task_id = ?", (task_id,))
            out: List[Dict[str, Any]] = []
            id_map: Dict[str, str] = {}
            assigned_ids: List[str] = []
            seen_scoped: set[str] = set()
            for idx, st in enumerate(steps, start=1):
                raw_id = str(st.get("step_id") or f"s{idx}")
                base_scoped = raw_id if raw_id.startswith(f"{task_id}__") else f"{task_id}__{raw_id}"
                scoped_id = base_scoped
                if scoped_id in seen_scoped:
                    scoped_id = f"{base_scoped}_{idx}"
                    while scoped_id in seen_scoped:
                        scoped_id += "_dup"
                seen_scoped.add(scoped_id)
                id_map.setdefault(raw_id, scoped_id)
                assigned_ids.append(scoped_id)
            for idx, (st, sid) in enumerate(zip(steps, assigned_ids), start=1):
                deps = [id_map.get(str(d), str(d)) for d in (st.get("depends_on") or [])]
                raw_mr = st.get("max_retries")
                max_retries: Optional[int] = None
                if raw_mr is not None:
                    try:
                        max_retries = max(0, int(raw_mr))
                    except (TypeError, ValueError):
                        max_retries = None
                conn.execute(
                    """
                    INSERT INTO steps (step_id, task_id, seq, name, tool, args_json, depends_on_json, status, max_retries)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                    """,
                    (
                        sid,
                        task_id,
                        idx,
                        str(st.get("name") or f"Step {idx}"),
                        str(st.get("tool") or "noop"),
                        json.dumps(st.get("args") or {}),
                        json.dumps(deps),
                        max_retries,
                    ),
                )
                out.append({**st, "step_id": sid, "depends_on": deps, "seq": idx, "status": "pending", "max_retries": max_retries})
            return out

    def get_steps(self, task_id: str) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM steps WHERE task_id = ? ORDER BY seq ASC", (task_id,)
            ).fetchall()
            return [
                {
                    "step_id": r["step_id"],
                    "task_id": r["task_id"],
                    "seq": r["seq"],
                    "name": r["name"],
                    "tool": r["tool"],
                    "args": self._safe_json_loads(r["args_json"], dict),
                    "depends_on": self._safe_json_loads(r["depends_on_json"], list),
                    "status": r["status"],
                    "attempts": r["attempts"],
                    "max_retries": r["max_retries"],
                    "output": self._safe_json_loads(r["output_json"], dict),
                    "error": r["error"] or "",
                    "started_at": r["started_at"],
                    "completed_at": r["completed_at"],
                }
                for r in rows
            ]

    def update_step(
        self,
        step_id: str,
        *,
        status: Optional[str] = None,
        attempts: Optional[int] = None,
        output: Optional[Dict[str, Any]] = None,
        error: Optional[str] = None,
        started: bool = False,
        completed: bool = False,
    ) -> None:
        fields: List[str] = []
        vals: List[Any] = []
        if status is not None:
            fields.append("status = ?")
            vals.append(status)
        if attempts is not None:
            fields.append("attempts = ?")
            vals.append(int(attempts))
        if output is not None:
            fields.append("output_json = ?")
            vals.append(json.dumps(output))
        if error is not None:
            fields.append("error = ?")
            vals.append(error)
        if started:
            fields.append("started_at = ?")
            vals.append(time.time())
        if completed:
            fields.append("completed_at = ?")
            vals.append(time.time())
        if not fields:
            return
        vals.append(step_id)
        with self._lock, self._connect() as conn:
            conn.execute(f"UPDATE steps SET {', '.join(fields)} WHERE step_id = ?", vals)

    # -- Approvals --
    def create_approval(
        self, task_id: str, step_id: str, tool: str, reason: str, snapshot: Dict[str, Any]
    ) -> str:
        aid = f"apr_{uuid.uuid4().hex[:10]}"
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO approvals (approval_id, task_id, step_id, tool, reason, action_snapshot_json, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (aid, task_id, step_id, tool, reason, json.dumps(snapshot), time.time()),
            )
        self.emit_event(task_id, "approval_requested", f"Waiting approval for {tool}: {reason}", {"approval_id": aid, "step_id": step_id})
        return aid

    def decide_approval(self, approval_id: str, approved: bool, approver: str = "local_user", note: str = "") -> Optional[Dict[str, Any]]:
        status = "approved" if approved else "rejected"
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE approvals SET status = ?, approver = ?, note = ?, decided_at = ? WHERE approval_id = ?",
                (status, approver, note, time.time(), approval_id),
            )
            row = conn.execute("SELECT * FROM approvals WHERE approval_id = ?", (approval_id,)).fetchone()
            return dict(row) if row else None

    def list_approvals(self, status: Optional[str] = "pending") -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if status:
                rows = conn.execute("SELECT * FROM approvals WHERE status = ? ORDER BY created_at DESC", (status,)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM approvals ORDER BY created_at DESC LIMIT 50").fetchall()
            return [dict(r) for r in rows]

    # -- Artifacts --
    def add_artifact(self, task_id: str, kind: str, title: str, path: str, meta: Optional[Dict[str, Any]] = None) -> str:
        art_id = f"art_{uuid.uuid4().hex[:10]}"
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO artifacts (artifact_id, task_id, kind, title, path, meta_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (art_id, task_id, kind, title, str(path), json.dumps(meta or {}), time.time()),
            )
        return art_id

    def list_artifacts(self, task_id: str) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM artifacts WHERE task_id = ? ORDER BY created_at ASC", (task_id,)).fetchall()
            return [{**dict(r), "meta": self._safe_json_loads(r["meta_json"], dict)} for r in rows]

    # -- Triggers (Offline Scheduler) --
    def create_trigger(
        self,
        name: str,
        kind: str,
        goal: str,
        workspace: str,
        config: Dict[str, Any],
        next_run_at: Optional[float] = None,
    ) -> Dict[str, Any]:
        tr_id = f"trg_{uuid.uuid4().hex[:10]}"
        ts = time.time()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO triggers (trigger_id, name, kind, goal, workspace, config_json, enabled, next_run_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (tr_id, name, kind, goal, str(workspace), json.dumps(config), next_run_at, ts),
            )
            row = conn.execute("SELECT * FROM triggers WHERE trigger_id = ?", (tr_id,)).fetchone()
            return {**dict(row), "config": json.loads(row["config_json"] or "{}")}

    def list_triggers(self, enabled_only: bool = False) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            q = "SELECT * FROM triggers WHERE enabled = 1 ORDER BY created_at ASC" if enabled_only else "SELECT * FROM triggers ORDER BY created_at ASC"
            rows = conn.execute(q).fetchall()
            return [{**dict(r), "config": self._safe_json_loads(r["config_json"], dict)} for r in rows]

    def mark_trigger_ran(self, trigger_id: str, next_run_at: Optional[float], disable: bool = False) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE triggers
                SET last_run_at = ?, next_run_at = ?, run_count = run_count + 1, enabled = CASE WHEN ? THEN 0 ELSE enabled END
                WHERE trigger_id = ?
                """,
                (time.time(), next_run_at, 1 if disable else 0, trigger_id),
            )

    # -- Offline Persistent Memory (4-Layer: working, episodic, semantic, procedural) --
    @staticmethod
    def _validate_memory_layer(memory_layer: Optional[str]) -> str:
        if memory_layer is None:
            return DEFAULT_MEMORY_LAYER
        if not isinstance(memory_layer, str):
            raise ValueError(
                f"Invalid memory_layer {memory_layer!r}; expected one of {sorted(VALID_MEMORY_LAYERS)}"
            )
        norm = memory_layer.strip().lower()
        if norm not in VALID_MEMORY_LAYERS:
            raise ValueError(
                f"Invalid memory_layer {memory_layer!r}; expected one of {sorted(VALID_MEMORY_LAYERS)}"
            )
        return norm

    def save_memory(
        self,
        key: str,
        content: str,
        namespace: str = "general",
        tags: Optional[List[str]] = None,
        memory_layer: Optional[str] = None,
    ) -> str:
        layer = self._validate_memory_layer(memory_layer)
        ts = time.time()
        new_mid = f"mem_{uuid.uuid4().hex[:10]}"
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO memory_entries (memory_id, namespace, key, content, tags_json, memory_layer, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(namespace, key) DO UPDATE SET
                    content = excluded.content,
                    tags_json = excluded.tags_json,
                    memory_layer = excluded.memory_layer,
                    updated_at = excluded.updated_at
                """,
                (new_mid, namespace, key, content, json.dumps(tags or []), layer, ts, ts),
            )
            row = conn.execute(
                "SELECT memory_id FROM memory_entries WHERE namespace = ? AND key = ?", (namespace, key)
            ).fetchone()
            mid = row["memory_id"] if row else new_mid
            if self._fts_enabled:
                conn.execute("DELETE FROM memory_fts WHERE memory_id = ?", (mid,))
                conn.execute(
                    "INSERT INTO memory_fts (memory_id, namespace, key, content) VALUES (?, ?, ?, ?)",
                    (mid, namespace, key, content),
                )
            return mid

    @staticmethod
    def _parse_episodic_fix_content(content: str) -> Dict[str, str]:
        parsed = {"symptom": "", "root_cause": "", "verified_fix": ""}
        current: Optional[str] = None
        buckets: Dict[str, List[str]] = {"symptom": [], "root_cause": [], "verified_fix": []}
        for line in (content or "").splitlines():
            stripped = line.strip()
            low = stripped.lower()
            if low.startswith("symptom:"):
                current = "symptom"
                buckets[current].append(stripped[len("symptom:"):].strip())
            elif low.startswith("root cause:"):
                current = "root_cause"
                buckets[current].append(stripped[len("root cause:"):].strip())
            elif low.startswith("verified fix:"):
                current = "verified_fix"
                buckets[current].append(stripped[len("verified fix:"):].strip())
            elif current is not None:
                buckets[current].append(line.rstrip())
        for field, lines in buckets.items():
            parsed[field] = "\n".join(lines).strip()
        return parsed

    def record_episodic_fix(
        self,
        symptom: str,
        root_cause: str,
        verified_fix: str,
        tags: Optional[List[str]] = None,
        *,
        namespace: str = "episodic_fixes",
        key: Optional[str] = None,
    ) -> str:
        """Store a structured Symptom -> Root Cause -> Verified Fix record in the 'episodic' memory layer."""
        s_clean = str(symptom or "").strip()
        r_clean = str(root_cause or "").strip()
        f_clean = str(verified_fix or "").strip()
        if not s_clean or not r_clean or not f_clean:
            raise ValueError("symptom, root_cause, and verified_fix must all be non-empty strings")
        clean_tags = [str(t).strip() for t in (tags or []) if str(t).strip()]
        fix_key = (key or "").strip() or f"fix_{uuid.uuid4().hex[:12]}"
        content = (
            f"Symptom: {s_clean}\n"
            f"Root Cause: {r_clean}\n"
            f"Verified Fix: {f_clean}"
        )
        return self.save_memory(
            key=fix_key,
            content=content,
            namespace=namespace,
            tags=clean_tags,
            memory_layer="episodic",
        )

    def recall_episodic_fixes(
        self,
        query: str,
        limit: int = 5,
        tags: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Retrieve matching past episodic fixes via hybrid BM25 + recency."""
        hits = self.search_memory(query, limit=limit, tags=tags, memory_layer="episodic")
        out: List[Dict[str, Any]] = []
        for item in hits:
            fields = self._parse_episodic_fix_content(str(item.get("content") or ""))
            out.append({**item, **fields})
        return out

    @staticmethod
    def _compute_tag_boost(query_tags: set[str], entry_tags: Any) -> float:
        if not query_tags or not isinstance(entry_tags, list) or not entry_tags:
            return 0.0
        norm_entry = {str(t).strip().lower() for t in entry_tags if str(t).strip()}
        overlap = len(query_tags & norm_entry)
        if overlap <= 0:
            return 0.0
        return (overlap / len(query_tags)) * 1.5 + min(overlap, 5) * 0.2

    @staticmethod
    def _compute_recency_boost(updated_at: Any, now: float) -> float:
        try:
            age_days = max(0.0, (now - float(updated_at)) / 86400.0)
        except (TypeError, ValueError):
            age_days = 0.0
        return 0.5 / (1.0 + age_days / 30.0)

    def search_memory(
        self,
        query: str,
        namespace: Optional[str] = None,
        limit: int = 10,
        tags: Optional[List[str]] = None,
        memory_layer: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        layer_filter = self._validate_memory_layer(memory_layer) if memory_layer is not None else None
        lim = int(limit)
        if lim <= 0:
            return []
        q = (query or "").strip()
        raw_tags = [tags] if isinstance(tags, str) else (tags or [])
        query_tags = {str(t).strip().lower() for t in raw_tags if str(t).strip()}
        candidate_limit = max(lim * 5, 50)
        now = time.time()

        with self._lock, self._connect() as conn:
            if q and self._fts_enabled:
                tokens = [tok.replace('"', '""') for tok in q.split() if tok]
                fts_queries: List[str] = []
                if tokens:
                    fts_queries.append(" ".join(f'"{tok}"' for tok in tokens))
                    if len(tokens) > 1:
                        fts_queries.append(" OR ".join(f'"{tok}"' for tok in tokens))
                for safe_q in fts_queries:
                    try:
                        sql = """
                        SELECT m.*, bm25(memory_fts) AS _bm25
                        FROM memory_entries m
                        JOIN memory_fts f ON m.memory_id = f.memory_id
                        WHERE memory_fts MATCH ?
                        """
                        params: List[Any] = [safe_q]
                        if namespace:
                            sql += " AND m.namespace = ?"
                            params.append(namespace)
                        if layer_filter:
                            sql += " AND m.memory_layer = ?"
                            params.append(layer_filter)
                        sql += " ORDER BY _bm25 ASC LIMIT ?"
                        params.append(candidate_limit)
                        rows = conn.execute(sql, params).fetchall()
                        if rows:
                            bm25_pos = [-float(r["_bm25"]) for r in rows]
                            min_b = min(bm25_pos)
                            max_b = max(bm25_pos)
                            span = max_b - min_b
                            scored: List[tuple[float, float, Dict[str, Any]]] = []
                            for r, b_val in zip(rows, bm25_pos):
                                bm25_norm = 1.0 if span <= 0.0 else 0.2 + 0.8 * ((b_val - min_b) / span)
                                raw_tags = self._safe_json_loads(r["tags_json"], list)
                                parsed_tags = raw_tags if isinstance(raw_tags, list) else []
                                recency = self._compute_recency_boost(r["updated_at"], now)
                                tag_boost = self._compute_tag_boost(query_tags, parsed_tags)
                                total_score = (bm25_norm * 3.0) + recency + tag_boost
                                item = dict(r)
                                item.pop("_bm25", None)
                                item["tags"] = parsed_tags
                                item["score"] = round(total_score, 6)
                                scored.append((total_score, float(r["updated_at"] or 0.0), item))
                            scored.sort(key=lambda x: (-x[0], -x[1]))
                            return [item for _, _, item in scored[:lim]]
                    except sqlite3.OperationalError:
                        pass

            escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            like = f"%{escaped}%"
            sql = "SELECT * FROM memory_entries WHERE (key LIKE ? ESCAPE '\\' OR content LIKE ? ESCAPE '\\')"
            params = [like, like]
            if namespace:
                sql += " AND namespace = ?"
                params.append(namespace)
            if layer_filter:
                sql += " AND memory_layer = ?"
                params.append(layer_filter)
            sql += " ORDER BY updated_at DESC"
            if q or not query_tags:
                sql += " LIMIT ?"
                params.append(candidate_limit)
            rows = conn.execute(sql, params).fetchall()
            q_low = q.lower()
            scored_fb: List[tuple[float, float, Dict[str, Any]]] = []
            for r in rows:
                raw_tags = self._safe_json_loads(r["tags_json"], list)
                parsed_tags = raw_tags if isinstance(raw_tags, list) else []
                if q_low:
                    base = 0.0
                    if q_low in str(r["key"] or "").lower():
                        base += 2.0
                    if q_low in str(r["content"] or "").lower():
                        base += 1.0
                    if base == 0.0:
                        base = 0.5
                else:
                    base = 1.0
                recency = self._compute_recency_boost(r["updated_at"], now)
                tag_boost = self._compute_tag_boost(query_tags, parsed_tags)
                total_score = base + recency + tag_boost
                item = {**dict(r), "tags": parsed_tags, "score": round(total_score, 6)}
                scored_fb.append((total_score, float(r["updated_at"] or 0.0), item))
            scored_fb.sort(key=lambda x: (-x[0], -x[1]))
            return [item for _, _, item in scored_fb[:lim]]

    def export_memory(
        self,
        namespace: Optional[str] = None,
        limit: int = 500,
        memory_layer: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Export memory entries as clean JSON-serializable dicts for cross-device sync."""
        layer_filter = self._validate_memory_layer(memory_layer) if memory_layer is not None else None
        lim = int(limit)
        if lim <= 0:
            return []
        with self._lock, self._connect() as conn:
            sql = "SELECT * FROM memory_entries WHERE 1=1"
            params: List[Any] = []
            if namespace:
                sql += " AND namespace = ?"
                params.append(namespace)
            if layer_filter:
                sql += " AND memory_layer = ?"
                params.append(layer_filter)
            sql += " ORDER BY updated_at DESC LIMIT ?"
            params.append(lim)
            rows = conn.execute(sql, params).fetchall()
            return [
                {
                    "memory_id": str(r["memory_id"]),
                    "namespace": str(r["namespace"]),
                    "key": str(r["key"]),
                    "content": str(r["content"]),
                    "tags": [str(t) for t in (self._safe_json_loads(r["tags_json"], list) if isinstance(self._safe_json_loads(r["tags_json"], list), list) else [])],
                    "memory_layer": str(r["memory_layer"] or DEFAULT_MEMORY_LAYER),
                    "created_at": float(r["created_at"]),
                    "updated_at": float(r["updated_at"]),
                }
                for r in rows
            ]

    def import_memory(self, entries: Any) -> Dict[str, int]:
        """Idempotently validate and upsert exported memory entries; returns {imported, skipped}."""
        if not isinstance(entries, (list, tuple)):
            return {"imported": 0, "skipped": 0}
        imported = 0
        skipped = 0
        now = time.time()
        if len(entries) > MAX_MEMORY_IMPORT_BATCH:
            skipped += len(entries) - MAX_MEMORY_IMPORT_BATCH
        with self._lock, self._connect() as conn:
            for entry in entries[:MAX_MEMORY_IMPORT_BATCH]:
                if not isinstance(entry, dict):
                    skipped += 1
                    continue
                key = entry.get("key")
                content = entry.get("content")
                if not isinstance(key, str) or not key.strip() or not isinstance(content, str):
                    skipped += 1
                    continue
                if len(key.strip()) > MAX_MEMORY_KEY_CHARS or len(content.encode("utf-8")) > MAX_MEMORY_CONTENT_BYTES:
                    skipped += 1
                    continue
                ns_raw = entry.get("namespace", "general")
                if ns_raw is None:
                    namespace = "general"
                elif isinstance(ns_raw, str) and ns_raw.strip():
                    namespace = ns_raw.strip()
                else:
                    skipped += 1
                    continue
                tags_raw = entry.get("tags", [])
                if tags_raw is None:
                    tags: List[str] = []
                elif isinstance(tags_raw, list) and len(tags_raw) <= MAX_MEMORY_TAGS and all(isinstance(t, str) for t in tags_raw):
                    tags = [t.strip() for t in tags_raw if t.strip()]
                else:
                    skipped += 1
                    continue
                layer_raw = entry.get("memory_layer")
                if layer_raw is None:
                    memory_layer = DEFAULT_MEMORY_LAYER
                elif isinstance(layer_raw, str) and layer_raw.strip().lower() in VALID_MEMORY_LAYERS:
                    memory_layer = layer_raw.strip().lower()
                else:
                    skipped += 1
                    continue
                created_raw = entry.get("created_at", now)
                updated_raw = entry.get("updated_at", now)
                if (
                    isinstance(created_raw, bool)
                    or not isinstance(created_raw, (int, float))
                    or isinstance(updated_raw, bool)
                    or not isinstance(updated_raw, (int, float))
                ):
                    skipped += 1
                    continue
                mid_raw = entry.get("memory_id")
                if mid_raw is not None and (not isinstance(mid_raw, str) or not mid_raw.strip()):
                    skipped += 1
                    continue
                new_mid = mid_raw.strip() if isinstance(mid_raw, str) else f"mem_{uuid.uuid4().hex[:10]}"
                clean_key = key.strip()
                try:
                    created_ts = float(created_raw)
                    updated_ts = float(updated_raw)
                except OverflowError:
                    skipped += 1
                    continue
                if not (math.isfinite(created_ts) and math.isfinite(updated_ts)):
                    skipped += 1
                    continue

                existing = conn.execute(
                    "SELECT memory_id FROM memory_entries WHERE namespace = ? AND key = ?",
                    (namespace, clean_key),
                ).fetchone()
                if existing:
                    mid = existing["memory_id"]
                    conn.execute(
                        "UPDATE memory_entries SET content = ?, tags_json = ?, memory_layer = ?, updated_at = ? WHERE memory_id = ?",
                        (content, json.dumps(tags), memory_layer, updated_ts, mid),
                    )
                else:
                    collision = conn.execute(
                        "SELECT 1 FROM memory_entries WHERE memory_id = ?", (new_mid,)
                    ).fetchone()
                    mid = f"mem_{uuid.uuid4().hex[:10]}" if collision else new_mid
                    conn.execute(
                        """
                        INSERT INTO memory_entries (memory_id, namespace, key, content, tags_json, memory_layer, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (mid, namespace, clean_key, content, json.dumps(tags), memory_layer, created_ts, updated_ts),
                    )

                if self._fts_enabled:
                    conn.execute("DELETE FROM memory_fts WHERE memory_id = ?", (mid,))
                    conn.execute(
                        "INSERT INTO memory_fts (memory_id, namespace, key, content) VALUES (?, ?, ?, ?)",
                        (mid, namespace, clean_key, content),
                    )
                imported += 1
        return {"imported": imported, "skipped": skipped}

    # -- Event Stream --
    @staticmethod
    def _serialize_event_payload(payload: Optional[Dict[str, Any]], max_bytes: int = MAX_EVENT_PAYLOAD_BYTES) -> str:
        raw = json.dumps(payload or {}, default=str)
        raw_bytes = raw.encode("utf-8")
        if len(raw_bytes) <= max_bytes:
            return raw
        budget = max(64, max_bytes - 160)
        preview = raw_bytes[:budget].decode("utf-8", errors="ignore")
        envelope = json.dumps(
            {"_truncated": True, "original_bytes": len(raw_bytes), "preview": preview},
            ensure_ascii=True,
        )
        while len(envelope.encode("utf-8")) > max_bytes and len(preview) > 0:
            preview = preview[: max(0, len(preview) - max(16, len(preview) // 4))]
            envelope = json.dumps(
                {"_truncated": True, "original_bytes": len(raw_bytes), "preview": preview},
                ensure_ascii=True,
            )
        return envelope

    def emit_event(self, task_id: str, kind: str, message: str, payload: Optional[Dict[str, Any]] = None, level: str = "info") -> None:
        payload_json = self._serialize_event_payload(payload)
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO events (task_id, level, kind, message, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (task_id, level, kind, message, payload_json, time.time()),
            )

    def get_events(self, task_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM events WHERE task_id = ? ORDER BY event_id ASC LIMIT ?", (task_id, int(limit))
            ).fetchall()
            return [{**dict(r), "payload": self._safe_json_loads(r["payload_json"], dict)} for r in rows]

    def prune_old_events(self, max_events_per_task: int = 500, task_id: Optional[str] = None) -> int:
        """Keep at most max_events_per_task newest events per task; return deleted row count."""
        keep = max(1, int(max_events_per_task))
        with self._lock, self._connect() as conn:
            if task_id is not None:
                task_ids = [task_id]
            else:
                task_ids = [
                    r["task_id"]
                    for r in conn.execute(
                        "SELECT task_id FROM events GROUP BY task_id HAVING COUNT(*) > ?",
                        (keep,),
                    ).fetchall()
                ]
            deleted = 0
            for tid in task_ids:
                cur = conn.execute(
                    """
                    DELETE FROM events
                    WHERE task_id = ?
                      AND event_id NOT IN (
                          SELECT event_id FROM events
                          WHERE task_id = ?
                          ORDER BY event_id DESC
                          LIMIT ?
                      )
                    """,
                    (tid, tid, keep),
                )
                if cur.rowcount and cur.rowcount > 0:
                    deleted += cur.rowcount
            return deleted

    def get_metrics(self) -> Dict[str, Any]:
        """Return operational telemetry: task counts by status, avg completed elapsed_ms, totals, and top 5 recent errors."""
        tracked_statuses = (
            "completed", "failed", "rolled_back", "waiting_approval", "running", "needs_model_or_blueprint",
        )
        task_counts: Dict[str, int] = {st: 0 for st in tracked_statuses}
        memory_by_layer: Dict[str, int] = {layer: 0 for layer in ("working", "episodic", "semantic", "procedural")}
        try:
            with self._lock, self._connect() as conn:
                for r in conn.execute("SELECT status, COUNT(*) AS cnt FROM tasks GROUP BY status").fetchall():
                    task_counts[str(r["status"])] = int(r["cnt"])
                total_tasks = int(conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0])

                completed_rows = conn.execute(
                    "SELECT created_at, completed_at, result_json FROM tasks WHERE status = 'completed'"
                ).fetchall()
                elapsed_samples: List[float] = []
                for r in completed_rows:
                    if r["completed_at"] is not None and r["created_at"] is not None:
                        try:
                            delta = (float(r["completed_at"]) - float(r["created_at"])) * 1000.0
                            if math.isfinite(delta):
                                elapsed_samples.append(max(0.0, delta))
                        except (TypeError, ValueError):
                            pass
                    else:
                        res = self._safe_json_loads(r["result_json"], dict)
                        val = res.get("elapsed_ms") if isinstance(res, dict) else None
                        if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
                            elapsed_samples.append(max(0.0, float(val)))
                avg_elapsed_ms = round(sum(elapsed_samples) / len(elapsed_samples), 2) if elapsed_samples else 0.0

                total_steps = int(conn.execute("SELECT COUNT(*) FROM steps").fetchone()[0])
                total_events = int(conn.execute("SELECT COUNT(*) FROM events").fetchone()[0])
                total_memories = int(conn.execute("SELECT COUNT(*) FROM memory_entries").fetchone()[0])
                for r in conn.execute(
                    "SELECT memory_layer, COUNT(*) AS cnt FROM memory_entries GROUP BY memory_layer"
                ).fetchall():
                    layer_key = str(r["memory_layer"] or DEFAULT_MEMORY_LAYER)
                    memory_by_layer[layer_key] = int(r["cnt"])

                error_items: List[tuple[float, Dict[str, Any]]] = []
                seen_err_keys: set[tuple[str, str]] = set()
                for r in conn.execute(
                    "SELECT task_id, status, goal, error, updated_at FROM tasks WHERE TRIM(COALESCE(error, '')) != '' ORDER BY updated_at DESC LIMIT 10"
                ).fetchall():
                    err_text = str(r["error"]).strip()[:300]
                    dedup_key = (str(r["task_id"]), err_text)
                    if dedup_key in seen_err_keys:
                        continue
                    seen_err_keys.add(dedup_key)
                    try:
                        ts = float(r["updated_at"] or 0.0)
                        if not math.isfinite(ts):
                            ts = 0.0
                    except (TypeError, ValueError):
                        ts = 0.0
                    error_items.append((ts, {
                        "task_id": str(r["task_id"]), "source": "task", "status": str(r["status"]),
                        "goal": str(r["goal"] or "")[:120], "error": err_text, "timestamp": ts,
                    }))

                for r in conn.execute(
                    "SELECT e.task_id, e.kind, e.message, e.created_at, t.status, t.goal FROM events e LEFT JOIN tasks t ON e.task_id = t.task_id WHERE LOWER(e.level) = 'error' ORDER BY e.created_at DESC, e.event_id DESC LIMIT 10"
                ).fetchall():
                    err_text = str(r["message"] or "").strip()[:300]
                    if not err_text:
                        continue
                    dedup_key = (str(r["task_id"]), err_text)
                    if dedup_key in seen_err_keys:
                        continue
                    seen_err_keys.add(dedup_key)
                    try:
                        ts = float(r["created_at"] or 0.0)
                        if not math.isfinite(ts):
                            ts = 0.0
                    except (TypeError, ValueError):
                        ts = 0.0
                    error_items.append((ts, {
                        "task_id": str(r["task_id"]), "source": "event", "status": str(r["status"] or ""),
                        "goal": str(r["goal"] or "")[:120], "error": err_text, "timestamp": ts,
                    }))
        except sqlite3.Error as exc:
            return {
                "ok": False, "error": str(exc), "task_counts": task_counts, "total_tasks": 0,
                "avg_completed_elapsed_ms": 0.0, "total_steps": 0, "total_events": 0, "total_memories": 0,
                "memory_by_layer": memory_by_layer, "recent_errors": [],
            }

        error_items.sort(key=lambda x: -x[0])
        return {
            "ok": True, "task_counts": task_counts, "total_tasks": total_tasks,
            "avg_completed_elapsed_ms": avg_elapsed_ms, "total_steps": total_steps,
            "total_events": total_events, "total_memories": total_memories,
            "memory_by_layer": memory_by_layer,
            "recent_errors": [item for _, item in error_items[:5]],
        }

    def health_check(self) -> Dict[str, Any]:
        """Run PRAGMA quick_check and return DB health metadata and table row counts."""
        tables = ("tasks", "steps", "approvals", "artifacts", "triggers", "memory_entries", "events")
        try:
            with self._lock, self._connect() as conn:
                qc_rows = [str(r[0]) for r in conn.execute("PRAGMA quick_check;").fetchall()]
                jm_row = conn.execute("PRAGMA journal_mode;").fetchone()
                counts = {
                    tbl: int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
                    for tbl in tables
                }
            qc_ok = len(qc_rows) == 1 and qc_rows[0].lower() == "ok"
        except sqlite3.Error as exc:
            qc_rows = [str(exc)]
            jm_row = None
            counts = {tbl: 0 for tbl in tables}
            qc_ok = False
        try:
            size_bytes = self.db_path.stat().st_size
        except OSError:
            size_bytes = 0
        return {
            "ok": qc_ok,
            "quick_check": qc_rows[0] if len(qc_rows) == 1 else "; ".join(qc_rows),
            "journal_mode": str(jm_row[0]) if jm_row else "",
            "fts_enabled": self._fts_enabled,
            "db_path": str(self.db_path),
            "db_size_bytes": size_bytes,
            "table_counts": counts,
        }
