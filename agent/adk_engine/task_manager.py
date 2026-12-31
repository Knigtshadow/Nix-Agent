"""Asynchronous Background Task Session Manager (Gemini Desktop Tasks Parity).

Supports full async lifecycle:
  queued -> in_progress -> (requires_action | paused) -> completed | cancelled | failed
with live Pause, Resume, Emergency Kill-Switch (Cancel), scoped HITL Approval,
bounded ThreadPoolExecutor concurrency, and automatic session pruning.
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from pathlib import Path
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .base import AgentContext, AgentEvent
from .durable_store import SqliteDurableStore
from .agents import build_default_orchestrator

_TERMINAL_STATES = ("completed", "cancelled", "failed")


@dataclass
class BackgroundTaskSession:
    task_id: str
    goal: str
    workspace: str
    permission_mode: str = "turbo"
    status: str = "queued"  # queued | in_progress | requires_action | paused | completed | cancelled | failed
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    steps: List[Dict[str, str]] = field(default_factory=list)
    events: List[Dict[str, Any]] = field(default_factory=list)
    artifacts: List[Dict[str, Any]] = field(default_factory=list)
    written_files: List[str] = field(default_factory=list)
    outputs: Dict[str, Any] = field(default_factory=dict)
    pending_action: Optional[Dict[str, Any]] = None
    approval_state: Dict[str, Any] = field(default_factory=dict)
    error: str = ""

    _pause_ev: threading.Event = field(default_factory=threading.Event, repr=False)
    _cancel_ev: threading.Event = field(default_factory=threading.Event, repr=False)
    _approve_ev: threading.Event = field(default_factory=threading.Event, repr=False)
    _cancelled: bool = field(default=False, repr=False)
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False)

    def __post_init__(self) -> None:
        self._pause_ev.set()  # not paused initially

    def to_dict(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "task_id": self.task_id,
                "goal": self.goal,
                "workspace": self.workspace,
                "permission_mode": self.permission_mode,
                "status": self.status,
                "created_at": self.created_at,
                "updated_at": self.updated_at,
                "steps": list(self.steps),
                "events": list(self.events[-40:]),
                "artifacts": list(self.artifacts),
                "written_files": list(self.written_files),
                "outputs": dict(self.outputs),
                "pending_action": dict(self.pending_action) if self.pending_action else None,
                "approval_state": dict(self.approval_state),
                "error": self.error,
            }


class AdkTaskManager:
    """Thread-safe bounded-pool registry for asynchronous background ADK task sessions."""

    def __init__(
        self,
        max_workers: int = 4,
        max_retained_sessions: int = 50,
        session_ttl_sec: float = 3600.0,
    ) -> None:
        self._lock = threading.RLock()
        self._sessions: Dict[str, BackgroundTaskSession] = {}
        self._durable_stores: Dict[str, SqliteDurableStore] = {}
        self._futures: Dict[str, Future[Any]] = {}
        self._max_workers = max(1, int(max_workers))
        self._max_retained = max(10, int(max_retained_sessions))
        self._session_ttl_sec = max(0.01, float(session_ttl_sec))
        self._executor = ThreadPoolExecutor(
            max_workers=self._max_workers,
            thread_name_prefix="adk-task",
        )

    def _get_durable_store(self, workspace: str) -> SqliteDurableStore:
        ws_key = str(Path(workspace).resolve())
        with self._lock:
            store = self._durable_stores.get(ws_key)
            if store is None:
                store = SqliteDurableStore(Path(ws_key) / "data" / "adk" / "checkpoints" / "durable_runs.db")
                self._durable_stores[ws_key] = store
            return store

    def _persist_session(self, session: BackgroundTaskSession, engine: str = "adk") -> None:
        """Persist session snapshot to SQLite WAL durable store so Termux/Windows restarts never lose state."""
        try:
            ws_key = str(Path(session.workspace).resolve())
            store = self._get_durable_store(ws_key)
            snap = session.to_dict()
            store.upsert_run(session.task_id, session.goal, ws_key, snap["status"], snap, engine=engine)
        except Exception:
            pass

    def list_durable_runs(self, workspace: str, status: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        store = self._get_durable_store(workspace)
        return store.list_runs(status=status, limit=limit)

    def prune_sessions(self) -> int:
        """Remove expired or excess finished sessions while preserving active sessions."""
        now = time.time()
        removed = 0
        with self._lock:
            finished = [
                (tid, s)
                for tid, s in self._sessions.items()
                if s.status in _TERMINAL_STATES
            ]
            # 1. Remove sessions older than TTL
            for tid, s in list(finished):
                if (now - s.updated_at) > self._session_ttl_sec:
                    self._sessions.pop(tid, None)
                    self._futures.pop(tid, None)
                    removed += 1

            # 2. Enforce max_retained_sessions cap on oldest finished sessions
            if len(self._sessions) > self._max_retained:
                remaining_finished = sorted(
                    (
                        (tid, s)
                        for tid, s in self._sessions.items()
                        if s.status in _TERMINAL_STATES
                    ),
                    key=lambda item: item[1].updated_at,
                )
                excess = len(self._sessions) - self._max_retained
                for tid, _s in remaining_finished[:excess]:
                    self._sessions.pop(tid, None)
                    self._futures.pop(tid, None)
                    removed += 1
        return removed

    def start_task(
        self,
        goal: str,
        workspace: str,
        permission_mode: str = "turbo",
        max_iterations: int = 2,
        require_hitl: bool = False,
        initial_state: Optional[Dict[str, Any]] = None,
        input_video: Optional[str] = None,
        offline_mode: Optional[bool] = None,
    ) -> BackgroundTaskSession:
        self.prune_sessions()
        tid = f"task-{uuid.uuid4().hex[:10]}"
        sess = BackgroundTaskSession(
            task_id=tid,
            goal=goal,
            workspace=workspace,
            permission_mode=permission_mode,
        )
        with self._lock:
            self._sessions[tid] = sess
        self._persist_session(sess)

        def _worker() -> None:
            early_cancelled = False
            with sess._lock:
                if sess._cancelled or sess._cancel_ev.is_set():
                    sess.status = "cancelled"
                    sess.updated_at = time.time()
                    early_cancelled = True
                else:
                    sess.status = "in_progress"
                    sess.updated_at = time.time()
            self._persist_session(sess)
            if early_cancelled:
                return

            def _on_event(ev: AgentEvent) -> None:
                with sess._lock:
                    sess.events.append(ev.to_dict())
                    if len(sess.events) > 200:
                        sess.events = sess.events[-200:]
                    sess.updated_at = time.time()
                    if ev.kind in ("plan", "step") and ev.payload.get("steps"):
                        sess.steps = list(ev.payload["steps"])
                    if ev.kind == "artifact" and ev.payload:
                        sess.artifacts.append(dict(ev.payload))
                while not sess._pause_ev.is_set() and not sess._cancel_ev.is_set():
                    sess._pause_ev.wait(timeout=0.05)

            if require_hitl or permission_mode == "review":
                with sess._lock:
                    sess.status = "requires_action"
                    sess.pending_action = {
                        "kind": "confirm_execution",
                        "scope": "task_execution",
                        "approved_risks": ["safe", "mutating"],
                        "description": f"Approve scoped task execution for: {goal[:100]}",
                    }
                    sess.updated_at = time.time()
                self._persist_session(sess)

                while not sess._approve_ev.is_set() and not sess._cancel_ev.is_set():
                    sess._approve_ev.wait(timeout=0.05)

                hitl_cancelled = False
                with sess._lock:
                    sess.pending_action = None
                    if sess._cancelled or sess._cancel_ev.is_set():
                        sess.status = "cancelled"
                        sess.updated_at = time.time()
                        hitl_cancelled = True
                    else:
                        sess.status = "in_progress"
                        sess.updated_at = time.time()
                self._persist_session(sess)
                if hitl_cancelled:
                    return

            try:
                # Scoped HITL approval: do NOT silently escalate to unrestricted "turbo".
                # Keep the session's permission_mode (promoting "review" only to scoped "default")
                # and pass explicit scoped approval metadata via ctx.state["hitl_approval"].
                effective_pmode = permission_mode
                if sess._approve_ev.is_set() and permission_mode == "review":
                    effective_pmode = "default"

                ctx = AgentContext(
                    goal=goal,
                    workspace=workspace,
                    mode="tasks",
                    permission_mode=effective_pmode,
                    on_event=_on_event,
                    task_id=tid,
                    cancel_event=sess._cancel_ev,
                    pause_event=sess._pause_ev,
                )
                if isinstance(initial_state, dict) and initial_state:
                    ctx.update_state(dict(initial_state))
                if input_video:
                    ctx.set_state("input_video", str(input_video))
                is_offline = (
                    bool(offline_mode)
                    if offline_mode is not None
                    else (
                        bool(ctx.get_state("offline_mode"))
                        or os.environ.get("ORION_ADK_LIVE_LLM", "1") == "0"
                    )
                )
                if is_offline:
                    ctx.set_state("offline_mode", True)
                    ctx.set_state("live_llm", False)
                if sess._approve_ev.is_set():
                    with sess._lock:
                        approval_meta = dict(sess.approval_state)
                    ctx.set_state("hitl_approval", approval_meta)

                orch = build_default_orchestrator(max_iterations=max_iterations)
                res = orch.run(ctx)
                with sess._lock:
                    if sess._cancelled or sess._cancel_ev.is_set():
                        sess.status = "cancelled"
                    else:
                        sess.status = "completed" if res.ok else "failed"
                        sess.steps = list(ctx.steps)
                        sess.written_files = list(res.written_files)
                        sess.outputs = dict(res.outputs)
                        if not res.ok:
                            sess.error = "; ".join(res.issues) or res.summary
            except Exception as exc:
                with sess._lock:
                    sess.status = "cancelled" if (sess._cancelled or sess._cancel_ev.is_set()) else "failed"
                    sess.error = str(exc)
            finally:
                with sess._lock:
                    sess.updated_at = time.time()
                self._persist_session(sess)

        fut = self._executor.submit(_worker)
        with self._lock:
            self._futures[tid] = fut
        return sess

    def get(self, task_id: str) -> Optional[BackgroundTaskSession]:
        with self._lock:
            return self._sessions.get(task_id)

    def list_all(self) -> List[Dict[str, Any]]:
        self.prune_sessions()
        with self._lock:
            ordered = sorted(self._sessions.values(), key=lambda s: s.created_at, reverse=True)
            return [s.to_dict() for s in ordered[:30]]

    def pause(self, task_id: str) -> Optional[BackgroundTaskSession]:
        sess = self.get(task_id)
        changed = False
        if sess:
            with sess._lock:
                if sess.status == "in_progress":
                    sess._pause_ev.clear()
                    sess.status = "paused"
                    sess.updated_at = time.time()
                    changed = True
            if changed:
                self._persist_session(sess)
        return sess

    def resume(self, task_id: str) -> Optional[BackgroundTaskSession]:
        sess = self.get(task_id)
        changed = False
        if sess:
            with sess._lock:
                if sess.status == "paused":
                    sess.status = "in_progress"
                    sess._pause_ev.set()
                    sess.updated_at = time.time()
                    changed = True
            if changed:
                self._persist_session(sess)
        return sess

    def approve(
        self,
        task_id: str,
        *,
        approved_risks: Optional[List[str]] = None,
        approved_tools: Optional[List[str]] = None,
    ) -> Optional[BackgroundTaskSession]:
        sess = self.get(task_id)
        changed = False
        if sess:
            with sess._lock:
                if sess.status == "requires_action":
                    sess.approval_state = {
                        "approved": True,
                        "scope": "task_execution",
                        "original_permission_mode": sess.permission_mode,
                        "approved_risks": list(approved_risks) if approved_risks is not None else ["safe", "mutating"],
                        "approved_tools": list(approved_tools or []),
                        "approved_at": time.time(),
                    }
                    sess._approve_ev.set()
                    sess.updated_at = time.time()
                    changed = True
            if changed:
                self._persist_session(sess)
        return sess

    def cancel(self, task_id: str) -> Optional[BackgroundTaskSession]:
        sess = self.get(task_id)
        changed = False
        if sess:
            with sess._lock:
                if sess.status not in _TERMINAL_STATES:
                    sess._cancelled = True
                    sess._cancel_ev.set()
                    sess._pause_ev.set()
                    sess._approve_ev.set()
                    sess.status = "cancelled"
                    sess.updated_at = time.time()
                    changed = True
            if changed:
                self._persist_session(sess)
        return sess

    def shutdown(self, wait: bool = False) -> None:
        self._executor.shutdown(wait=wait)


_GLOBAL_TASK_MANAGER = AdkTaskManager()


def get_task_manager() -> AdkTaskManager:
    return _GLOBAL_TASK_MANAGER
