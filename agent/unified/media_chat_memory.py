"""
media_chat_memory.py — Persistent SQLite FTS5 Memory for Chats, Generated Media, and Overview Issues.
Stored at D:\\AI projects\\Nix-Agent-2\\data\\na2_memory.db.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional


class NA2MemoryStore:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        con = sqlite3.connect(str(self.db_path), timeout=10.0)
        con.row_factory = sqlite3.Row
        return con

    def _init_db(self) -> None:
        with self._lock, self._conn() as con:
            con.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS chat_memory (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conv_id TEXT,
                    role TEXT,
                    content TEXT,
                    model TEXT,
                    created_at REAL
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS chat_memory_fts USING fts5(
                    content, conv_id, role, content='chat_memory', content_rowid='id'
                );
                CREATE TABLE IF NOT EXISTS media_memory (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT,
                    prompt TEXT,
                    media_type TEXT,
                    title TEXT,
                    file_path TEXT UNIQUE,
                    media_url TEXT,
                    resolution TEXT,
                    duration_sec REAL,
                    size_bytes INTEGER,
                    sha256 TEXT,
                    created_at REAL
                );
                CREATE TABLE IF NOT EXISTS issue_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT,
                    severity TEXT,
                    component TEXT,
                    message TEXT,
                    details TEXT,
                    resolved INTEGER DEFAULT 0,
                    created_at REAL
                );
                """
            )

    def save_chat(self, conv_id: str, role: str, content: str, model: str = "") -> int:
        now = time.time()
        with self._lock, self._conn() as con:
            cur = con.execute(
                "INSERT INTO chat_memory (conv_id, role, content, model, created_at) VALUES (?, ?, ?, ?, ?)",
                (conv_id, role, content, model, now),
            )
            rowid = int(cur.lastrowid)
            con.execute(
                "INSERT INTO chat_memory_fts (rowid, content, conv_id, role) VALUES (?, ?, ?, ?)",
                (rowid, content, conv_id, role),
            )
            return rowid

    def save_media(
        self,
        task_id: str,
        prompt: str,
        media_type: str,
        title: str,
        file_path: str,
        resolution: str = "",
        duration_sec: float = 0.0,
        size_bytes: int = 0,
        sha256: str = "",
    ) -> Dict[str, Any]:
        now = time.time()
        url = f"/api/media/file?path={urllib.parse.quote(file_path)}"
        with self._lock, self._conn() as con:
            con.execute(
                """
                INSERT OR REPLACE INTO media_memory
                (task_id, prompt, media_type, title, file_path, media_url, resolution, duration_sec, size_bytes, sha256, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (task_id, prompt, media_type, title, file_path, url, resolution, duration_sec, size_bytes, sha256, now),
            )
        return {
            "task_id": task_id,
            "media_type": media_type,
            "title": title,
            "file_path": file_path,
            "media_url": url,
            "resolution": resolution,
            "duration_sec": duration_sec,
            "size_bytes": size_bytes,
            "sha256": sha256,
            "created_at": now,
        }

    def log_issue(self, component: str, message: str, severity: str = "error", task_id: str = "", details: str = "") -> None:
        with self._lock, self._conn() as con:
            con.execute(
                "INSERT INTO issue_log (task_id, severity, component, message, details, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (task_id, severity, component, message, details[:2000], time.time()),
            )

    def list_media(self, limit: int = 30) -> List[Dict[str, Any]]:
        with self._lock, self._conn() as con:
            rows = con.execute(
                "SELECT * FROM media_memory ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    def list_chats(self, limit: int = 40) -> List[Dict[str, Any]]:
        with self._lock, self._conn() as con:
            rows = con.execute(
                "SELECT * FROM chat_memory ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    def list_issues(self, limit: int = 30) -> List[Dict[str, Any]]:
        with self._lock, self._conn() as con:
            rows = con.execute(
                "SELECT * FROM issue_log ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    def search(self, query: str, limit: int = 15) -> Dict[str, Any]:
        q = query.strip()
        if not q:
            return {"chats": self.list_chats(limit), "media": self.list_media(limit)}
        with self._lock, self._conn() as con:
            try:
                chats = [
                    dict(r)
                    for r in con.execute(
                        "SELECT cm.* FROM chat_memory_fts f JOIN chat_memory cm ON cm.id = f.rowid WHERE chat_memory_fts MATCH ? LIMIT ?",
                        (q, limit),
                    ).fetchall()
                ]
            except Exception:
                chats = [
                    dict(r)
                    for r in con.execute(
                        "SELECT * FROM chat_memory WHERE content LIKE ? ORDER BY created_at DESC LIMIT ?",
                        (f"%{q}%", limit),
                    ).fetchall()
                ]
            media = [
                dict(r)
                for r in con.execute(
                    "SELECT * FROM media_memory WHERE prompt LIKE ? OR title LIKE ? ORDER BY created_at DESC LIMIT ?",
                    (f"%{q}%", f"%{q}%", limit),
                ).fetchall()
            ]
            return {"chats": chats, "media": media}

    def summary(self) -> Dict[str, Any]:
        with self._lock, self._conn() as con:
            c_cnt = con.execute("SELECT COUNT(*) FROM chat_memory").fetchone()[0]
            m_cnt = con.execute("SELECT COUNT(*) FROM media_memory").fetchone()[0]
            i_cnt = con.execute("SELECT COUNT(*) FROM issue_log WHERE resolved = 0").fetchone()[0]
        return {
            "ok": True,
            "chat_entries": c_cnt,
            "media_entries": m_cnt,
            "open_issues": i_cnt,
            "recent_media": self.list_media(12),
            "recent_issues": self.list_issues(12),
        }
