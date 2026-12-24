"""Nix Agent Heavy-Task Execution Backend (stdlib only, SQLite-backed, single-port).

Runs long-horizon, compute-intensive engineering tasks asynchronously on the
same Nix Agent server build without opening extra ports:
  * Persistent SQLite `heavy_tasks` table (status, stage, progress, logs,
    artifacts, model, engine, workspace_dir, result, error).
  * Multi-worker ThreadPoolExecutor so heavy builds, full-app scaffolding,
    large codebase refactors, and asset creation never block the UI.
  * Full Gemini & Universal Model compatibility: automatically selects the best
    available model (Gemini 4 via Nix CLI, Gemini Direct API, Nous Portal Free,
    or Custom OpenAI) or respects any explicit model choice.
  * Real cancellation support + clean status recovery across server restarts.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable


def init_heavy_task_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS heavy_tasks(
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            goal TEXT NOT NULL,
            workspace_dir TEXT DEFAULT '',
            model TEXT DEFAULT '',
            engine TEXT DEFAULT 'auto',
            effort TEXT DEFAULT 'Extra High',
            status TEXT NOT NULL DEFAULT 'queued',
            stage TEXT DEFAULT 'queued',
            progress INTEGER DEFAULT 0,
            logs TEXT DEFAULT '[]',
            artifacts TEXT DEFAULT '[]',
            result TEXT DEFAULT '',
            error TEXT DEFAULT '',
            conv_id TEXT DEFAULT '',
            created REAL NOT NULL,
            updated REAL NOT NULL,
            finished REAL
        );
        CREATE INDEX IF NOT EXISTS idx_heavy_status ON heavy_tasks(status, created DESC);
        """
    )
    # Mark any previously running jobs from an unexpected restart as interrupted
    conn.execute(
        "UPDATE heavy_tasks SET status='interrupted', stage='interrupted', "
        "error=CASE WHEN error='' THEN 'Interrupted by server restart' ELSE error END "
        "WHERE status IN ('queued','running')"
    )


