"""Persistent SQLite Working & Long-Term Memory Store for Aether Agent."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from typing import Any, Dict, List

from ..core.state import STATE


def _default_db_path() -> str:
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    cfg_dir = os.path.join(appdata, "Blender Foundation", "Blender", "5.2", "config")
    os.makedirs(cfg_dir, exist_ok=True)
    return os.path.join(cfg_dir, "aether_memory.db")


class MemoryStore:
    """Stores sessions, raw->refined->polish prompt chains, style preferences, and blueprints."""

    def __init__(self, db_path: str = "") -> None:
        self.db_path = db_path or _default_db_path()
        self._lock = threading.RLock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL,
                    tags TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS preferences (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    raw_prompt TEXT NOT NULL,
                    refined_json TEXT NOT NULL,
                    polish_prompt TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );
                """
            )
            self._sync_counts(conn)

    def _sync_counts(self, conn: sqlite3.Connection) -> None:
        row = conn.execute("SELECT COUNT(*) AS c FROM memories").fetchone()
        STATE.memory_count = int(row["c"]) if row else 0

    def remember(self, kind: str, summary: str, payload: Dict[str, Any], tags: List[str] | None = None) -> int:
        tag_str = ",".join(t.lower().strip() for t in (tags or []) if t.strip())
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO memories (kind, tags, summary, payload_json, created_at) VALUES (?, ?, ?, ?, ?)",
                (kind, tag_str, summary, json.dumps(payload), time.time()),
            )
            self._sync_counts(conn)
            return int(cur.lastrowid)

    def recall(self, query: str, limit: int = 5, kind: str = "") -> List[Dict[str, Any]]:
        tokens = [w.lower() for w in (query or "").split() if len(w) >= 3]
        with self._lock, self._connect() as conn:
            if kind:
                rows = conn.execute(
                    "SELECT * FROM memories WHERE kind = ? ORDER BY created_at DESC LIMIT 80", (kind,)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM memories ORDER BY created_at DESC LIMIT 80"
                ).fetchall()

        scored = []
        for r in rows:
            haystack = f"{r['tags']} {r['summary']}".lower()
            score = sum(1 for t in tokens if t in haystack)
            scored.append((score, r["created_at"], r))
        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)

        results = []
        for _score, _ts, r in scored[:limit]:
            try:
                payload = json.loads(r["payload_json"])
            except Exception:
                payload = {}
            results.append(
                {
                    "id": r["id"],
                    "kind": r["kind"],
                    "tags": r["tags"],
                    "summary": r["summary"],
                    "payload": payload,
                }
            )
        return results

    def set_preference(self, key: str, value: Any) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO preferences (key, value_json, updated_at) VALUES (?, ?, ?)",
                (key, json.dumps(value), time.time()),
            )

    def get_preferences(self) -> Dict[str, Any]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT key, value_json FROM preferences").fetchall()
        out: Dict[str, Any] = {}
        for r in rows:
            try:
                out[r["key"]] = json.loads(r["value_json"])
            except Exception:
                out[r["key"]] = r["value_json"]
        return out

    def save_session(
        self,
        session_id: str,
        raw_prompt: str,
        refined_prompt: Dict[str, Any],
        polish_prompt: str = "",
        outcome: str = "active",
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO sessions (session_id, raw_prompt, refined_json, polish_prompt, outcome, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (session_id, raw_prompt, json.dumps(refined_prompt), polish_prompt, outcome, time.time()),
            )

    def stats(self) -> Dict[str, int]:
        with self._lock, self._connect() as conn:
            m = conn.execute("SELECT COUNT(*) AS c FROM memories").fetchone()["c"]
            s = conn.execute("SELECT COUNT(*) AS c FROM sessions").fetchone()["c"]
            p = conn.execute("SELECT COUNT(*) AS c FROM preferences").fetchone()["c"]
            STATE.memory_count = int(m)
            return {"memories": int(m), "sessions": int(s), "preferences": int(p)}


MEMORY = MemoryStore()
