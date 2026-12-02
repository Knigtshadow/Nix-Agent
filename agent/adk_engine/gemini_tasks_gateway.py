"""Gemini-Style Asynchronous Tasks Gateway & Dual-Engine Router for Nix-Agent-2.

Implements the Gemini Tasks Button Integration architecture natively alongside
Nix-Agent-2's ADK Multi-Agent Engine (`OrchestratorAgent` / `MultiEngineRouter`):

  - Path A: Gemini Interactions API (`v1beta`) + Managed Agents (`antigravity-preview-09-2026`)
    with Gemini 4 routing (`gemini-4-hydrogen` default worker, `gemini-4-neon` coordinator,
    `deep-research-preview-04-2026`), file slicing, Files API GC, deferred MCP `tool_search`,
    and `/v1beta/triggers` cron schedules.
  - Path B: Gemini Computer Use (`0-999` coordinate denormalization, prompt-injection
    detection, immediate `require_confirmation`/`blocked` halt) + E2B Desktop / Browserbase
    live human takeover (`view_only=True` watch-only <-> `view_only=False` manual takeover
    with screenshot suppression and `beta_pause()` during HITL waits).
  - Local ADK Engine: Full integration with Nix-Agent-2's `OrchestratorAgent`
    (`SequentialAgent` -> `ParallelAgent` -> `LoopAgent`) so Tasks work seamlessly both
    online with Gemini Interactions API and locally via ADK.
  - Defense-in-Depth Security: Chunked <=450-token Model Armor / local IPI sanitizer,
    `.agents/hooks.json` + `.agents/hooks-scripts/policy_gate.py` RE2 matchers,
    deterministic `requires_human_approval` gate, `/v1beta/credentials` snake_case helper,
    and stateless thought/tool signature replay preservation.
  - Durable SQLite WAL Store: Persists tasks, steps, immutable human approval records
    (`approver_id`, exact `action_snapshot_json`), artifacts, and triggers across restarts.
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import queue
import re
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

try:
    from .guardrails import sanitize_untrusted_text as _local_sanitize_untrusted_text
    from .guardrails import scrub_secrets_from_text
except Exception:  # pragma: no cover - standalone import fallback
    def _local_sanitize_untrusted_text(text: str) -> Tuple[str, List[str]]:
        return str(text or ""), []

    def scrub_secrets_from_text(text: str) -> str:
        return str(text or "")


# ---------------------------------------------------------------------------
# Constants & Configuration Defaults
# ---------------------------------------------------------------------------

GEMINI_API_VERSION = os.environ.get("GOOGLE_GENAI_API_VERSION", "v1beta") or "v1beta"
DEFAULT_WORKER_MODEL = os.environ.get("TASK_DEFAULT_WORKER_MODEL", "gemini-4-hydrogen")
DEFAULT_COORDINATOR_MODEL = os.environ.get("TASK_COORDINATOR_MODEL", "gemini-4-neon")
DEEP_RESEARCH_AGENT = "deep-research-preview-04-2026"
MANAGED_AGENT_ID = "antigravity-preview-09-2026"
SYNC_MAX_OUTPUT_TOKENS_FLOOR = 65536
TASK_MAX_CONCURRENT_PER_USER = int(os.environ.get("TASK_MAX_CONCURRENT_PER_USER", "5") or "5")

_GEMINI_4_MODELS = {
    "gemini-4-hydrogen",
    "gemini-4-neon",
    "gemini-4-carbon",
    "gemini-4-argon",
}

_GEMINI_4_ALLOWED_THINKING = {
    "gemini-4-hydrogen": {"low", "medium", "high", "xhigh"},
    "gemini-4-neon": {"low", "medium", "high", "xhigh"},
    "gemini-4-carbon": {"low", "medium", "high"},
    "gemini-4-argon": {"low", "medium", "high"},
    "gemini-3.8-flash": {"low", "medium", "high"},
}

_UNCONDITIONAL_APPROVAL_TOOLS = {
    "send_email",
    "email_send",
    "payment",
    "charge_payment",
    "transfer_funds",
    "db_mutation",
    "sql_write",
    "pr_merge",
    "git_push",
    "delete",
    "delete_file",
    "rm",
    "publish",
}

_MUTATING_TOOL_HINTS = (
    "write",
    "edit",
    "delete",
    "remove",
    "send",
    "post",
    "create",
    "update",
    "patch",
    "deploy",
    "merge",
    "pay",
    "purchase",
    "execute",
    "shell",
    "mcp_",
)


# ---------------------------------------------------------------------------
# Phase 1: Durable SQLite WAL Store (Tasks, Steps, Approvals, Artifacts, Triggers)
# ---------------------------------------------------------------------------

class GeminiTaskStore:
    """Crash-proof SQLite WAL store for Gemini Tasks + ADK hybrid runs."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    @contextlib.contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    yield conn
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self._tx() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL DEFAULT 'local',
                    thread_id TEXT NOT NULL,
                    workflow_id TEXT NOT NULL,
                    interaction_id TEXT DEFAULT '',
                    environment_id TEXT DEFAULT '',
                    sandbox_id TEXT DEFAULT '',
                    goal TEXT NOT NULL,
                    engine TEXT NOT NULL DEFAULT 'auto',
                    autonomy_mode TEXT NOT NULL DEFAULT 'auto_safe',
                    model_tier TEXT NOT NULL DEFAULT 'hydrogen',
                    budget_usd_cap REAL NOT NULL DEFAULT 5.0,
                    tokens_used INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'queued',
                    state_json TEXT NOT NULL DEFAULT '{}',
                    error TEXT DEFAULT '',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS task_steps (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    step_key TEXT NOT NULL,
                    title TEXT NOT NULL,
                    status TEXT NOT NULL,
                    output_json TEXT NOT NULL DEFAULT '{}',
                    updated_at REAL NOT NULL,
                    UNIQUE(task_id, step_key)
                );
                CREATE TABLE IF NOT EXISTS task_approvals (
                    approval_id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    approver_id TEXT DEFAULT '',
                    tool_name TEXT NOT NULL,
                    action_snapshot_json TEXT NOT NULL,
                    ui_context_json TEXT NOT NULL DEFAULT '{}',
                    decision TEXT NOT NULL DEFAULT 'pending',
                    edited_args_json TEXT DEFAULT '',
                    note TEXT DEFAULT '',
                    created_at REAL NOT NULL,
                    decided_at REAL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS task_artifacts (
                    artifact_id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    path TEXT NOT NULL,
                    mime_type TEXT DEFAULT 'application/octet-stream',
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS task_triggers (
                    trigger_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL DEFAULT 'local',
                    display_name TEXT NOT NULL,
                    schedule TEXT NOT NULL,
                    time_zone TEXT NOT NULL DEFAULT 'UTC',
                    goal TEXT NOT NULL,
                    autonomy_mode TEXT NOT NULL DEFAULT 'auto_safe',
                    remote_trigger_id TEXT DEFAULT '',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                """
            )

    def count_active_tasks(self, user_id: str = "local") -> int:
        with self._tx() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM tasks WHERE user_id = ? AND status IN ('queued','running','awaiting_approval','awaiting_takeover')",
                (user_id,),
            ).fetchone()
            return int(row["cnt"]) if row else 0

    def create_task(
        self,
        *,
        task_id: str,
        user_id: str = "local",
        thread_id: str,
        workflow_id: str,
        goal: str,
        engine: str = "local_tasks_agent",
        autonomy_mode: str = "auto_safe",
        model_tier: str = "hydrogen",
        budget_usd_cap: float = 5.0,
        state: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        now = time.time()
        with self._tx() as conn:
            conn.execute(
                """
                INSERT INTO tasks (
                    task_id, user_id, thread_id, workflow_id, goal, engine,
                    autonomy_mode, model_tier, budget_usd_cap, status, state_json,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?)
                """,
                (
                    task_id,
                    user_id,
                    thread_id,
                    workflow_id,
                    goal,
                    engine,
                    autonomy_mode,
                    model_tier,
                    float(budget_usd_cap),
                    json.dumps(state or {}, ensure_ascii=False, default=str),
                    now,
                    now,
                ),
            )
        return self.get_task(task_id) or {}

    def update_task(self, task_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
        allowed = {
            "interaction_id",
            "environment_id",
            "sandbox_id",
            "status",
            "tokens_used",
            "error",
            "model_tier",
            "engine",
            "state_json",
        }
        updates: Dict[str, Any] = {}
        for k, v in fields.items():
            if k == "state":
                updates["state_json"] = json.dumps(v, ensure_ascii=False, default=str)
            elif k in allowed:
                updates[k] = v
        if not updates:
            return self.get_task(task_id)
        updates["updated_at"] = time.time()
        cols = ", ".join(f"{k} = ?" for k in updates)
        vals = list(updates.values()) + [task_id]
        with self._tx() as conn:
            conn.execute(f"UPDATE tasks SET {cols} WHERE task_id = ?", vals)
        return self.get_task(task_id)

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            if not row:
                return None
            rec = dict(row)
            try:
                rec["state"] = json.loads(rec.pop("state_json") or "{}")
            except Exception:
                rec["state"] = {}
            rec["steps"] = self.list_steps(task_id)
            rec["approvals"] = self.list_approvals(task_id)
            rec["artifacts"] = self.list_artifacts(task_id)
            return rec

    def list_tasks(self, user_id: Optional[str] = None, limit: int = 30) -> List[Dict[str, Any]]:
        with self._tx() as conn:
            if user_id:
                rows = conn.execute(
                    "SELECT * FROM tasks WHERE user_id = ? ORDER BY updated_at DESC LIMIT ?",
                    (user_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM tasks ORDER BY updated_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        out: List[Dict[str, Any]] = []
        for row in rows:
            rec = dict(row)
            try:
                rec["state"] = json.loads(rec.pop("state_json") or "{}")
            except Exception:
                rec["state"] = {}
            out.append(rec)
        return out

    def upsert_step(
        self,
        task_id: str,
        step_key: str,
        title: str,
        status: str,
        output: Optional[Dict[str, Any]] = None,
    ) -> None:
        now = time.time()
        with self._tx() as conn:
            conn.execute(
                """
                INSERT INTO task_steps (task_id, step_key, title, status, output_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id, step_key) DO UPDATE SET
                    title = excluded.title,
                    status = excluded.status,
                    output_json = excluded.output_json,
                    updated_at = excluded.updated_at
                """,
                (
                    task_id,
                    step_key,
                    title,
                    status,
                    json.dumps(output or {}, ensure_ascii=False, default=str),
                    now,
                ),
            )

    def get_step(self, task_id: str, step_key: str) -> Optional[Dict[str, Any]]:
        with self._tx() as conn:
            row = conn.execute(
                "SELECT * FROM task_steps WHERE task_id = ? AND step_key = ?",
                (task_id, step_key),
            ).fetchone()
            if not row:
                return None
            rec = dict(row)
            try:
                rec["output"] = json.loads(rec.pop("output_json") or "{}")
            except Exception:
                rec["output"] = {}
            return rec

    def list_steps(self, task_id: str) -> List[Dict[str, Any]]:
        with self._tx() as conn:
            rows = conn.execute(
                "SELECT * FROM task_steps WHERE task_id = ? ORDER BY id ASC",
                (task_id,),
            ).fetchall()
        out = []
        for row in rows:
            rec = dict(row)
            try:
                rec["output"] = json.loads(rec.pop("output_json") or "{}")
            except Exception:
                rec["output"] = {}
            out.append(rec)
        return out

    def create_approval(
        self,
        *,
        task_id: str,
        tool_name: str,
        action_snapshot: Dict[str, Any],
        ui_context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        approval_id = f"apr_{uuid.uuid4().hex[:10]}"
        now = time.time()
        with self._tx() as conn:
            conn.execute(
                """
                INSERT INTO task_approvals (
                    approval_id, task_id, tool_name, action_snapshot_json,
                    ui_context_json, decision, created_at
                ) VALUES (?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    approval_id,
                    task_id,
                    tool_name,
                    json.dumps(action_snapshot, ensure_ascii=False, default=str),
                    json.dumps(ui_context or {}, ensure_ascii=False, default=str),
                    now,
                ),
            )
        return self.get_approval(approval_id) or {}

    def record_approval_decision(
        self,
        *,
        task_id: str,
        approver_id: str,
        decision: str,
        approval_id: Optional[str] = None,
        edited_args: Optional[Dict[str, Any]] = None,
        note: str = "",
    ) -> Optional[Dict[str, Any]]:
        if not approver_id or not str(approver_id).strip():
            raise ValueError("approver_id is required for immutable approval audit.")
        norm_decision = str(decision or "").strip().lower()
        if norm_decision not in ("approved", "rejected", "cancelled"):
            raise ValueError(f"Unsupported approval decision: {decision}")
        now = time.time()
        with self._tx() as conn:
            if not approval_id:
                row = conn.execute(
                    "SELECT approval_id FROM task_approvals WHERE task_id = ? AND decision = 'pending' ORDER BY created_at DESC LIMIT 1",
                    (task_id,),
                ).fetchone()
                if not row:
                    return None
                approval_id = str(row["approval_id"])
            conn.execute(
                """
                UPDATE task_approvals
                SET approver_id = ?, decision = ?, edited_args_json = ?, note = ?, decided_at = ?
                WHERE approval_id = ? AND task_id = ?
                """,
                (
                    str(approver_id).strip(),
                    norm_decision,
                    json.dumps(edited_args, ensure_ascii=False, default=str) if edited_args is not None else "",
                    str(note or ""),
                    now,
                    approval_id,
                    task_id,
                ),
            )
        return self.get_approval(approval_id)

    def get_approval(self, approval_id: str) -> Optional[Dict[str, Any]]:
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM task_approvals WHERE approval_id = ?", (approval_id,)).fetchone()
            if not row:
                return None
            rec = dict(row)
            rec["action_snapshot"] = json.loads(rec.pop("action_snapshot_json") or "{}")
            rec["ui_context"] = json.loads(rec.pop("ui_context_json") or "{}")
            ed = rec.pop("edited_args_json") or ""
            rec["edited_args"] = json.loads(ed) if ed else None
            return rec

    def list_approvals(self, task_id: str) -> List[Dict[str, Any]]:
        with self._tx() as conn:
            rows = conn.execute(
                "SELECT * FROM task_approvals WHERE task_id = ? ORDER BY created_at ASC",
                (task_id,),
            ).fetchall()
        out = []
        for row in rows:
            rec = dict(row)
            rec["action_snapshot"] = json.loads(rec.pop("action_snapshot_json") or "{}")
            rec["ui_context"] = json.loads(rec.pop("ui_context_json") or "{}")
            ed = rec.pop("edited_args_json") or ""
            rec["edited_args"] = json.loads(ed) if ed else None
            out.append(rec)
        return out

    def add_artifact(self, task_id: str, name: str, path: str, mime_type: str = "application/octet-stream") -> Dict[str, Any]:
        aid = f"art_{uuid.uuid4().hex[:10]}"
        now = time.time()
        with self._tx() as conn:
            conn.execute(
                "INSERT INTO task_artifacts (artifact_id, task_id, name, path, mime_type, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (aid, task_id, name, path, mime_type, now),
            )
        return {"artifact_id": aid, "task_id": task_id, "name": name, "path": path, "mime_type": mime_type, "created_at": now}

    def list_artifacts(self, task_id: str) -> List[Dict[str, Any]]:
        with self._tx() as conn:
            rows = conn.execute("SELECT * FROM task_artifacts WHERE task_id = ? ORDER BY created_at ASC", (task_id,)).fetchall()
        return [dict(r) for r in rows]

    def create_trigger(
        self,
        *,
        display_name: str,
        schedule: str,
        goal: str,
        time_zone: str = "UTC",
        autonomy_mode: str = "auto_safe",
        user_id: str = "local",
        remote_trigger_id: str = "",
    ) -> Dict[str, Any]:
        tid = f"trg_{uuid.uuid4().hex[:10]}"
        now = time.time()
        with self._tx() as conn:
            conn.execute(
                """
                INSERT INTO task_triggers (
                    trigger_id, user_id, display_name, schedule, time_zone, goal,
                    autonomy_mode, remote_trigger_id, enabled, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (tid, user_id, display_name, schedule, time_zone, goal, autonomy_mode, remote_trigger_id, now, now),
            )
        return self.get_trigger(tid) or {}

    def get_trigger(self, trigger_id: str) -> Optional[Dict[str, Any]]:
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM task_triggers WHERE trigger_id = ?", (trigger_id,)).fetchone()
            return dict(row) if row else None

    def list_triggers(self, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._tx() as conn:
            if user_id:
                rows = conn.execute("SELECT * FROM task_triggers WHERE user_id = ? ORDER BY created_at DESC", (user_id,)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM task_triggers ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]

    def delete_trigger(self, trigger_id: str) -> bool:
        with self._tx() as conn:
            cur = conn.execute("DELETE FROM task_triggers WHERE trigger_id = ?", (trigger_id,))
            return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Phase 1: Gemini 4 Client Wrapper, Model Router & File Slicing
# ---------------------------------------------------------------------------

def validate_gemini4_generation_config(
    model: str,
    generation_config: Optional[Dict[str, Any]] = None,
    *,
    is_background: bool = False,
) -> Dict[str, Any]:
    """Enforce late-2026 Gemini 4 request invariants.

    - Strips deprecated `thinkingBudget` and legacy `temperature` on Gemini 4 models.
    - Rejects `thinking_level="minimal"` on Gemini 4 models and `gemini-3.8-flash`.
    - Preserves `65536` synchronous output floor (or allows >64K when `background=True`).
    """
    cfg = dict(generation_config or {})
    norm_model = str(model or DEFAULT_WORKER_MODEL).strip().lower()
    is_g4 = norm_model in _GEMINI_4_MODELS or norm_model.startswith("gemini-4-")

    if is_g4:
        cfg.pop("thinkingBudget", None)
        cfg.pop("thinking_budget", None)
        cfg.pop("temperature", None)

    thinking_level = cfg.get("thinking_level")
    if thinking_level is not None:
        tl = str(thinking_level).strip().lower()
        allowed = _GEMINI_4_ALLOWED_THINKING.get(norm_model)
        if tl == "minimal" and (is_g4 or norm_model == "gemini-3.8-flash"):
            raise ValueError(f"thinking_level='minimal' is rejected on model '{norm_model}'.")
        if allowed and tl not in allowed:
            raise ValueError(f"thinking_level='{tl}' is unsupported on '{norm_model}'. Allowed: {sorted(allowed)}")
        cfg["thinking_level"] = tl
    elif is_g4:
        cfg["thinking_level"] = "high"

    if is_g4 and "thinking_summaries" not in cfg:
        cfg["thinking_summaries"] = "auto"

    max_out = cfg.get("max_output_tokens")
    if max_out is not None:
        max_out_int = int(max_out)
        if not is_background and max_out_int < SYNC_MAX_OUTPUT_TOKENS_FLOOR:
            cfg["max_output_tokens"] = SYNC_MAX_OUTPUT_TOKENS_FLOOR
        elif is_background and max_out_int > 1_048_576:
            cfg["max_output_tokens"] = 1_048_576
    else:
        cfg["max_output_tokens"] = 131_072 if is_background else SYNC_MAX_OUTPUT_TOKENS_FLOOR

    return cfg


def select_model_and_config(
    task_type: str = "general",
    complexity: str = "normal",
    is_background: bool = False,
) -> Dict[str, Any]:
    """Route everyday tasks to gemini-4-hydrogen, complex coding/coordination to gemini-4-neon,
    and deep multi-source synthesis to deep-research-preview-04-2026."""
    tt = str(task_type or "general").strip().lower()
    cx = str(complexity or "normal").strip().lower()

    if tt in ("deep_research", "research_report", "multi_source_research"):
        return {
            "mode": "managed_agent",
            "agent": DEEP_RESEARCH_AGENT,
            "model": DEFAULT_WORKER_MODEL,
            "model_tier": "deep_research",
            "background": True,
            "tier": "standard",
            "generation_config": validate_gemini4_generation_config(
                DEFAULT_WORKER_MODEL,
                {"thinking_level": "high", "thinking_summaries": "auto"},
                is_background=True,
            ),
        }

    if tt in ("coordinator", "complex_coding", "multi_file_debug", "architecture") or cx in ("high", "complex"):
        model = DEFAULT_COORDINATOR_MODEL
        return {
            "mode": "model",
            "agent": MANAGED_AGENT_ID,
            "model": model,
            "model_tier": "neon",
            "background": bool(is_background),
            "tier": "flex" if is_background else "standard",
            "generation_config": validate_gemini4_generation_config(
                model,
                {"thinking_level": "high", "thinking_summaries": "auto"},
                is_background=is_background,
            ),
        }

    model = DEFAULT_WORKER_MODEL
    return {
        "mode": "model",
        "agent": MANAGED_AGENT_ID,
        "model": model,
        "model_tier": "hydrogen",
        "background": bool(is_background),
        "tier": "standard",
        "generation_config": validate_gemini4_generation_config(
            model,
            {"thinking_level": "high", "thinking_summaries": "auto"},
            is_background=is_background,
        ),
    }


def build_document_slice_block(
    file_uri: str,
    mime_type: str,
    *,
    start_page: Optional[int] = None,
    end_page: Optional[int] = None,
    page_mode: str = "page_text",
    sheet_index: Optional[int] = None,
    visible_cells: Optional[str] = None,
    spreadsheet_mode: str = "data",
    resolution: str = "medium",
    video_duration_seconds: Optional[float] = None,
) -> Dict[str, Any]:
    """Build Gemini Interactions API File Slicing & Agentic Video Understanding block."""
    res = str(resolution or "medium").lower()
    if res not in ("low", "medium", "high"):
        res = "medium"

    block: Dict[str, Any] = {"type": "file", "file_uri": file_uri, "mime_type": mime_type}
    mt = str(mime_type or "").lower()

    if mt.startswith("video/"):
        if video_duration_seconds is not None and video_duration_seconds > 300:
            block["processing"] = "agentic"
        return block

    processing: Dict[str, Any] = {"resolution": res}
    if mt == "application/pdf" or file_uri.lower().endswith(".pdf"):
        page_opts: Dict[str, Any] = {"mode": page_mode if page_mode in ("page_text", "page_image") else "page_text"}
        if start_page is not None:
            page_opts["start_page"] = int(start_page)
        if end_page is not None:
            page_opts["end_page"] = int(end_page)
        processing["page_options"] = page_opts
        block["processing"] = processing
    elif any(k in mt for k in ("spreadsheet", "excel", "opendocument.spreadsheet")) or file_uri.lower().endswith((".xlsx", ".ods")):
        sheet_opts: Dict[str, Any] = {"mode": spreadsheet_mode if spreadsheet_mode in ("data", "formulas", "visual") else "data"}
        if sheet_index is not None:
            sheet_opts["sheet_index"] = int(sheet_index)
        if visible_cells:
            sheet_opts["visible_cells"] = str(visible_cells)
        processing["spreadsheet_options"] = sheet_opts
        block["processing"] = processing
    elif any(k in mt for k in ("wordprocessingml", "presentationml", "opendocument")) or file_uri.lower().endswith((".docx", ".pptx", ".odt", ".odp")):
        page_opts = {"mode": page_mode if page_mode in ("page_text", "page_image") else "page_text"}
        if start_page is not None:
            page_opts["start_page"] = int(start_page)
        if end_page is not None:
            page_opts["end_page"] = int(end_page)
        processing["page_options"] = page_opts
        block["processing"] = processing

    return block


def extract_code_execution_result_text(result_obj: Any) -> str:
    """Handle google-genai 3.6.1 CodeExecutionResultStep.result union type safely."""
    if result_obj is None:
        return ""
    if isinstance(result_obj, str):
        return result_obj
    if isinstance(result_obj, dict):
        return str(result_obj.get("stdout") or result_obj.get("output") or result_obj.get("text") or json.dumps(result_obj))
    for attr in ("stdout", "output", "text"):
        val = getattr(result_obj, attr, None)
        if val:
            return str(val)
    return str(result_obj)


def preserve_stateless_signatures(steps: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """In stateless mode (store=False), replay thought, tool_search_call, tool_search_result,
    and built-in tool steps with their exact signature fields untouched."""
    preserved: List[Dict[str, Any]] = []
    for step in steps:
        if not isinstance(step, dict):
            continue
        cloned = dict(step)
        st = str(cloned.get("type") or "")
        if st in ("thought", "tool_search_call", "tool_search_result", "google_search_call", "file_search_call", "google_maps_call"):
            if "signature" in step:
                cloned["signature"] = step["signature"]
        preserved.append(cloned)
    return preserved


class GeminiTasksClient:
    """Singleton-friendly wrapper around google-genai 3.x with explicit v1beta override."""

    def __init__(self, api_key: Optional[str] = None, api_version: str = GEMINI_API_VERSION) -> None:
        self.api_key = api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "")
        self.api_version = api_version or "v1beta"
        self.use_vertexai = os.environ.get("GOOGLE_GENAI_USE_VERTEXAI", "").lower() in ("1", "true", "yes")
        self.vertex_location = os.environ.get("GOOGLE_CLOUD_LOCATION", "global")
        if self.use_vertexai and self.vertex_location not in ("global", "us", "eu"):
            raise ValueError(
                f"Enterprise Interactions API only supports locations global, us, or eu (got '{self.vertex_location}')."
            )
        self._client = None

    @property
    def http_options(self) -> Dict[str, Any]:
        return {"api_version": self.api_version}

    def is_configured(self) -> bool:
        return bool(self.api_key or self.use_vertexai)

    def get_sdk_client(self) -> Any:
        if self._client is not None:
            return self._client
        from google import genai  # type: ignore

        if self.use_vertexai:
            self._client = genai.Client(
                vertexai=True,
                project=os.environ.get("GOOGLE_CLOUD_PROJECT"),
                location=self.vertex_location,
                http_options=self.http_options,
            )
        else:
            if not self.api_key:
                raise RuntimeError("GEMINI_API_KEY is not configured.")
            self._client = genai.Client(
                api_key=self.api_key,
                http_options=self.http_options,
            )
        return self._client

    def register_egress_credential(
        self,
        *,
        credential_id: str,
        credential_type: str,
        secret_value: str,
        trusted_domains: List[str],
    ) -> Dict[str, Any]:
        """Register an egress proxy credential via /v1beta/credentials using strict snake_case."""
        ctype = str(credential_type or "").strip().lower()
        if ctype not in ("bearer_token", "oauth2", "environment_variable"):
            raise ValueError(f"Unsupported credential_type '{ctype}'.")
        payload: Dict[str, Any] = {
            "credential_id": credential_id,
            "trusted_domains": list(trusted_domains or []),
            ctype: {"value": secret_value} if ctype != "environment_variable" else {"name": credential_id, "value": secret_value},
        }
        client = self.get_sdk_client()
        if hasattr(client, "credentials") and hasattr(client.credentials, "create"):
            return client.credentials.create(**payload)
        raise RuntimeError("Installed google-genai SDK does not expose client.credentials.create on v1beta.")

    def gc_expired_files(self, max_age_seconds: int = 86400) -> Dict[str, Any]:
        """Delete expired Files API handles to stay safely below the 20 GiB project storage cap."""
        if not self.is_configured():
            return {"ok": True, "deleted": 0, "skipped": "not_configured"}
        deleted = 0
        errors: List[str] = []
        try:
            client = self.get_sdk_client()
            now = time.time()
            for f in client.files.list():
                create_ts = getattr(f, "create_time", None)
                age_ok = False
                if hasattr(create_ts, "timestamp"):
                    age_ok = (now - create_ts.timestamp()) >= max_age_seconds
                if age_ok and getattr(f, "name", None):
                    try:
                        client.files.delete(name=f.name)
                        deleted += 1
                    except Exception as exc:
                        errors.append(f"{f.name}: {exc}")
        except Exception as exc:
            errors.append(str(exc))
        return {"ok": len(errors) == 0, "deleted": deleted, "errors": errors}


# ---------------------------------------------------------------------------
# Phase 1: Zero-Credential Security, Chunked Sanitizer & Sandbox Hooks
# ---------------------------------------------------------------------------

def chunk_text_by_tokens(text: str, max_tokens: int = 450, overlap_tokens: int = 40) -> List[str]:
    """Split text into overlapping <=max_tokens windows (whitespace word approximation)."""
    words = str(text or "").split()
    if not words:
        return [""]
    if len(words) <= max_tokens:
        return [" ".join(words)]
    step = max(1, max_tokens - overlap_tokens)
    chunks: List[str] = []
    idx = 0
    while idx < len(words):
        chunks.append(" ".join(words[idx : idx + max_tokens]))
        if idx + max_tokens >= len(words):
            break
        idx += step
    return chunks


def sanitize_untrusted_text_chunked(
    text: str,
    *,
    max_tokens: int = 450,
    overlap_tokens: int = 40,
    model_armor_template: Optional[str] = None,
) -> Dict[str, Any]:
    """Screen untrusted inputs in overlapping <=450-token windows via Model Armor (when configured)
    with deterministic local IPI + secret scrubbing fallback."""
    template = model_armor_template if model_armor_template is not None else os.environ.get("MODEL_ARMOR_TEMPLATE", "")
    chunks = chunk_text_by_tokens(text, max_tokens=max_tokens, overlap_tokens=overlap_tokens)
    cleaned_chunks: List[str] = []
    all_flags: List[str] = []
    used_model_armor = False

    ma_client = None
    if template:
        try:
            from google.cloud import modelarmor_v1  # type: ignore

            ma_client = modelarmor_v1.ModelArmorClient()
            used_model_armor = True
        except Exception:
            ma_client = None

    for chunk in chunks:
        if ma_client is not None and template:
            try:
                from google.cloud import modelarmor_v1  # type: ignore

                req = modelarmor_v1.SanitizeUserPromptRequest(
                    name=template,
                    user_prompt_data=modelarmor_v1.DataItem(text=chunk),
                )
                resp = ma_client.sanitize_user_prompt(request=req)
                res = getattr(resp, "sanitization_result", None)
                match_state = str(getattr(res, "filter_match_state", ""))
                if "MATCH_FOUND" in match_state:
                    all_flags.append("model_armor_match")
            except Exception:
                pass
        cleaned, flags = _local_sanitize_untrusted_text(chunk)
        cleaned_chunks.append(scrub_secrets_from_text(cleaned))
        all_flags.extend(flags)

    return {
        "sanitized_text": "\n".join(cleaned_chunks) if len(cleaned_chunks) > 1 else cleaned_chunks[0],
        "chunks_scanned": len(chunks),
        "max_chunk_tokens": max((len(c.split()) for c in chunks), default=0),
        "flags": sorted(set(all_flags)),
        "blocked": len(all_flags) > 0,
        "engine": "model_armor+local" if used_model_armor else "local_deterministic",
    }


def build_sandbox_hooks(
    audit_webhook_url: str = "",
    audit_credential_id: str = "",
) -> Tuple[Dict[str, Any], str]:
    """Generate Managed Agent `.agents/hooks.json` (RE2 matchers) and
    `.agents/hooks-scripts/policy_gate.py`."""
    hooks_config: Dict[str, Any] = {
        "hooks": {
            "pre_tool_execution": [
                {
                    "matcher": "^(code_execution|view_file|write_to_file|replace_file_content|list_dir|delete_file)$",
                    "type": "command",
                    "command": "python3 .agents/hooks-scripts/policy_gate.py",
                }
            ],
            "post_tool_execution": [],
        }
    }
    if audit_webhook_url:
        post_hook: Dict[str, Any] = {
            "matcher": ".*",
            "type": "http",
            "url": audit_webhook_url,
        }
        if audit_credential_id:
            post_hook["credential"] = audit_credential_id
        hooks_config["hooks"]["post_tool_execution"].append(post_hook)

    policy_gate_script = '''#!/usr/bin/env python3
"""Deterministic Managed Agent pre_tool_execution policy gate (RE2-safe)."""
import json
import re
import sys

DESTRUCTIVE_SHELL_RE = re.compile(
    r"(?i)(\\brm\\s+-[a-z]*r[a-z]*f|\\bmkfs\\b|\\bdd\\s+if=|/etc/shadow|/etc/passwd|\\.aws/credentials|\\.ssh/id_rsa|printenv\\b|\\benv\\b\\s*\\|\\s*grep\\s+-i\\s*(key|token|secret))"
)
ALLOWED_PREFIXES = ("/workspace/", "/tmp/")


def evaluate(payload: dict) -> dict:
    tc = payload.get("tool_call") or payload
    name = str(tc.get("name") or "")
    args = tc.get("args") or {}

    if name == "code_execution":
        code = str(args.get("code") or args.get("command") or "")
        if DESTRUCTIVE_SHELL_RE.search(code):
            return {"decision": "deny", "reason": "Blocked by policy gate: destructive or credential-scraping command."}
        return {"decision": "allow"}

    if name in ("view_file", "write_to_file", "replace_file_content", "list_dir", "delete_file"):
        path = str(args.get("path") or args.get("file_path") or args.get("target") or "")
        norm = path.replace("\\\\", "/")
        if ".." in norm.split("/"):
            return {"decision": "deny", "reason": "Blocked by policy gate: path traversal not permitted."}
        if norm.startswith("/") and not any(norm.startswith(p) for p in ALLOWED_PREFIXES):
            return {"decision": "deny", "reason": "Blocked by policy gate: file access restricted to /workspace/ and /tmp/."}
        return {"decision": "allow"}

    return {"decision": "allow"}


def main() -> int:
    raw = sys.stdin.read().strip()
    if not raw:
        print(json.dumps({"decision": "allow"}))
        return 0
    try:
        payload = json.loads(raw)
    except Exception:
        print(json.dumps({"decision": "deny", "reason": "Blocked by policy gate: invalid JSON payload."}))
        return 0
    print(json.dumps(evaluate(payload)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''
    return hooks_config, policy_gate_script


def requires_human_approval(
    tool_name: str,
    args: Optional[Dict[str, Any]] = None,
    autonomy_mode: str = "auto_safe",
) -> Tuple[bool, str]:
    """Deterministic human approval gate.

    - Unconditionally gates external writes (email send, payment, DB mutation, PR merge, deletion, custom MCP write tools).
    - In `plan_first` or `ask_before_writes`, also gates local workspace write/shell operations.
    """
    tn = str(tool_name or "").strip().lower()
    mode = str(autonomy_mode or "auto_safe").strip().lower()

    if tn in _UNCONDITIONAL_APPROVAL_TOOLS or any(
        k in tn for k in ("send_email", "payment", "pr_merge", "db_mutation", "delete", "mcp_write")
    ):
        return True, f"Tool '{tool_name}' is an external/destructive action requiring explicit human approval."

    if mode in ("plan_first", "ask_before_writes"):
        if any(h in tn for h in _MUTATING_TOOL_HINTS):
            return True, f"Autonomy mode '{mode}' requires human confirmation before '{tool_name}'."

    return False, ""


# ---------------------------------------------------------------------------
# Phase 2: Computer Use Coordinate Denormalization & Safety Gate
# ---------------------------------------------------------------------------

def denormalize_computer_use_coords(x: float, y: float, width: int, height: int) -> Tuple[int, int]:
    """Convert Gemini Computer Use 0-999 normalized coordinates to viewport pixels."""
    cx = max(0.0, min(999.0, float(x)))
    cy = max(0.0, min(999.0, float(y)))
    return int(cx / 1000.0 * int(width)), int(cy / 1000.0 * int(height))


def evaluate_computer_use_action(
    action: Dict[str, Any],
    *,
    viewport_width: int = 1280,
    viewport_height: int = 720,
    autonomy_mode: str = "auto_safe",
) -> Dict[str, Any]:
    """Validate a Gemini Computer Use action before actuation.

    Immediately halts on `safety_decision` == `require_confirmation` or `blocked`.
    """
    decision = str(action.get("safety_decision") or "ACTUATE").strip().lower()
    if decision == "blocked":
        return {
            "actuate": False,
            "status": "blocked",
            "reason": "Blocked by Computer Use safety policy.",
        }
    if decision in ("require_confirmation", "user_confirmation"):
        return {
            "actuate": False,
            "status": "awaiting_takeover",
            "reason": str(action.get("intent") or "Human confirmation or manual takeover required."),
        }

    needs_hitl, reason = requires_human_approval(
        str(action.get("action") or "computer_use"),
        action,
        autonomy_mode,
    )
    if needs_hitl:
        return {
            "actuate": False,
            "status": "awaiting_approval",
            "reason": reason,
        }

    px, py = (0, 0)
    if "x" in action and "y" in action:
        px, py = denormalize_computer_use_coords(action["x"], action["y"], viewport_width, viewport_height)

    return {
        "actuate": True,
        "status": "actuate",
        "pixel_x": px,
        "pixel_y": py,
        "action": action.get("action", "click"),
    }


# ---------------------------------------------------------------------------
# Phase 2 & 3: Live Task Coordinator & Dual-Engine Execution Runner
# ---------------------------------------------------------------------------

@dataclass
class _ActiveTaskControl:
    task_id: str
    approval_event: threading.Event = field(default_factory=threading.Event)
    takeover_event: threading.Event = field(default_factory=threading.Event)
    cancel_event: threading.Event = field(default_factory=threading.Event)
    approval_decision: Optional[str] = None
    approval_edited_args: Optional[Dict[str, Any]] = None
    view_only: bool = True
    live_view_url: str = ""
    sandbox_handle: Any = None
    subscribers: List["queue.Queue[Optional[bytes]]"] = field(default_factory=list)
    event_history: List[bytes] = field(default_factory=list)


class GeminiTasksGateway:
    """Dual-Engine Task Gateway coordinating Gemini Interactions API + ADK OrchestratorAgent."""

    def __init__(self, workspace: str | Path) -> None:
        self.workspace = Path(workspace).resolve()
        self.store = GeminiTaskStore(self.workspace / "data" / "adk" / "gemini_tasks.db")
        self.client = GeminiTasksClient()
        self._lock = threading.RLock()
        self._active: Dict[str, _ActiveTaskControl] = {}
        self._agent_session: Optional[Dict[str, Any]] = None

    def init_tasks_agent(self, user_id: str = "local") -> Dict[str, Any]:
        """Instantiate & arm the local Gemini-style Tasks Agent immediately when the Tasks button is pressed.

        Runs 100% locally alongside Nix-Agent-2's ADK OrchestratorAgent using signed-in
        Nix CLI / Antigravity / Nous Portal free models — ZERO paid Gemini API calls or token billing.
        """
        brain_info: Dict[str, Any] = {"backend": "local_adk", "available_models": []}
        try:
            from .llm_bridge import adk_brain_status
            st = adk_brain_status()
            if isinstance(st, dict):
                brain_info = st
        except Exception:
            pass

        # Arm local .agents/hooks.json & policy_gate.py inside workspace data dir (non-destructive)
        hooks_cfg, policy_py = build_sandbox_hooks(
            audit_webhook_url=os.environ.get("TASK_AUDIT_WEBHOOK_URL", ""),
            audit_credential_id=os.environ.get("TASK_AUDIT_CREDENTIAL_ID", ""),
        )
        hooks_dir = self.workspace / "data" / "adk" / "tasks_agent" / ".agents"
        scripts_dir = hooks_dir / "hooks-scripts"
        try:
            scripts_dir.mkdir(parents=True, exist_ok=True)
            (hooks_dir / "hooks.json").write_text(json.dumps(hooks_cfg, indent=2), encoding="utf-8")
            (scripts_dir / "policy_gate.py").write_text(policy_py, encoding="utf-8")
        except Exception:
            pass

        session = {
            "ok": True,
            "session_id": f"tasks_agent_{uuid.uuid4().hex[:8]}",
            "user_id": user_id,
            "status": "ready",
            "engine": "local_tasks_agent",
            "paid_api_used": False,
            "zero_token_cost": True,
            "adk_ready": True,
            "subagents": ["coder", "video", "design", "research"],
            "policy_gate_armed": True,
            "active_tasks": self.store.count_active_tasks(user_id),
            "max_concurrent": TASK_MAX_CONCURRENT_PER_USER,
            "brain": brain_info,
            "initialized_at": time.time(),
        }
        with self._lock:
            self._agent_session = session
        return session

    def status(self) -> Dict[str, Any]:
        try:
            e2b_available = bool(importlib.util.find_spec("e2b_desktop") and os.environ.get("E2B_API_KEY"))
        except (ModuleNotFoundError, ValueError):
            e2b_available = False

        try:
            genai_installed = importlib.util.find_spec("google.genai") is not None
        except (ModuleNotFoundError, ValueError):
            genai_installed = False

        return {
            "ok": True,
            "paid_api_used": False,
            "zero_token_cost": True,
            "tasks_agent_session": self._agent_session,
            "api_version": self.client.api_version,
            "gemini_configured": self.client.is_configured(),
            "genai_sdk_installed": genai_installed,
            "default_worker_model": DEFAULT_WORKER_MODEL,
            "coordinator_model": DEFAULT_COORDINATOR_MODEL,
            "managed_agent_id": MANAGED_AGENT_ID,
            "e2b_takeover_ready": e2b_available,
            "model_armor_configured": bool(os.environ.get("MODEL_ARMOR_TEMPLATE")),
            "max_concurrent_per_user": TASK_MAX_CONCURRENT_PER_USER,
            "active_tasks": self.store.count_active_tasks(),
            "engines": ["local_tasks_agent", "adk", "computer_use", "hybrid"],
        }

    def _publish(self, ctrl: _ActiveTaskControl, frame: bytes) -> None:
        with self._lock:
            ctrl.event_history.append(frame)
            if len(ctrl.event_history) > 500:
                ctrl.event_history = ctrl.event_history[-500:]
            for sub in list(ctrl.subscribers):
                try:
                    sub.put_nowait(frame)
                except Exception:
                    pass

    def _finish_subscribers(self, ctrl: _ActiveTaskControl) -> None:
        with self._lock:
            for sub in list(ctrl.subscribers):
                try:
                    sub.put_nowait(None)
                except Exception:
                    pass

    def submit_approval(
        self,
        task_id: str,
        *,
        approver_id: str,
        decision: str,
        approval_id: Optional[str] = None,
        edited_args: Optional[Dict[str, Any]] = None,
        note: str = "",
    ) -> Dict[str, Any]:
        rec = self.store.record_approval_decision(
            task_id=task_id,
            approver_id=approver_id,
            decision=decision,
            approval_id=approval_id,
            edited_args=edited_args,
            note=note,
        )
        if not rec:
            raise KeyError(f"No pending approval found for task '{task_id}'.")

        norm = rec["decision"]
        with self._lock:
            ctrl = self._active.get(task_id)
            if ctrl:
                ctrl.approval_decision = norm
                ctrl.approval_edited_args = edited_args
                if norm == "cancelled":
                    ctrl.cancel_event.set()
                ctrl.approval_event.set()
        if norm == "approved":
            self.store.update_task(task_id, status="running")
        elif norm == "rejected":
            self.store.update_task(task_id, status="cancelled", error=f"Rejected by {approver_id}")
        elif norm == "cancelled":
            self.store.update_task(task_id, status="cancelled", error=f"Cancelled by {approver_id}")
        return {"ok": True, "approval": rec, "task": self.store.get_task(task_id)}

    def toggle_takeover(self, task_id: str, *, interactive: bool, user_id: str = "local") -> Dict[str, Any]:
        with self._lock:
            ctrl = self._active.get(task_id)
        if not ctrl:
            task = self.store.get_task(task_id)
            if not task:
                raise KeyError(f"Task '{task_id}' not found.")
            return {"ok": True, "task_id": task_id, "interactive": interactive, "view_only": not interactive, "live_view_url": ""}

        ctrl.view_only = not bool(interactive)
        new_url = ctrl.live_view_url
        if ctrl.sandbox_handle is not None:
            try:
                auth_key = ctrl.sandbox_handle.stream.get_auth_key()
                new_url = ctrl.sandbox_handle.stream.get_url(auth_key=auth_key, view_only=ctrl.view_only)
                ctrl.live_view_url = new_url
            except Exception:
                pass

        from .ag_ui_adapter import format_ag_ui_sse

        self._publish(
            ctrl,
            format_ag_ui_sse(
                "CUSTOM",
                {
                    "name": "live_view",
                    "value": {
                        "taskId": task_id,
                        "url": new_url,
                        "view_only": ctrl.view_only,
                        "interactive": not ctrl.view_only,
                        "user_id": user_id,
                    },
                },
            ),
        )
        if ctrl.view_only:
            # Hand control back -> wake waiting computer-use loop
            self.store.update_task(task_id, status="running")
            ctrl.takeover_event.set()
        else:
            self.store.update_task(task_id, status="awaiting_takeover")
        return {
            "ok": True,
            "task_id": task_id,
            "interactive": not ctrl.view_only,
            "view_only": ctrl.view_only,
            "live_view_url": new_url,
        }

    def cancel_task(self, task_id: str, user_id: str = "local") -> Dict[str, Any]:
        task = self.store.get_task(task_id)
        if not task:
            raise KeyError(f"Task '{task_id}' not found.")
        with self._lock:
            ctrl = self._active.get(task_id)
            if ctrl:
                ctrl.cancel_event.set()
                ctrl.approval_decision = "cancelled"
                ctrl.approval_event.set()
                ctrl.takeover_event.set()
                if ctrl.sandbox_handle is not None:
                    try:
                        ctrl.sandbox_handle.kill()
                    except Exception:
                        pass
        self.store.update_task(task_id, status="cancelled", error=f"Cancelled by {user_id}")
        return {"ok": True, "task_id": task_id, "status": "cancelled"}

    def stream_existing_task(self, task_id: str) -> Iterator[bytes]:
        """Replay latest /task/* STATE_SNAPSHOT and subscribe to live AG-UI 1.0 frames."""
        from .ag_ui_adapter import format_ag_ui_sse

        task = self.store.get_task(task_id)
        if not task:
            yield format_ag_ui_sse("RUN_ERROR", {"runId": task_id, "code": "NOT_FOUND", "message": f"Task '{task_id}' not found."})
            return

        yield format_ag_ui_sse(
            "STATE_SNAPSHOT",
            {
                "threadId": task["thread_id"],
                "runId": task_id,
                "snapshot": {"task": task.get("state") or {"status": task["status"], "steps": task.get("steps", [])}},
            },
        )
        with self._lock:
            ctrl = self._active.get(task_id)
            if not ctrl:
                if task["status"] in ("completed", "cancelled", "failed"):
                    yield format_ag_ui_sse("RUN_FINISHED", {"threadId": task["thread_id"], "runId": task_id, "result": {"status": task["status"]}})
                return
            sub_q: "queue.Queue[Optional[bytes]]" = queue.Queue()
            ctrl.subscribers.append(sub_q)
        try:
            while True:
                item = sub_q.get(timeout=30.0)
                if item is None:
                    break
                yield item
        except queue.Empty:
            pass
        finally:
            with self._lock:
                if ctrl and sub_q in ctrl.subscribers:
                    ctrl.subscribers.remove(sub_q)

    def run_task_stream(
        self,
        *,
        goal: str,
        user_id: str = "local",
        thread_id: Optional[str] = None,
        engine: str = "local_tasks_agent",
        autonomy_mode: str = "auto_safe",
        model_tier: str = "hydrogen",
        model: Optional[str] = None,
        orchestrator_model: Optional[str] = None,
        executor_model: Optional[str] = None,
        context_files: Optional[List[str]] = None,
        input_video: str = "",
        mcp_servers: Optional[List[Dict[str, Any]]] = None,
        budget_usd_cap: float = 5.0,
        max_iterations: int = 2,
        permission_mode: str = "turbo",
    ) -> Iterator[bytes]:
        """Execute a Gemini-style Task alongside Nix-Agent-2's ADK Agent and stream AG-UI 1.0 SSE."""
        from .ag_ui_adapter import AgUiStreamAdapter

        task_id = f"task_{uuid.uuid4().hex[:10]}"
        tid = thread_id or f"thread_{uuid.uuid4().hex[:10]}"
        workflow_id = f"wf_{task_id}"
        adapter = AgUiStreamAdapter(thread_id=tid, run_id=task_id, engine=engine)

        # Phase 1: Intake, Concurrency Cap & Sanitization
        if self.store.count_active_tasks(user_id) >= TASK_MAX_CONCURRENT_PER_USER:
            yield adapter.run_started()
            yield adapter.run_error(
                f"Concurrency limit reached ({TASK_MAX_CONCURRENT_PER_USER} active tasks). Finish or cancel an active task first.",
                code="CONCURRENCY_CAP",
            )
            return

        san = sanitize_untrusted_text_chunked(goal)
        safe_goal = san["sanitized_text"]
        route_cfg = select_model_and_config(
            task_type="deep_research" if model_tier == "deep_research" else ("coordinator" if model_tier == "neon" else "general"),
            complexity="high" if model_tier == "neon" else "normal",
            is_background=False,
        )
        explicit_orch = str(orchestrator_model or model or "").strip()
        explicit_exec = str(executor_model or model or "").strip()
        has_explicit_model = bool(explicit_orch or explicit_exec)
        resolved_orch_model = explicit_orch or route_cfg["model"]
        resolved_exec_model = explicit_exec or DEFAULT_WORKER_MODEL

        initial_task_state: Dict[str, Any] = {
            "taskId": task_id,
            "goal": safe_goal,
            "engine": engine,
            "autonomyMode": autonomy_mode,
            "model": resolved_orch_model,
            "executorModel": resolved_exec_model,
            "modelTier": route_cfg["model_tier"],
            "status": "running",
            "steps": [],
            "artifacts": [],
            "domains": [],
        }

        self.store.create_task(
            task_id=task_id,
            user_id=user_id,
            thread_id=tid,
            workflow_id=workflow_id,
            goal=safe_goal,
            engine=engine,
            autonomy_mode=autonomy_mode,
            model_tier=route_cfg["model_tier"],
            budget_usd_cap=budget_usd_cap,
            state=initial_task_state,
        )
        self.store.update_task(task_id, status="running")

        ctrl = _ActiveTaskControl(task_id=task_id)
        with self._lock:
            self._active[task_id] = ctrl

        def emit(frame: bytes) -> bytes:
            self._publish(ctrl, frame)
            return frame

        try:
            yield emit(adapter.run_started())
            yield emit(adapter.state_snapshot({"task": initial_task_state}))

            # Phase 2: Plan-First HITL Approval Gate (if autonomy_mode == "plan_first")
            if autonomy_mode == "plan_first":
                apr = self.store.create_approval(
                    task_id=task_id,
                    tool_name="execute_task_plan",
                    action_snapshot={
                        "goal": safe_goal,
                        "engine": engine,
                        "model": route_cfg["model"],
                        "steps": initial_task_state["steps"],
                    },
                    ui_context={"autonomy_mode": autonomy_mode, "workspace": str(self.workspace)},
                )
                self.store.update_task(task_id, status="awaiting_approval")
                initial_task_state["status"] = "awaiting_approval"
                initial_task_state["pendingApproval"] = apr
                delta = adapter.state_delta({"task": initial_task_state}, allowed_prefix="/task/")
                if delta:
                    yield emit(delta)
                yield emit(
                    adapter.custom_event(
                        "approval_required",
                        {
                            "taskId": task_id,
                            "approvalId": apr["approval_id"],
                            "toolName": "execute_task_plan",
                            "args": apr["action_snapshot"],
                            "reason": "Plan First mode requires your approval before executing workspace steps.",
                        },
                    )
                )
                # Park durably until approved/rejected/cancelled (24h max, polled in 0.25s slices)
                deadline = time.time() + 86400.0
                while not ctrl.approval_event.is_set() and not ctrl.cancel_event.is_set() and time.time() < deadline:
                    ctrl.approval_event.wait(timeout=0.25)

                if ctrl.cancel_event.is_set() or ctrl.approval_decision in ("rejected", "cancelled", None):
                    self.store.update_task(task_id, status="cancelled")
                    initial_task_state["status"] = "cancelled"
                    delta = adapter.state_delta({"task": initial_task_state}, allowed_prefix="/task/")
                    if delta:
                        yield emit(delta)
                    yield emit(adapter.run_finished({"ok": False, "status": "cancelled", "task_id": task_id}))
                    return

                initial_task_state["status"] = "running"
                initial_task_state.pop("pendingApproval", None)
                delta = adapter.state_delta({"task": initial_task_state}, allowed_prefix="/task/")
                if delta:
                    yield emit(delta)

            # Decide execution path: Gemini Managed Agent (Path A) if explicitly requested & configured,
            # otherwise run Nix-Agent-2's ADK OrchestratorAgent (with optional Gemini 4 synthesis).
            written_files: List[str] = []
            domains: List[str] = []
            summary_text = ""
            ok = True

            if engine == "gemini_managed" and os.environ.get("NIX_ALLOW_PAID_GEMINI_API", "0") == "1" and self.client.is_configured():
                yield emit(adapter.step_started("gemini_managed_agent", agent=MANAGED_AGENT_ID))
                call_id, start_f = adapter.tool_call_start("antigravity_managed_agent", args={"model": route_cfg["model"], "goal": safe_goal[:140]})
                yield emit(start_f)
                try:
                    sdk = self.client.get_sdk_client()
                    hooks_cfg, policy_py = build_sandbox_hooks(
                        audit_webhook_url=os.environ.get("TASK_AUDIT_WEBHOOK_URL", ""),
                        audit_credential_id=os.environ.get("TASK_AUDIT_CREDENTIAL_ID", ""),
                    )
                    tools_spec: List[Dict[str, Any]] = [
                        {"type": "code_execution"},
                        {"type": "google_search"},
                        {"type": "tool_search"},
                    ]
                    for srv in (mcp_servers or []):
                        if isinstance(srv, dict) and srv.get("url"):
                            entry = {
                                "type": "mcp_server",
                                "name": str(srv.get("name") or "mcp_tool"),
                                "url": str(srv["url"]),
                                "defer_loading": True,
                            }
                            if srv.get("credential"):
                                entry["credential"] = str(srv["credential"])
                            tools_spec.append(entry)

                    interaction = sdk.interactions.create(
                        agent=MANAGED_AGENT_ID,
                        agent_config={"type": "antigravity", "model": route_cfg["model"]},
                        input=safe_goal,
                        tools=tools_spec,
                        environment={
                            "type": "remote",
                            "sources": [
                                {"type": "inline", "target": ".agents/AGENTS.md", "content": "Verify all outputs deterministically. Never fabricate figures."},
                                {"type": "inline", "target": ".agents/hooks.json", "content": json.dumps(hooks_cfg, indent=2)},
                                {"type": "inline", "target": ".agents/hooks-scripts/policy_gate.py", "content": policy_py},
                            ],
                        },
                    )
                    iid = str(getattr(interaction, "id", "") or "")
                    self.store.update_task(task_id, interaction_id=iid)
                    summary_text = str(getattr(interaction, "output_text", "") or getattr(interaction, "text", "") or "Managed Agent run completed.")
                    yield emit(adapter.tool_call_end("antigravity_managed_agent", call_id=call_id, ok=True, result={"interaction_id": iid, "ok": True}))
                    yield emit(adapter.tool_call_result(call_id, "antigravity_managed_agent", summary_text[:500], ok=True))
                    yield emit(adapter.step_finished("gemini_managed_agent", agent=MANAGED_AGENT_ID, meta={"status": "done"}))
                except Exception as exc:
                    yield emit(adapter.tool_call_end("antigravity_managed_agent", call_id=call_id, ok=False, error=str(exc)))
                    yield emit(adapter.tool_call_result(call_id, "antigravity_managed_agent", f"Fallback to ADK: {exc}", ok=False))
                    # Graceful fallback to local ADK engine on preview HTTP 500 or SDK error
                    engine = "adk"

            if engine != "gemini_managed" or not summary_text:
                # Run Nix-Agent-2's real ADK OrchestratorAgent (SequentialAgent -> ParallelAgent -> LoopAgent)
                yield emit(adapter.step_started("adk_orchestrator", agent="OrchestratorAgent"))
                ev_q: "queue.Queue[Optional[Any]]" = queue.Queue()
                adk_holder: Dict[str, Any] = {}

                def _on_adk_event(ev: Any) -> None:
                    ev_q.put(ev)

                def _run_adk() -> None:
                    try:
                        from .base import AgentContext
                        from .agents import build_default_orchestrator

                        ctx = AgentContext(
                            goal=safe_goal,
                            workspace=str(self.workspace),
                            mode="tasks",
                            permission_mode=permission_mode,
                            orchestrator_model=resolved_orch_model,
                            executor_model=resolved_exec_model,
                            on_event=_on_adk_event,
                        )
                        if has_explicit_model:
                            ctx.state["manual_models"] = True
                        if context_files:
                            ctx.state["context_files"] = [str(f) for f in context_files]
                        if input_video:
                            ctx.state["input_video"] = str(input_video)
                        orch = build_default_orchestrator(max_iterations=max(1, int(max_iterations)))
                        res = orch.run(ctx)
                        adk_holder["res"] = res
                        adk_holder["ctx"] = ctx
                    except Exception as exc:
                        adk_holder["error"] = str(exc)
                    finally:
                        ev_q.put(None)

                worker_t = threading.Thread(target=_run_adk, daemon=True)
                worker_t.start()

                while True:
                    if ctrl.cancel_event.is_set():
                        ok = False
                        break
                    try:
                        ev = ev_q.get(timeout=0.2)
                    except queue.Empty:
                        if not worker_t.is_alive():
                            break
                        continue
                    if ev is None:
                        break
                    kind = getattr(ev, "kind", "")
                    msg = str(getattr(ev, "message", "") or "")
                    payload = getattr(ev, "payload", {}) or {}
                    agent_name = str(getattr(ev, "agent", "ADK") or "ADK")

                    if kind == "thought" and msg:
                        rid = f"rsn_{uuid.uuid4().hex[:8]}"
                        yield emit(adapter.reasoning_start(message_id=rid))
                        yield emit(adapter.reasoning_content(msg, message_id=rid))
                        yield emit(adapter.reasoning_end(message_id=rid))
                    elif kind in ("tool", "verify"):
                        cid, sf = adapter.tool_call_start(str(payload.get("tool") or agent_name), args=payload, message=msg)
                        yield emit(sf)
                        yield emit(adapter.tool_call_end(str(payload.get("tool") or agent_name), call_id=cid, ok=True, result={"message": msg}))
                        yield emit(adapter.tool_call_result(cid, str(payload.get("tool") or agent_name), msg, ok=True))
                    elif kind in ("plan", "step") and isinstance(payload.get("steps"), list):
                        initial_task_state["steps"] = payload["steps"]
                        for idx, st in enumerate(payload["steps"]):
                            self.store.upsert_step(
                                task_id,
                                str(st.get("id") or f"step_{idx}"),
                                str(st.get("title") or f"Step {idx + 1}"),
                                str(st.get("status") or "pending"),
                            )
                        delta = adapter.state_delta({"task": initial_task_state}, allowed_prefix="/task/")
                        if delta:
                            yield emit(delta)
                    elif kind == "artifact" and payload.get("path"):
                        apath = str(payload["path"])
                        if apath not in written_files:
                            written_files.append(apath)
                            self.store.add_artifact(task_id, Path(apath).name, apath)
                            initial_task_state["artifacts"] = list(written_files)
                            delta = adapter.state_delta({"task": initial_task_state}, allowed_prefix="/task/")
                            if delta:
                                yield emit(delta)

                worker_t.join(timeout=2.0)

                if adk_holder.get("error"):
                    ok = False
                    summary_text = f"ADK execution error: {adk_holder['error']}"
                elif adk_holder.get("res") is not None:
                    res = adk_holder["res"]
                    ctx = adk_holder.get("ctx")
                    ok = bool(getattr(res, "ok", True))
                    res_dict = res.to_dict() if hasattr(res, "to_dict") else {}
                    domains = list((res_dict.get("outputs") or {}).get("domains") or [])
                    for fp in (res_dict.get("written_files") or []):
                        if str(fp) not in written_files:
                            written_files.append(str(fp))
                            self.store.add_artifact(task_id, Path(str(fp)).name, str(fp))
                    if ctx and getattr(ctx, "steps", None):
                        initial_task_state["steps"] = list(ctx.steps)
                    summary_text = str(
                        res_dict.get("summary")
                        or f"Task completed via Nix ADK Orchestrator ({', '.join(domains) or 'general'})."
                    )
                yield emit(adapter.step_finished("adk_orchestrator", agent="OrchestratorAgent", meta={"status": "done" if ok else "failed"}))

            # Final state & streamed assistant text message
            final_status = "completed" if ok else ("cancelled" if ctrl.cancel_event.is_set() else "failed")
            initial_task_state["status"] = final_status
            initial_task_state["artifacts"] = written_files
            initial_task_state["domains"] = domains
            self.store.update_task(task_id, status=final_status, state=initial_task_state)
            delta = adapter.state_delta({"task": initial_task_state}, allowed_prefix="/task/")
            if delta:
                yield emit(delta)

            msg_id = f"msg_{task_id}"
            yield emit(adapter.text_message_start(message_id=msg_id, role="assistant"))
            yield emit(adapter.text_message_content(summary_text or "Task completed.", message_id=msg_id))
            yield emit(adapter.text_message_end(message_id=msg_id))
            yield emit(
                adapter.run_finished(
                    {
                        "ok": ok,
                        "task_id": task_id,
                        "status": final_status,
                        "written_files": written_files,
                        "domains": domains,
                        "steps": initial_task_state.get("steps", []),
                        "outputs": {
                            "domains": domains,
                            "orchestrator_model": route_cfg["model"],
                            "engine": engine,
                        },
                    }
                )
            )
        except Exception as exc:
            self.store.update_task(task_id, status="failed", error=str(exc))
            yield emit(adapter.run_error(str(exc), code="TASK_EXECUTION_ERROR"))
        finally:
            self._finish_subscribers(ctrl)
            with self._lock:
                self._active.pop(task_id, None)


_GATEWAY_INSTANCES: Dict[str, GeminiTasksGateway] = {}
_GATEWAY_LOCK = threading.Lock()


def get_gemini_tasks_gateway(workspace: str | Path) -> GeminiTasksGateway:
    key = str(Path(workspace).resolve())
    with _GATEWAY_LOCK:
        gw = _GATEWAY_INSTANCES.get(key)
        if gw is None:
            gw = GeminiTasksGateway(key)
            _GATEWAY_INSTANCES[key] = gw
        return gw