class HeavyTaskManager:
    """Persistent multi-worker heavy-task orchestrator integrated into server.py."""

    def __init__(
        self,
        db_fn: Callable[[], sqlite3.Connection],
        db_lock: threading.Lock,
        run_job_fn: Callable[..., dict[str, Any]],
        max_workers: int = 2,
    ):
        self.db_fn = db_fn
        self.db_lock = db_lock
        self.run_job_fn = run_job_fn
        self._pool = ThreadPoolExecutor(max_workers=max(1, int(max_workers)), thread_name_prefix="nix-heavy")
        self._cancel_flags: dict[str, bool] = {}
        self._lock = threading.Lock()

    def _append_log(self, tid: str, line: str, *, stage: str | None = None, progress: int | None = None) -> None:
        ts = time.strftime("%H:%M:%S")
        entry = f"[{ts}] {line[:400]}"
        with self.db_lock, self.db_fn() as c:
            row = c.execute("SELECT logs, stage, progress FROM heavy_tasks WHERE id=?", (tid,)).fetchone()
            if not row:
                return
            try:
                logs = json.loads(row["logs"] or "[]")
            except ValueError:
                logs = []
            logs.append(entry)
            logs = logs[-160:]
            c.execute(
                "UPDATE heavy_tasks SET logs=?, stage=?, progress=?, updated=? WHERE id=?",
                (
                    json.dumps(logs),
                    stage if stage is not None else row["stage"],
                    int(progress) if progress is not None else int(row["progress"] or 0),
                    time.time(),
                    tid,
                ),
            )

    def _record_artifact(self, tid: str, art: dict[str, Any]) -> None:
        with self.db_lock, self.db_fn() as c:
            row = c.execute("SELECT artifacts FROM heavy_tasks WHERE id=?", (tid,)).fetchone()
            if not row:
                return
            try:
                arts = json.loads(row["artifacts"] or "[]")
            except ValueError:
                arts = []
            arts.append(art)
            c.execute(
                "UPDATE heavy_tasks SET artifacts=?, updated=? WHERE id=?",
                (json.dumps(arts[-80:]), time.time(), tid),
            )

    def is_cancelled(self, tid: str) -> bool:
        with self._lock:
            return bool(self._cancel_flags.get(tid))

    def submit(
        self,
        title: str,
        goal: str,
        *,
        workspace_dir: str = "",
        model: str = "",
        engine: str = "auto",
        effort: str = "Extra High",
        conv_id: str = "",
    ) -> dict[str, Any]:
        goal = (goal or "").strip()
        if not goal:
            return {"ok": False, "error": "goal is required"}
        tid = "ht-" + uuid.uuid4().hex[:10]
        ttl = (title or goal.splitlines()[0][:80] or "Heavy Task").strip()[:120]
        ts = time.time()
        with self.db_lock, self.db_fn() as c:
            c.execute(
                "INSERT INTO heavy_tasks(id,title,goal,workspace_dir,model,engine,effort,status,stage,progress,logs,artifacts,result,error,conv_id,created,updated,finished) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (tid, ttl, goal, workspace_dir, model, engine or "auto", effort or "Extra High",
                 "queued", "queued", 5, json.dumps([f"[{time.strftime('%H:%M:%S')}] Queued heavy task: {ttl}"]),
                 "[]", "", "", conv_id, ts, ts, None),
            )
        with self._lock:
            self._cancel_flags[tid] = False
        self._pool.submit(self._execute, tid)
        return {"ok": True, "task": self.get_task(tid)}

    def _execute(self, tid: str) -> None:
        with self.db_fn() as c:
            row = c.execute("SELECT * FROM heavy_tasks WHERE id=?", (tid,)).fetchone()
        if not row:
            return
        if self.is_cancelled(tid):
            self._finish(tid, "cancelled", stage="cancelled", progress=100, error="Cancelled before start")
            return

        with self.db_lock, self.db_fn() as c:
            c.execute(
                "UPDATE heavy_tasks SET status='running', stage='starting', progress=10, updated=? WHERE id=?",
                (time.time(), tid),
            )
        self._append_log(tid, f"Starting execution (engine={row['engine']}, model={row['model'] or 'auto'}, effort={row['effort']})", stage="planning", progress=15)

        turn_counter = {"n": 0, "tools": 0}

        def _on_event(kind: str, data: dict[str, Any]) -> None:
            if kind == "phase":
                ph = str(data.get("phase") or "running")
                pct = min(92, 18 + turn_counter["n"] * 4 + turn_counter["tools"] * 2)
                self._append_log(tid, f"Phase: {ph}" + (f" ({data.get('tool')})" if data.get("tool") else ""), stage=ph, progress=pct)
            elif kind == "tool":
                turn_counter["tools"] += 1
                nm = str(data.get("name") or "tool")
                pct = min(94, 20 + turn_counter["tools"] * 3)
                self._append_log(tid, f"Tool: {nm}", stage=f"tool:{nm}", progress=pct)
            elif kind == "tool_result":
                ok = data.get("ok", True)
                out = str(data.get("output") or "").splitlines()[0][:140] if data.get("output") else ""
                self._append_log(tid, f"Result ({'ok' if ok else 'err'}): {out}")
            elif kind == "artifact":
                self._record_artifact(tid, dict(data, at=time.time()))
            elif kind == "model_fallback":
                self._append_log(tid, f"Model fallback -> {data.get('model')} ({data.get('reason', '')})")
            elif kind == "turn_end":
                turn_counter["n"] += 1

        try:
            res = self.run_job_fn(
                tid=tid,
                title=row["title"],
                goal=row["goal"],
                workspace_dir=row["workspace_dir"],
                model=row["model"],
                engine=row["engine"],
                effort=row["effort"],
                on_event=_on_event,
                is_cancelled=lambda: self.is_cancelled(tid),
            )
            if self.is_cancelled(tid) or res.get("stopped"):
                self._finish(tid, "cancelled", stage="cancelled", progress=100, result=str(res.get("response") or ""), error="Stopped by user")
            elif res.get("ok"):
                self._finish(tid, "completed", stage="done", progress=100, result=str(res.get("response") or "Completed."))
            else:
                self._finish(tid, "failed", stage="failed", progress=100, result=str(res.get("response") or ""), error=str(res.get("error") or "Execution failed"))
        except Exception as exc:  # noqa: BLE001
            self._finish(tid, "failed", stage="failed", progress=100, error=str(exc))
        finally:
            with self._lock:
                self._cancel_flags.pop(tid, None)

    def _finish(self, tid: str, status: str, *, stage: str, progress: int, result: str = "", error: str = "") -> None:
        ts = time.time()
        self._append_log(tid, f"Finished with status={status}" + (f" ({error[:180]})" if error else ""), stage=stage, progress=progress)
        with self.db_lock, self.db_fn() as c:
            c.execute(
                "UPDATE heavy_tasks SET status=?, stage=?, progress=?, result=?, error=?, updated=?, finished=? WHERE id=?",
                (status, stage, progress, result[:50_000], error[:4000], ts, ts, tid),
            )

    def _row_to_dict(self, r: sqlite3.Row, include_logs: bool = True) -> dict[str, Any]:
        try:
            logs = json.loads(r["logs"] or "[]")
        except ValueError:
            logs = []
        try:
            arts = json.loads(r["artifacts"] or "[]")
        except ValueError:
            arts = []
        out = {
            "id": r["id"],
            "title": r["title"],
            "goal": r["goal"],
            "workspace_dir": r["workspace_dir"],
            "model": r["model"],
            "engine": r["engine"],
            "effort": r["effort"],
            "status": r["status"],
            "stage": r["stage"],
            "progress": int(r["progress"] or 0),
            "artifacts": arts,
            "result": r["result"] or "",
            "error": r["error"] or "",
            "conv_id": r["conv_id"] or "",
            "created": r["created"],
            "updated": r["updated"],
            "finished": r["finished"],
            "elapsed": round((r["finished"] or time.time()) - r["created"], 1),
        }
        if include_logs:
            out["logs"] = logs
        else:
            out["log_count"] = len(logs)
            out["last_log"] = logs[-1] if logs else ""
        return out

    def list_tasks(self, limit: int = 30) -> list[dict[str, Any]]:
        with self.db_fn() as c:
            rows = c.execute("SELECT * FROM heavy_tasks ORDER BY created DESC LIMIT ?", (max(1, min(100, limit)),)).fetchall()
        return [self._row_to_dict(r, include_logs=False) for r in rows]

    def get_task(self, tid: str) -> dict[str, Any] | None:
        with self.db_fn() as c:
            row = c.execute("SELECT * FROM heavy_tasks WHERE id=?", (tid,)).fetchone()
        return self._row_to_dict(row, include_logs=True) if row else None

    def cancel_task(self, tid: str) -> dict[str, Any]:
        with self.db_lock, self.db_fn() as c:
            row = c.execute("SELECT status FROM heavy_tasks WHERE id=?", (tid,)).fetchone()
            if not row:
                return {"ok": False, "error": f"heavy task not found: {tid}"}
            if row["status"] in ("queued", "running"):
                with self._lock:
                    self._cancel_flags[tid] = True
            if row["status"] == "queued":
                c.execute(
                    "UPDATE heavy_tasks SET status='cancelled', stage='cancelled', updated=?, finished=? WHERE id=?",
                    (time.time(), time.time(), tid),
                )
        return {"ok": True, "id": tid, "cancelling": True}

    def delete_task(self, tid: str) -> bool:
        self.cancel_task(tid)
        with self._lock:
            self._cancel_flags.pop(tid, None)
        with self.db_lock, self.db_fn() as c:
            cur = c.execute("DELETE FROM heavy_tasks WHERE id=?", (tid,))
            return cur.rowcount > 0

    def shutdown(self, wait: bool = False) -> None:
        """Gracefully shut down the background heavy-task thread pool."""
        try:
            self._pool.shutdown(wait=wait, cancel_futures=True)
        except TypeError:
            self._pool.shutdown(wait=wait)
        except Exception:
            pass


HEAVY_TASK_TOOL_SPECS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "submit_heavy_task",
            "description": "Queue a persistent, autonomous heavy engineering task (building full apps, large refactors, asset packs, multi-file migrations) on the Nix Heavy-Task Backend. Runs asynchronously with Extra High effort and full storage/build tools on the same single-port server.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Short descriptive title for the heavy job"},
                    "goal": {"type": "string", "description": "Detailed engineering specification & verification requirements"},
                    "workspace_dir": {"type": "string", "description": "Optional target directory in workspace or authorized storage (e.g. '/mnt/shared/AI Projects/MyApp')"},
                    "model": {"type": "string", "description": "Optional explicit model ID (defaults to best available Gemini / configured model)"},
                    "effort": {"type": "string", "enum": ["Medium", "High", "Extra High"], "description": "Reasoning effort (default 'Extra High')"},
                },
                "required": ["title", "goal"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "manage_heavy_tasks",
            "description": "List, inspect status/logs/artifacts, or cancel persistent heavy tasks.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["list", "status", "cancel"]},
                    "task_id": {"type": "string", "description": "Heavy task ID (for status/cancel)"},
                },
                "required": ["action"],
            },
        },
    },
]
