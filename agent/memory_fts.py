"""Unified CoALA Four-Tier FTS5 Memory Engine for Orion (stdlib only).

Provides a single SQLite WAL + FTS5 (`unicode61`) memory substrate spanning:
  - `episodic`: timestamped execution traces & reflections
  - `semantic`: durable facts, preferences, and architectural invariants
  - `procedural`: verified playbooks, fix recipes, and reusable skills

Features:
  - WAL mode with 30s busy_timeout for safe concurrent access on Windows & Android Termux.
  - BM25 + confidence weighted ranking with safe FTS5 query sanitization.
  - CoALA temporal invalidation (`invalidate()`) so obsolete/unlearned entries never
    pollute active recall while remaining auditable.
  - 3-layer cache-aligned prompt prefix compiler (`compile_cache_stable_blocks()`) with
    path-scoped `.orion/rules/*.md` discovery.
"""
from __future__ import annotations

from contextlib import closing
import fnmatch
import json
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_FTS_DB = ROOT / "data" / "coala_memory.db"
VALID_TIERS = ("episodic", "semantic", "procedural")

_TOKEN_RE = re.compile(r"[0-9A-Za-z_\u00C0-\u024F\u0600-\u06FF]+")
_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "but", "by", "for", "from", "has",
    "have", "how", "i", "in", "into", "is", "it", "its", "me", "my", "no", "not",
    "of", "on", "or", "our", "so", "that", "the", "their", "then", "there", "these",
    "this", "to", "up", "was", "we", "were", "what", "when", "where", "which", "who",
    "why", "will", "with", "would", "you", "your",
}


def sanitize_fts_query(query: str, *, mode: str = "or") -> str:
    """Convert arbitrary user text into a safe FTS5 MATCH expression.

    Strips FTS5 syntax operators/punctuation, removes common low-signal English
    stopwords when stronger tokens exist, and supports ``"or"`` (broad recall)
    or ``"and"`` (high-precision) query modes.
    """
    raw = (query or "").strip()
    if not raw:
        return ""
    tokens = _TOKEN_RE.findall(raw)
    if not tokens:
        return ""
    # Deduplicate while preserving order; quote each token to avoid reserved words (AND/OR/NOT/NEAR)
    filtered = [t for t in tokens if len(t) > 1 and t.lower() not in _STOPWORDS]
    chosen = filtered if filtered else tokens
    seen: set[str] = set()
    quoted: list[str] = []
    for tok in chosen:
        low = tok.lower()
        if low in seen:
            continue
        seen.add(low)
        quoted.append(f'"{tok}"')
        if len(quoted) >= 16:
            break
    joiner = " AND " if mode == "and" else " OR "
    return joiner.join(quoted)


def _parse_rule_frontmatter(text: str) -> tuple[list[str], str]:
    """Parse optional YAML frontmatter (`paths:` / `globs:`) from a `.orion/rules/*.md` file.

    Returns (glob_patterns, body_text). An empty glob list means the rule is global/unscoped.
    """
    stripped = text.lstrip("\ufeff")
    if not stripped.startswith("---"):
        return [], stripped.strip()
    lines = stripped.splitlines()
    end_idx = -1
    for i in range(1, min(len(lines), 60)):
        if lines[i].strip() == "---":
            end_idx = i
            break
    if end_idx == -1:
        return [], stripped.strip()

    fm_lines = lines[1:end_idx]
    body = "\n".join(lines[end_idx + 1 :]).strip()
    patterns: list[str] = []
    in_list = False
    for line in fm_lines:
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if re.match(r"^(paths|globs)\s*:", s, re.I):
            rest = s.split(":", 1)[1].strip()
            if rest.startswith("[") and rest.endswith("]"):
                for item in rest[1:-1].split(","):
                    cleaned = item.strip().strip("\"'")
                    if cleaned:
                        patterns.append(cleaned)
                in_list = False
            elif rest:
                for item in rest.split(","):
                    cleaned = item.strip().strip("\"'")
                    if cleaned:
                        patterns.append(cleaned)
                in_list = False
            else:
                in_list = True
        elif in_list and s.startswith("-"):
            cleaned = s[1:].strip().strip("\"'")
            if cleaned:
                patterns.append(cleaned)
        elif ":" in s:
            in_list = False
    return patterns, body


