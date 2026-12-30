"""Read-only view of the Antigravity desktop app's chats. Nothing here writes to its folder."""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

HOME = Path.home() / ".gemini" / "antigravity"
_ID = re.compile(r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$")
_REQUEST = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.S)
MAX_MESSAGES = 400


def transcript_path(chat_id: str, home: Path = HOME) -> Path:
    if not _ID.match(chat_id or ""):
        raise ValueError("unknown chat")
    return home / "brain" / chat_id / ".system_generated" / "logs" / "transcript.jsonl"


def list_chats(home: Path = HOME, limit: int = 100) -> list[dict]:
    db = home / "conversation_summaries.db"
    if not db.is_file():
        return []
    with closing(sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True, timeout=3)) as con:
        rows = con.execute(
            "select conversation_id, title, preview, step_count, last_modified_time from conversation_summaries "
            "where app_data_dir='antigravity' and parent_conversation_id='' and (title!='' or preview!='') "
            "order by last_modified_time desc limit ?", (limit,)).fetchall()
    return [{"id": r[0], "title": r[1] or r[2][:90], "steps": r[3], "modified": str(r[4])[:16]} for r in rows]


def read_chat(chat_id: str, home: Path = HOME) -> dict:
    path = transcript_path(chat_id, home)
    messages: list[dict] = []
    if path.is_file():
        with path.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    step = json.loads(line)
                except ValueError:
                    continue
                kind, text = step.get("type"), str(step.get("content") or "")
                if kind == "USER_INPUT":
                    found = _REQUEST.search(text)
                    messages.append({"role": "user", "text": (found.group(1) if found else text).strip()})
                elif kind == "PLANNER_RESPONSE" and text.strip():
                    messages.append({"role": "assistant", "text": text.strip()})
    return {"id": chat_id, "path": str(path), "messages": messages[-MAX_MESSAGES:]}
