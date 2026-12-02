"""SQLite-Backed Durable Execution Store for Nix-Agent-2 (DBOS-Pattern Crash Recovery & HITL Interrupts).

Runs natively on Windows and Android Termux with zero external servers (pure Python sqlite3 + WAL mode):
- Checkpoints every workflow run and individual step (LLM call, FFmpeg render, MCP tool) to disk.
- Survives Termux background kills, Windows sleeps, and server restarts: replays completed steps from cache.
- Supports LangGraph-style `interrupt()` pause-for-approval and deterministic resume / time-travel replay.
"""

from __future__ import annotations

from contextlib import closing
import json
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional


def _loads_dict(raw: Any) -> Dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {"value": parsed}
    except Exception:
        return {}


@dataclass
class DurableStepRecord:
    run_id: str
    step_key: str
    status: str                  # "running" | "completed" | "interrupted" | "failed"
    output: Dict[str, Any] = field(default_factory=dict)
    error: str = ""
    updated_at: float = field(default_factory=time.time)


class DurableInterrupt(Exception):
    """Raised when a workflow pauses cleanly for human-in-the-loop approval."""

    def __init__(self, run_id: str, step_key: str, payload: Dict[str, Any]) -> None:
        super().__init__(f"Workflow '{run_id}' interrupted at '{step_key}' awaiting approval.")
        self.run_id = run_id
        self.step_key = step_key
        self.payload = payload