def _matches_any_path(patterns: list[str], active_paths: list[str]) -> bool:
    if not patterns or not active_paths:
        return False
    for raw_p in active_paths:
        norm_p = str(raw_p).replace("\\", "/").lstrip("./")
        base_p = Path(norm_p).name
        for pat in patterns:
            norm_pat = pat.replace("\\", "/").lstrip("./")
            if (
                fnmatch.fnmatchcase(norm_p, norm_pat)
                or fnmatch.fnmatchcase(base_p, norm_pat)
                or (norm_pat.startswith("**/") and fnmatch.fnmatchcase(norm_p, norm_pat[3:]))
            ):
                return True
    return False


def _fit_tagged_block(tag: str, lines: list[str], budget: int) -> str:
    """Render `<tag>\\n...\\n</tag>` strictly within `budget` without slicing closing tags."""
    if not lines or budget <= 0:
        return ""
    open_tag = f"<{tag}>\n"
    close_tag = f"\n</{tag}>"
    overhead = len(open_tag) + len(close_tag)
    if budget <= overhead + 4:
        return ""
    avail = budget - overhead
    kept: list[str] = []
    used = 0
    for line in lines:
        item = line.rstrip()
        if not item:
            continue
        sep = 1 if kept else 0
        if used + sep + len(item) <= avail:
            kept.append(item)
            used += sep + len(item)
        else:
            rem = avail - used - sep
            if not kept and rem >= 12:
                kept.append(item[: rem - 3].rstrip() + "...")
            break
    if not kept:
        return ""
    return f"{open_tag}{chr(10).join(kept)}{close_tag}"


class UnifiedCoalaMemory:
    """SQLite WAL + FTS5 (unicode61) memory store across episodic, semantic, and procedural tiers."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path else DEFAULT_FTS_DB
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000;")
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
        except sqlite3.OperationalError:
            pass
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_schema(self) -> None:
        with self._lock, closing(self._connect()) as c, c:
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS coala_memory (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tier TEXT NOT NULL,
                    namespace TEXT NOT NULL DEFAULT 'global',
                    key TEXT NOT NULL,
                    content TEXT NOT NULL,
                    tags TEXT NOT NULL DEFAULT '[]',
                    confidence REAL NOT NULL DEFAULT 1.0,
                    provenance TEXT NOT NULL DEFAULT 'verified_tool',
                    meta_json TEXT NOT NULL DEFAULT '{}',
                    valid_from REAL NOT NULL,
                    invalidated_at REAL DEFAULT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_coala_tier_ns_key
                    ON coala_memory(tier, namespace, key, invalidated_at);
                CREATE INDEX IF NOT EXISTS idx_coala_valid
                    ON coala_memory(invalidated_at, valid_from DESC);

                CREATE VIRTUAL TABLE IF NOT EXISTS coala_memory_fts USING fts5(
                    key,
                    content,
                    tags,
                    tier UNINDEXED,
                    namespace UNINDEXED,
                    tokenize='unicode61'
                );
                """
            )

    def upsert(
        self,
        tier: str,
        key: str,
        content: str,
        *,
        namespace: str = "global",
        tags: list[str] | None = None,
        confidence: float = 1.0,
        provenance: str = "verified_tool",
        meta: dict[str, Any] | None = None,
        invalidate_existing: bool = True,
    ) -> dict[str, Any]:
        """Insert a memory record, optionally invalidating prior active versions of the same key."""
        t = (tier or "").strip().lower()
        if t not in VALID_TIERS:
            raise ValueError(f"Invalid tier '{tier}'. Expected one of {VALID_TIERS}.")
        ns = (namespace or "global").strip() or "global"
        k = (key or "").strip()
        body = (content or "").strip()
        if not k or not body:
            raise ValueError("key and content are required")
        conf = max(0.0, min(1.0, float(confidence)))
        tags_list = [str(x).strip() for x in (tags or []) if str(x).strip()]
        tags_json = json.dumps(tags_list, ensure_ascii=False)
        tags_text = " ".join(tags_list)
        meta_json = json.dumps(meta or {}, ensure_ascii=False)
        now = time.time()

        with self._lock, closing(self._connect()) as c, c:
            if invalidate_existing:
                old_rows = c.execute(
                    "SELECT id FROM coala_memory "
                    "WHERE tier = ? AND namespace = ? AND key = ? AND invalidated_at IS NULL",
                    (t, ns, k),
                ).fetchall()
                if old_rows:
                    c.execute(
                        "UPDATE coala_memory SET invalidated_at = ? "
                        "WHERE tier = ? AND namespace = ? AND key = ? AND invalidated_at IS NULL",
                        (now, t, ns, k),
                    )
                    for r in old_rows:
                        c.execute("DELETE FROM coala_memory_fts WHERE rowid = ?", (r["id"],))

            cur = c.execute(
                """
                INSERT INTO coala_memory
                    (tier, namespace, key, content, tags, confidence, provenance, meta_json, valid_from)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (t, ns, k, body, tags_json, conf, (provenance or "verified_tool")[:60], meta_json, now),
            )
            rid = cur.lastrowid
            c.execute(
                "INSERT INTO coala_memory_fts(rowid, key, content, tags, tier, namespace) VALUES (?, ?, ?, ?, ?, ?)",
                (rid, k, body, tags_text, t, ns),
            )

        return {
            "id": rid,
            "tier": t,
            "namespace": ns,
            "key": k,
            "content": body,
            "tags": tags_list,
            "confidence": conf,
            "provenance": provenance,
            "meta": meta or {},
            "valid_from": now,
            "invalidated_at": None,
        }

    def invalidate(
        self,
        *,
        record_id: int | None = None,
        tier: str | None = None,
        namespace: str | None = None,
        key: str | None = None,
        reason: str = "",
    ) -> int:
        """CoALA unlearning: temporally invalidate matching active records and remove from active FTS."""
        clauses = ["invalidated_at IS NULL"]
        params: list[Any] = []
        if record_id is not None:
            clauses.append("id = ?")
            params.append(int(record_id))
        if tier:
            clauses.append("tier = ?")
            params.append(tier.strip().lower())
        if namespace:
            clauses.append("namespace = ?")
            params.append(namespace.strip())
        if key:
            clauses.append("key = ?")
            params.append(key.strip())
        if len(clauses) == 1:
            raise ValueError("At least one filter (record_id, tier, namespace, or key) is required")

        where_sql = " AND ".join(clauses)
        now = time.time()
        with self._lock, closing(self._connect()) as c, c:
            rows = c.execute(f"SELECT id, meta_json FROM coala_memory WHERE {where_sql}", params).fetchall()
            if not rows:
                return 0
            for r in rows:
                rid = r["id"]
                if reason:
                    try:
                        m = json.loads(r["meta_json"] or "{}")
                        if not isinstance(m, dict):
                            m = {}
                    except Exception:  # noqa: BLE001
                        m = {}
                    m["invalidation_reason"] = reason[:300]
                    c.execute(
                        "UPDATE coala_memory SET invalidated_at = ?, meta_json = ? WHERE id = ?",
                        (now, json.dumps(m, ensure_ascii=False), rid),
                    )
                else:
                    c.execute("UPDATE coala_memory SET invalidated_at = ? WHERE id = ?", (now, rid))
                c.execute("DELETE FROM coala_memory_fts WHERE rowid = ?", (rid,))
            return len(rows)

    def _row_to_dict(self, r: sqlite3.Row, score: float | None = None) -> dict[str, Any]:
        try:
            tags = json.loads(r["tags"] or "[]")
        except Exception:  # noqa: BLE001
            tags = []
        try:
            meta = json.loads(r["meta_json"] or "{}")
        except Exception:  # noqa: BLE001
            meta = {}
        item: dict[str, Any] = {
            "id": r["id"],
            "tier": r["tier"],
            "namespace": r["namespace"],
            "key": r["key"],
            "content": r["content"],
            "tags": tags,
            "confidence": float(r["confidence"]),
            "provenance": r["provenance"],
            "meta": meta,
            "valid_from": r["valid_from"],
            "invalidated_at": r["invalidated_at"],
        }
        if score is not None:
            item["score"] = round(float(score), 6)
        return item

    def search(
        self,
        query: str = "",
        *,
        tiers: list[str] | tuple[str, ...] | None = None,
        tier: str | None = None,
        namespace: str | None = None,
        include_invalidated: bool = False,
        min_confidence: float = 0.0,
        limit: int = 12,
    ) -> list[dict[str, Any]]:
        """Search across CoALA tiers using FTS5 BM25 + confidence ranking."""
        limit = max(1, int(limit))
        target_tiers: list[str] = []
        if tier:
            target_tiers.append(tier.strip().lower())
        if tiers:
            for t in tiers:
                tl = str(t).strip().lower()
                if tl and tl not in target_tiers:
                    target_tiers.append(tl)

        fts_and = sanitize_fts_query(query, mode="and")
        fts_or = sanitize_fts_query(query, mode="or")
        with self._lock, closing(self._connect()) as c, c:
            if fts_or and not include_invalidated:
                def _run_fts(fts_expr: str, fetch_limit: int) -> list[sqlite3.Row]:
                    clauses = ["coala_memory_fts MATCH ?", "m.invalidated_at IS NULL", "m.confidence >= ?"]
                    params: list[Any] = [fts_expr, float(min_confidence)]
                    if target_tiers:
                        ph = ",".join("?" for _ in target_tiers)
                        clauses.append(f"m.tier IN ({ph})")
                        params.extend(target_tiers)
                    if namespace:
                        clauses.append("m.namespace = ?")
                        params.append(namespace.strip())
                    params.append(fetch_limit)
                    sql = (
                        "SELECT m.*, bm25(coala_memory_fts) AS raw_bm25, "
                        "(-bm25(coala_memory_fts)) * (0.5 + 0.5 * m.confidence) AS rank_score "
                        "FROM coala_memory_fts "
                        "JOIN coala_memory m ON m.id = coala_memory_fts.rowid "
                        f"WHERE {' AND '.join(clauses)} "
                        "ORDER BY rank_score DESC, m.confidence DESC, m.valid_from DESC "
                        "LIMIT ?"
                    )
                    return c.execute(sql, params).fetchall()

                # High-precision AND pass first, topped up by broad OR recall if needed.
                rows: list[sqlite3.Row] = []
                seen_ids: set[int] = set()
                precision_ids: set[int] = set()
                if fts_and and fts_and != fts_or:
                    for r in _run_fts(fts_and, max(limit * 2, 12)):
                        rid = int(r["id"])
                        if rid not in seen_ids:
                            seen_ids.add(rid)
                            precision_ids.add(rid)
                            rows.append(r)
                if len(rows) < limit:
                    for r in _run_fts(fts_or, max(limit * 3, 18)):
                        rid = int(r["id"])
                        if rid not in seen_ids:
                            seen_ids.add(rid)
                            rows.append(r)

                # Apply gentle temporal recency decay (episodic decays faster than semantic/procedural).
                now = time.time()
                scored: list[dict[str, Any]] = []
                for r in rows:
                    rid = int(r["id"])
                    age_days = max(0.0, (now - float(r["valid_from"] or now)) / 86400.0)
                    tier_val = str(r["tier"] or "semantic")
                    half_life = 21.0 if tier_val == "episodic" else (180.0 if tier_val == "procedural" else 365.0)
                    recency = 0.70 + 0.30 * (0.5 ** (age_days / half_life))
                    precision_boost = 1.25 if rid in precision_ids else 1.0
                    base = float(r["rank_score"] or 0.0)
                    scored.append(self._row_to_dict(r, score=round(base * recency * precision_boost, 6)))
                scored.sort(key=lambda d: (float(d.get("score") or 0.0), float(d.get("confidence") or 0.0)), reverse=True)
                return scored[:limit]

            # Empty query or historical search (including invalidated rows)
            clauses = ["confidence >= ?"]
            params = [float(min_confidence)]
            if not include_invalidated:
                clauses.append("invalidated_at IS NULL")
            if target_tiers:
                ph = ",".join("?" for _ in target_tiers)
                clauses.append(f"tier IN ({ph})")
                params.extend(target_tiers)
            if namespace:
                clauses.append("namespace = ?")
                params.append(namespace.strip())
            q_raw = (query or "").strip()
            if q_raw:
                like = f"%{q_raw}%"
                clauses.append("(key LIKE ? OR content LIKE ? OR tags LIKE ?)")
                params.extend([like, like, like])
            params.append(limit)
            sql = (
                f"SELECT * FROM coala_memory WHERE {' AND '.join(clauses)} "
                "ORDER BY confidence DESC, valid_from DESC LIMIT ?"
            )
            rows = c.execute(sql, params).fetchall()
            return [self._row_to_dict(r, score=r["confidence"]) for r in rows]

    def compile_cache_stable_blocks(
        self,
        *,
        workspace: Path | str | None = None,
        active_paths: list[str] | None = None,
        session_id: str = "",
        working_summary: str = "",
        query: str = "",
        namespace: str = "global",
        max_chars: int = 4000,
    ) -> dict[str, Any]:
        """Compile a 3-layer prompt-cache-aligned context block + path-scoped `.orion/rules/*.md`.

        Layer 1 (`layer1_static`): Deterministic global rules + high-confidence semantic
            invariants (stable byte prefix across turns for KV/prompt cache hits).
        Layer 2 (`layer2_scoped`): Path-scoped `.orion/rules/*.md` matching `active_paths`
            + procedural playbooks.
        Layer 3 (`layer3_dynamic`): Volatile working-memory summary + query-relevant
            FTS5 episodic/semantic recalls (placed last to avoid invalidating Layers 1-2).
        """
        max_chars = max(200, int(max_chars))
        b1 = int(max_chars * 0.40)
        b2 = int(max_chars * 0.30)
        b3 = max_chars - b1 - b2 - 8

        global_rule_lines: list[str] = []
        scoped_rule_lines: list[str] = []
        matched_rule_files: list[str] = []

        if workspace:
            rules_dir = Path(workspace) / ".orion" / "rules"
            if rules_dir.is_dir():
                for rf in sorted(rules_dir.glob("*.md"), key=lambda p: p.name.lower()):
                    try:
                        raw = rf.read_text(encoding="utf-8", errors="replace")
                    except OSError:
                        continue
                    patterns, body = _parse_rule_frontmatter(raw)
                    if not body:
                        continue
                    rel = f".orion/rules/{rf.name}"
                    if not patterns:
                        global_rule_lines.append(f"[{rf.stem}] {body}")
                        matched_rule_files.append(rel)
                    elif _matches_any_path(patterns, active_paths or []):
                        scoped_rule_lines.append(f"[{rf.stem}] {body}")
                        matched_rule_files.append(rel)

        # Layer 1: deterministic semantic invariants sorted by (namespace, key) for cache stability
        with self._lock, closing(self._connect()) as c, c:
            inv_rows = c.execute(
                "SELECT namespace, key, content FROM coala_memory "
                "WHERE tier = 'semantic' AND namespace = ? AND invalidated_at IS NULL AND confidence >= 0.8 "
                "ORDER BY namespace ASC, key ASC LIMIT 16",
                (namespace,),
            ).fetchall()
        static_lines = list(global_rule_lines) + [f"- {r['key']}: {r['content']}" for r in inv_rows]
        layer1 = _fit_tagged_block("static_prefix", static_lines, b1)

        # Roll unused Layer 1 budget forward into Layer 2
        b2 += max(0, b1 - len(layer1))
        proc_hits = self.search(query, tier="procedural", namespace=None, limit=6)
        scoped_lines = list(scoped_rule_lines) + [
            f"- [{h['namespace']}] {h['key']}: {h['content']}" for h in proc_hits
        ]
        layer2 = _fit_tagged_block("scoped_rules", scoped_lines, b2)

        # Roll unused Layer 2 budget forward into Layer 3
        b3 += max(0, b2 - len(layer2))
        dyn_lines: list[str] = []
        if session_id:
            dyn_lines.append(f"Session: {session_id}")
        if working_summary:
            dyn_lines.append(f"Working Summary: {working_summary.strip()}")
        if query:
            recalls = self.search(query, tiers=("episodic", "semantic"), limit=6)
            for h in recalls:
                dyn_lines.append(f"- ({h['tier']}) {h['key']}: {h['content']}")
        layer3 = _fit_tagged_block("dynamic_context", dyn_lines, b3)

        combined = "\n\n".join(p for p in (layer1, layer2, layer3) if p)
        return {
            "layer1_static": layer1,
            "layer2_scoped": layer2,
            "layer3_dynamic": layer3,
            "matched_rule_files": matched_rule_files,
            "combined": combined,
        }


_DEFAULT_UNIFIED: UnifiedCoalaMemory | None = None


def get_unified_memory(db_path: Path | str | None = None) -> UnifiedCoalaMemory:
    global _DEFAULT_UNIFIED
    if db_path is not None:
        return UnifiedCoalaMemory(db_path)
    if _DEFAULT_UNIFIED is None:
        _DEFAULT_UNIFIED = UnifiedCoalaMemory()
    return _DEFAULT_UNIFIED


class TemporalFactStore:
    """Zero-server SQLite temporal fact memory (Mem0 + Graphiti-lite: tracks valid_from and superseded_by)."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._lock, closing(self._connect()) as conn, conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS temporal_facts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    entity TEXT NOT NULL,
                    fact_key TEXT NOT NULL,
                    fact_value TEXT NOT NULL,
                    valid_from REAL NOT NULL,
                    superseded_by INTEGER DEFAULT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_temporal_facts_entity_key
                    ON temporal_facts(entity, fact_key, superseded_by);
                """
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000;")
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
        except sqlite3.OperationalError:
            pass
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def upsert_fact(self, entity: str, fact_key: str, fact_value: str) -> int:
        ent = (entity or "").strip().lower()
        fk = (fact_key or "").strip().lower()
        fv = (fact_value or "").strip()
        if not ent or not fk or not fv:
            raise ValueError("entity, fact_key, and fact_value are required")
        now = time.time()
        with self._lock, closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "INSERT INTO temporal_facts (entity, fact_key, fact_value, valid_from, superseded_by) VALUES (?, ?, ?, ?, NULL)",
                (ent, fk, fv, now),
            )
            new_id = int(cur.lastrowid or 0)
            conn.execute(
                "UPDATE temporal_facts SET superseded_by = ? WHERE entity = ? AND fact_key = ? AND id != ? AND superseded_by IS NULL",
                (new_id, ent, fk, new_id),
            )
            return new_id

    def get_active_facts(self, entity: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock, closing(self._connect()) as conn, conn:
            if entity:
                rows = conn.execute(
                    "SELECT id, entity, fact_key, fact_value, valid_from FROM temporal_facts WHERE entity = ? AND superseded_by IS NULL ORDER BY valid_from DESC",
                    (entity.strip().lower(),),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, entity, fact_key, fact_value, valid_from FROM temporal_facts WHERE superseded_by IS NULL ORDER BY valid_from DESC"
                ).fetchall()
            return [dict(r) for r in rows]