class SqliteDurableStore:
    """Crash-proof SQLite WAL workflow & step checkpointer for Windows and Termux."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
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
        with self._lock, closing(self._connect()) as conn, conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS durable_runs (
                    run_id TEXT PRIMARY KEY,
                    goal TEXT NOT NULL,
                    workspace TEXT NOT NULL,
                    engine TEXT DEFAULT 'adk',
                    status TEXT NOT NULL,
                    state_json TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS durable_steps (
                    run_id TEXT NOT NULL,
                    step_key TEXT NOT NULL,
                    status TEXT NOT NULL,
                    output_json TEXT NOT NULL,
                    error TEXT DEFAULT '',
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (run_id, step_key)
                );
                CREATE TABLE IF NOT EXISTS durable_interrupts (
                    run_id TEXT NOT NULL,
                    step_key TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    approved INTEGER DEFAULT NULL,
                    decision_note TEXT DEFAULT '',
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (run_id, step_key)
                );
                """
            )

    def upsert_run(
        self,
        run_id: str,
        goal: str,
        workspace: str,
        status: str,
        state: Dict[str, Any],
        engine: str = "adk",
    ) -> None:
        now = time.time()
        blob = json.dumps(state, ensure_ascii=False, default=str)
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO durable_runs (run_id, goal, workspace, engine, status, state_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    status=excluded.status,
                    state_json=excluded.state_json,
                    engine=excluded.engine,
                    updated_at=excluded.updated_at
                """,
                (run_id, goal, workspace, engine, status, blob, now, now),
            )

    def get_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, closing(self._connect()) as conn, conn:
            row = conn.execute("SELECT * FROM durable_runs WHERE run_id = ?", (run_id,)).fetchone()
            if not row:
                return None
            return {
                "run_id": row["run_id"],
                "goal": row["goal"],
                "workspace": row["workspace"],
                "engine": row["engine"],
                "status": row["status"],
                "state": _loads_dict(row["state_json"]),
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }

    def list_runs(self, status: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        capped = max(1, int(limit))
        with self._lock, closing(self._connect()) as conn, conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM durable_runs WHERE status = ? ORDER BY updated_at DESC LIMIT ?",
                    (status, capped),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM durable_runs ORDER BY updated_at DESC LIMIT ?",
                    (capped,),
                ).fetchall()
            return [
                {
                    "run_id": r["run_id"],
                    "goal": r["goal"],
                    "engine": r["engine"],
                    "status": r["status"],
                    "updated_at": r["updated_at"],
                }
                for r in rows
            ]

    def get_step(self, run_id: str, step_key: str) -> Optional[DurableStepRecord]:
        with self._lock, closing(self._connect()) as conn, conn:
            row = conn.execute(
                "SELECT * FROM durable_steps WHERE run_id = ? AND step_key = ?",
                (run_id, step_key),
            ).fetchone()
            if not row:
                return None
            return DurableStepRecord(
                run_id=row["run_id"],
                step_key=row["step_key"],
                status=row["status"],
                output=_loads_dict(row["output_json"]),
                error=row["error"] or "",
                updated_at=row["updated_at"],
            )

    def run_durable_step(
        self,
        run_id: str,
        step_key: str,
        fn: Callable[[], Dict[str, Any]],
        *,
        force_rerun: bool = False,
    ) -> Dict[str, Any]:
        """Idempotently execute a step: returns checkpointed output if already completed before a crash."""
        if not force_rerun:
            existing = self.get_step(run_id, step_key)
            if existing and existing.status == "completed":
                return dict(existing.output)

        now = time.time()
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO durable_steps (run_id, step_key, status, output_json, error, updated_at)
                VALUES (?, ?, 'running', '{}', '', ?)
                ON CONFLICT(run_id, step_key) DO UPDATE SET status='running', error='', updated_at=excluded.updated_at
                """,
                (run_id, step_key, now),
            )
        try:
            result = fn()
            out_dict = result if isinstance(result, dict) else {"value": result}
            with self._lock, closing(self._connect()) as conn, conn:
                conn.execute(
                    "UPDATE durable_steps SET status='completed', output_json=?, error='', updated_at=? WHERE run_id=? AND step_key=?",
                    (json.dumps(out_dict, ensure_ascii=False, default=str), time.time(), run_id, step_key),
                )
            return out_dict
        except DurableInterrupt:
            with self._lock, closing(self._connect()) as conn, conn:
                conn.execute(
                    "UPDATE durable_steps SET status='interrupted', updated_at=? WHERE run_id=? AND step_key=?",
                    (time.time(), run_id, step_key),
                )
            raise
        except Exception as exc:
            with self._lock, closing(self._connect()) as conn, conn:
                conn.execute(
                    "UPDATE durable_steps SET status='failed', error=?, updated_at=? WHERE run_id=? AND step_key=?",
                    (str(exc), time.time(), run_id, step_key),
                )
            raise

    def interrupt(self, run_id: str, step_key: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Pause workflow for HITL approval; if already approved in SQLite, return decision and continue."""
        with self._lock, closing(self._connect()) as conn, conn:
            row = conn.execute(
                "SELECT approved, decision_note FROM durable_interrupts WHERE run_id=? AND step_key=?",
                (run_id, step_key),
            ).fetchone()
            if row and row["approved"] is not None:
                return {"approved": bool(row["approved"]), "note": row["decision_note"] or ""}
            conn.execute(
                """
                INSERT INTO durable_interrupts (run_id, step_key, payload_json, approved, decision_note, updated_at)
                VALUES (?, ?, ?, NULL, '', ?)
                ON CONFLICT(run_id, step_key) DO UPDATE SET payload_json=excluded.payload_json, updated_at=excluded.updated_at
                """,
                (run_id, step_key, json.dumps(payload, ensure_ascii=False, default=str), time.time()),
            )
        raise DurableInterrupt(run_id, step_key, payload)

    def resolve_interrupt(self, run_id: str, step_key: str, approved: bool, note: str = "") -> None:
        now = time.time()
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO durable_interrupts (run_id, step_key, payload_json, approved, decision_note, updated_at)
                VALUES (?, ?, '{}', ?, ?, ?)
                ON CONFLICT(run_id, step_key) DO UPDATE SET
                    approved=excluded.approved,
                    decision_note=excluded.decision_note,
                    updated_at=excluded.updated_at
                """,
                (run_id, step_key, 1 if approved else 0, note, now),
            )

    def list_steps(self, run_id: str) -> List[Dict[str, Any]]:
        with self._lock, closing(self._connect()) as conn, conn:
            rows = conn.execute(
                "SELECT * FROM durable_steps WHERE run_id=? ORDER BY updated_at ASC",
                (run_id,),
            ).fetchall()
            return [
                {
                    "step_key": r["step_key"],
                    "status": r["status"],
                    "output": _loads_dict(r["output_json"]),
                    "error": r["error"],
                    "updated_at": r["updated_at"],
                }
                for r in rows
            ]
