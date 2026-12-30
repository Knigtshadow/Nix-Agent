"""Task Agent pro v2.0 — Gemini-Parity Autonomous Offline Execution Engine (stdlib only).

Executes the exact 6-phase Gemini logical loop 100% locally with NO model wired:
  Phase 1 — Context, Rules, Progressive Skills & Offline Memory Recall
  Phase 2 — Complexity Routing (Fast-Path vs. Live `task.md` Milestone Checklist) & DAG Planning
  Phase 3 — Parallel Tool & Specialist Sub-Agent Execution (with HITL approval pause/resume)
  Phase 4 — Pre-Delivery Verification & Grounding Audit (auto-rollback on critical failure)
  Phase 5 — Reflection & Persistent Offline Memory Synthesis
  Phase 6 — Final Checklist Closure & Structured Execution Trace
"""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional

from checklist import ChecklistManager
from model_adapter import BaseModelAdapter, ModelRegistry
from planner import OfflinePlanner
from policy import PolicyEngine
from skills_engine import SkillsEngine
from store import TaskAgentStore
from subagents import SubagentManager
from tools_runtime import ToolRuntime


def load_config(agent_dir: str | Path) -> Dict[str, Any]:
    cfg_path = Path(agent_dir) / "config.json"
    if cfg_path.is_file():
        return json.loads(cfg_path.read_text(encoding="utf-8"))
    return {
        "agent_name": "Task Agent pro",
        "version": "3.0.0",
        "mode": "hybrid_offline_first",
        "offline_only": True,
        "model_wired": False,
        "max_parallel_workers": 8,
        "command_timeout_sec": 90,
    }


class TaskAgentPro:
    """Standalone autonomous offline Gemini-parity Task Agent."""

    def __init__(
        self,
        *,
        agent_dir: Optional[str | Path] = None,
        workspace: Optional[str | Path] = None,
        db_path: Optional[str | Path] = None,
        model_adapter: Optional[BaseModelAdapter] = None,
    ) -> None:
        self.agent_dir = Path(agent_dir or Path(__file__).resolve().parent).resolve()
        self.config = load_config(self.agent_dir)
        default_ws = self.config.get("workspace_root") or str(self.agent_dir.parent.parent)
        ws_candidate = Path(workspace or default_ws)
        self.workspace = ws_candidate.resolve() if ws_candidate.exists() else self.agent_dir.resolve()

        self.data_dir = self.agent_dir / str(self.config.get("data_dir") or "data")
        self.data_dir.mkdir(parents=True, exist_ok=True)
        resolved_db = Path(db_path) if db_path else (self.data_dir / str(self.config.get("db_filename") or "task_agent_pro.db"))

        self.store = TaskAgentStore(resolved_db)
        self.policy = PolicyEngine(self.config, self.workspace)
        self.models = ModelRegistry(model_adapter, config=self.config)
        self.tools = ToolRuntime(self.workspace, self.policy, self.store, timeout_sec=int(self.config.get("command_timeout_sec") or 90))
        self.planner = OfflinePlanner(self.workspace, self.models)
        self.skills = SkillsEngine(self.workspace)
        self.checklists = ChecklistManager(self.data_dir)
        self.max_workers = max(1, min(16, int(self.config.get("max_parallel_workers") or 8)))
        self.subagents = SubagentManager(self.tools, max_workers=min(4, self.max_workers))

    def status(self) -> Dict[str, Any]:
        tasks = self.store.list_tasks(limit=200)
        counts: Dict[str, int] = {}
        for t in tasks:
            counts[t["status"]] = counts.get(t["status"], 0) + 1
        return {
            "ok": True,
            "agent": self.config.get("agent_name", "Task Agent pro"),
            "version": self.config.get("version", "2.0.0"),
            "mode": self.config.get("mode", "hybrid_offline_first"),
            "offline_only": True,
            "model": self.models.status(),
            "logical_pipeline": self.config.get("logical_pipeline") or [],
            "workspace": str(self.workspace),
            "db_path": str(self.store.db_path),
            "max_parallel_workers": self.max_workers,
            "tools_available": self.tools.list_tools(),
            "subagent_roles": self.subagents.list_roles(),
            "discovered_skills": len(self.skills.discover_skills()),
            "workspace_rules": self.skills.load_rules()["count"],
            "task_counts": counts,
            "pending_approvals": len(self.store.list_approvals("pending")),
            "active_triggers": len(self.store.list_triggers(enabled_only=True)),
        }

    def preview_plan(
        self,
        goal: str,
        *,
        blueprint: Optional[str] = None,
        explicit_steps: Optional[List[Dict[str, Any]]] = None,
        use_llm: bool = False,
    ) -> Dict[str, Any]:
        """Dry-run plan preview using the engine's active PolicyEngine without mutating SQLite."""
        return self.planner.preview_plan(goal, policy=self.policy, blueprint=blueprint, explicit_steps=explicit_steps, use_llm=use_llm)

    def explain_task(self, task_id: str) -> Dict[str, Any]:
        """Return structured task, steps, artifacts, events, and summary counts/phase trace for CLI/API observability."""
        task = self.store.get_task(task_id)
        if not task:
            return {"ok": False, "error": f"Task not found: {task_id}", "task": None, "steps": [], "artifacts": [], "events": [], "summary": {}}
        steps = self.store.get_steps(task_id)
        artifacts = self.store.list_artifacts(task_id)
        events = self.store.get_events(task_id, limit=500)
        result_obj = task.get("result") or {}
        state_obj = task.get("state") or {}
        plan_obj = task.get("plan") or {}
        phase_trace = list(result_obj.get("phase_trace") or state_obj.get("phase_trace") or [])
        step_status_counts: Dict[str, int] = {
            "total": len(steps), "completed": 0, "failed": 0, "pending": 0, "running": 0, "waiting_approval": 0, "rejected": 0,
        }
        for s in steps:
            st = str(s.get("status") or "pending")
            step_status_counts[st] = step_status_counts.get(st, 0) + 1
        event_kind_counts: Dict[str, int] = {}
        for ev in events:
            kind = str(ev.get("kind") or "unknown")
            event_kind_counts[kind] = event_kind_counts.get(kind, 0) + 1
        elapsed_ms = result_obj.get("elapsed_ms")
        if elapsed_ms is None and task.get("completed_at") and task.get("created_at"):
            elapsed_ms = round((float(task["completed_at"]) - float(task["created_at"])) * 1000, 2)
        written_files = list(result_obj.get("written_files") or state_obj.get("written_files") or [])
        summary = {
            "task_id": task_id, "goal": task.get("goal", ""), "status": task.get("status", ""),
            "strategy": plan_obj.get("strategy", ""), "model_used": plan_obj.get("model_used", ""),
            "routing_mode": state_obj.get("routing_mode", ""), "elapsed_ms": elapsed_ms,
            "error": task.get("error", ""), "step_counts": step_status_counts,
            "artifact_count": len(artifacts), "event_count": len(events),
            "retry_count": event_kind_counts.get("step_retry", 0), "event_counts": event_kind_counts,
            "written_files": written_files, "phase_count": len(phase_trace), "phase_trace": phase_trace,
        }
        return {"ok": True, "task": task, "steps": steps, "artifacts": artifacts, "events": events, "summary": summary}

    def run_task(
        self,
        goal: str,
        *,
        explicit_steps: Optional[List[Dict[str, Any]]] = None,
        blueprint: Optional[str] = None,
        subagent_dispatches: Optional[List[Dict[str, Any]]] = None,
        priority: int = 5,
        auto_rollback_on_fail: bool = True,
        use_llm: bool = False,
    ) -> Dict[str, Any]:
        """Execute the full 6-phase Gemini logical loop offline."""
        t0 = time.time()
        goal = str(goal or "").strip()
        phase_trace: List[Dict[str, Any]] = []
        task = self.store.create_task(goal, str(self.workspace), priority=priority)
        task_id = task["task_id"]

        # PHASE 1: Context, Rules, Progressive Skills & Offline Memory Recall
        p1_t0 = time.time()
        rules_info = self.skills.load_rules()
        matched_skills = self.skills.match_skills(goal, top_k=3)
        recalled_memories = self.store.search_memory(goal[:80], limit=5)
        phase_trace.append({
            "phase": "phase_1_context_skills_memory",
            "ok": True,
            "rules_loaded": rules_info["count"],
            "skills_matched": [s["name"] for s in matched_skills],
            "memories_recalled": len(recalled_memories),
            "elapsed_ms": round((time.time() - p1_t0) * 1000, 2),
        })
        self.store.emit_event(task_id, "phase_1", f"Loaded {rules_info['count']} rules, {len(matched_skills)} skills, {len(recalled_memories)} memories")

        # PHASE 2: Complexity Routing & Milestone Decomposition
        p2_t0 = time.time()
        self.store.update_task(task_id, status="planning")
        plan = self.planner.build_plan(goal, explicit_steps=explicit_steps, blueprint=blueprint, use_llm=use_llm)
        if plan.get("strategy") in ("needs_model_or_blueprint", "invalid_explicit_dag"):
            strat = str(plan.get("strategy"))
            status_val = "failed" if strat == "invalid_explicit_dag" else "needs_model_or_blueprint"
            reason = str(plan.get("blocked_reason") or "Model or explicit blueprint required for generation")
            phase_trace.append({"phase": "phase_2_complexity_and_milestone_plan", "ok": False, "strategy": strat, "reason": reason, "elapsed_ms": round((time.time() - p2_t0) * 1000, 2)})
            early_res = {
                "ok": False,
                "task_id": task_id,
                "status": status_val,
                "elapsed_ms": round((time.time() - t0) * 1000, 2),
                "error": reason,
                "errors": [reason],
                "phase_trace": phase_trace,
                "written_files": [],
            }
            self.store.update_task(task_id, status=status_val, plan=plan, result=early_res, error=reason, completed=True)
            self.store.emit_event(task_id, "blocked_honest" if strat == "needs_model_or_blueprint" else "invalid_dag", reason, level="warn" if strat == "needs_model_or_blueprint" else "error")
            return early_res
        steps = self.store.replace_steps(task_id, plan["steps"])
        routing_mode = self.checklists.classify_complexity(goal, steps, has_blueprint=bool(blueprint))

        milestones: List[Dict[str, Any]] = []
        checklist_path: Optional[Path] = None
        if routing_mode == "milestone_checklist":
            milestones = [
                {"title": "Milestone 1: Context, Rules & Skills Discovery", "status": "completed", "notes": f"Rules={rules_info['count']}, Skills={[s['name'] for s in matched_skills]}, Memories={len(recalled_memories)}"},
                {"title": "Milestone 2: Parallel Tool & Sub-Agent Execution", "status": "in_progress", "notes": f"Strategy={plan['strategy']}, Steps={len(steps)}"},
                {"title": "Milestone 3: Pre-Delivery Grounding Audit & Memory Synthesis", "status": "pending", "notes": ""},
            ]
            checklist_path = self.checklists.init_checklist(task_id, goal, milestones)
            self.store.add_artifact(task_id, "checklist", checklist_path.name, str(checklist_path))

        phase_trace.append({
            "phase": "phase_2_complexity_and_milestone_plan",
            "ok": True,
            "routing_mode": routing_mode,
            "strategy": plan["strategy"],
            "steps_planned": len(steps),
            "checklist_path": str(checklist_path) if checklist_path else None,
            "elapsed_ms": round((time.time() - p2_t0) * 1000, 2),
        })
        self.store.update_task(
            task_id,
            status="running",
            plan=plan,
            state={
                "routing_mode": routing_mode,
                "checklist_path": str(checklist_path) if checklist_path else None,
                "milestones": milestones,
                "phase_trace": phase_trace,
                "auto_rollback_on_fail": auto_rollback_on_fail,
            },
        )

        # PHASE 3: Parallel Tool DAG & Specialist Sub-Agent Execution
        return self._execute_phases_3_to_6(
            task_id=task_id,
            goal=goal,
            steps=steps,
            milestones=milestones,
            checklist_path=checklist_path,
            phase_trace=phase_trace,
            subagent_dispatches=subagent_dispatches,
            t0=t0,
            auto_rollback_on_fail=auto_rollback_on_fail,
        )

    @staticmethod
    def _compact_str(text: str, max_chars: int, *, tail_heavy: bool = False) -> tuple[str, bool]:
        if len(text) <= max_chars:
            return text, False
        if max_chars < 60:
            return text[-max_chars:] if tail_heavy else text[:max_chars], True
        marker_budget = 40
        keep = max(20, max_chars - marker_budget)
        if tail_heavy:
            head_len = max(10, keep // 4)
            tail_len = keep - head_len
        else:
            head_len = (keep * 3) // 5
            tail_len = keep - head_len
        omitted = len(text) - head_len - tail_len
        return f"{text[:head_len]}\n...[compacted {omitted} chars]...\n{text[-tail_len:]}", True

    @classmethod
    def _compact_step_output(
        cls,
        output: Any,
        *,
        max_str_chars: int = 2000,
        max_list_items: int = 50,
        max_total_bytes: int = 12000,
    ) -> Dict[str, Any]:
        """Compact oversized step outputs for SQLite and LLM prompts while preserving error tails & metadata."""
        if not isinstance(output, dict):
            return {"raw": str(output)[:max_str_chars]}
        preserve_keys = frozenset({
            "ok", "returncode", "timed_out", "elapsed_ms", "path", "written_files",
            "passed", "checked", "hunks_applied", "bytes", "bytes_written", "count",
            "shell", "cwd", "tool", "memory_id", "key", "is_binary", "ipi_flags",
        })
        tail_heavy_keys = frozenset({"stderr", "stdout", "error", "traceback"})

        def _compact_value(k: str, v: Any, str_limit: int) -> tuple[Any, bool]:
            if k in preserve_keys:
                return v, False
            if isinstance(v, str):
                return cls._compact_str(v, str_limit, tail_heavy=(k in tail_heavy_keys))
            if isinstance(v, list):
                changed = False
                items = v
                if len(v) > max_list_items:
                    items = v[:max_list_items]
                    changed = True
                new_items = []
                item_str_limit = max(200, str_limit // 2)
                for item in items:
                    if isinstance(item, str):
                        s, c = cls._compact_str(item, item_str_limit, tail_heavy=(k in ("issues", "errors")))
                        new_items.append(s)
                        changed = changed or c
                    elif isinstance(item, dict):
                        sub = {}
                        for sk, sv in item.items():
                            cv, c = _compact_value(sk, sv, item_str_limit)
                            sub[sk] = cv
                            changed = changed or c
                        new_items.append(sub)
                    else:
                        new_items.append(item)
                return new_items, changed
            if isinstance(v, dict):
                sub = {}
                changed = False
                for sk, sv in v.items():
                    cv, c = _compact_value(sk, sv, str_limit)
                    sub[sk] = cv
                    changed = changed or c
                return sub, changed
            return v, False

        compacted: Dict[str, Any] = {}
        was_compacted = False
        for k, v in output.items():
            cv, changed = _compact_value(k, v, max_str_chars)
            compacted[k] = cv
            if changed:
                was_compacted = True
                if isinstance(v, list) and len(v) > max_list_items:
                    compacted[f"{k}_truncated_from"] = len(v)
                elif isinstance(v, str) and len(v) > max_str_chars:
                    compacted[f"{k}_orig_chars"] = len(v)

        try:
            encoded_len = len(json.dumps(compacted, ensure_ascii=False, default=str).encode("utf-8"))
        except Exception:
            encoded_len = 0
        if encoded_len > max_total_bytes:
            was_compacted = True
            for shrink, list_cap in ((max_str_chars // 2, max(10, max_list_items // 2)), (max_str_chars // 4, 15), (256, 8), (120, 4)):
                for tk in list(compacted.keys()):
                    if tk in preserve_keys or tk.endswith("_truncated_from") or tk.endswith("_orig_chars"):
                        continue
                    val = compacted.get(tk)
                    if isinstance(val, str) and len(val) > shrink:
                        compacted[tk], _ = cls._compact_str(val, shrink, tail_heavy=(tk in tail_heavy_keys))
                    elif isinstance(val, list) and len(val) > list_cap:
                        compacted.setdefault(f"{tk}_truncated_from", len(output.get(tk) or val))
                        compacted[tk] = val[:list_cap]
                encoded_len = len(json.dumps(compacted, ensure_ascii=False, default=str).encode("utf-8"))
                if encoded_len <= max_total_bytes:
                    break
        if was_compacted:
            compacted["_compacted"] = True
        return compacted

    def resume_interrupted_tasks(
        self,
        *,
        resume: bool = True,
        task_id: Optional[str] = None,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """Detect tasks stuck in 'running' state after a crash, reset interrupted steps to 'pending', and resume or report."""
        if task_id:
            t = self.store.get_task(task_id)
            interrupted = [t] if (t and t.get("status") == "running") else []
        else:
            interrupted = list(reversed(self.store.list_tasks(status="running", limit=limit)))

        recovered: List[Dict[str, Any]] = []
        for task in interrupted:
            tid = task["task_id"]
            goal = task.get("goal", "")
            steps = self.store.get_steps(tid)
            reset_step_ids: List[str] = []
            for s in steps:
                if s.get("status") == "running":
                    s["status"] = "pending"
                    self.store.update_step(
                        s["step_id"],
                        status="pending",
                        error="Reset from interrupted running state on crash recovery",
                    )
                    reset_step_ids.append(s["step_id"])

            self.store.emit_event(
                tid,
                "crash_recovery_detected",
                f"Detected interrupted running task ({len(reset_step_ids)} running step(s) reset to pending)",
                payload={"reset_step_ids": reset_step_ids, "resume": resume},
                level="warn",
            )

            if not resume:
                recovered.append({
                    "task_id": tid,
                    "goal": goal,
                    "reset_steps": reset_step_ids,
                    "pending_steps": len([s for s in steps if s.get("status") == "pending"]),
                    "completed_steps": len([s for s in steps if s.get("status") == "completed"]),
                    "resumed": False,
                    "status": "pending_recovery",
                })
                continue

            if not steps:
                err = "Interrupted task has no persisted steps to resume"
                self.store.update_task(tid, status="failed", error=err, completed=True)
                self.store.emit_event(tid, "crash_recovery_failed", err, level="error")
                recovered.append({
                    "task_id": tid,
                    "goal": goal,
                    "reset_steps": reset_step_ids,
                    "resumed": False,
                    "ok": False,
                    "status": "failed",
                    "error": err,
                })
                continue

            state = task.get("state") or {}
            milestones = list(state.get("milestones") or [])
            checklist_path = Path(state["checklist_path"]) if state.get("checklist_path") else None
            prior_trace = list(state.get("phase_trace") or [])
            prior_trace.append({
                "phase": "crash_recovery_resumed",
                "ok": True,
                "reset_steps": reset_step_ids,
                "elapsed_ms": 0.0,
            })
            prior_written: List[str] = list(state.get("written_files") or [])
            for s in steps:
                if s.get("status") == "completed":
                    out = s.get("output") or {}
                    for wf in out.get("written_files") or []:
                        prior_written.append(wf)
            prior_written = list(dict.fromkeys(prior_written))
            auto_rollback = bool(state.get("auto_rollback_on_fail", True))
            prior_preapproved = set(state.get("preapproved_step_ids") or [])

            res = self._execute_phases_3_to_6(
                task_id=tid,
                goal=goal,
                steps=steps,
                milestones=milestones,
                checklist_path=checklist_path,
                phase_trace=prior_trace,
                subagent_dispatches=None,
                t0=time.time(),
                auto_rollback_on_fail=auto_rollback,
                preapproved_step_ids=prior_preapproved,
                initial_written_files=prior_written,
            )
            recovered.append({
                "task_id": tid,
                "goal": goal,
                "reset_steps": reset_step_ids,
                "resumed": True,
                "ok": bool(res.get("ok")),
                "status": res.get("status"),
                "result": res,
            })

        return {
            "ok": True,
            "interrupted_found": len(interrupted),
            "recovered_count": len(recovered),
            "resumed_count": sum(1 for r in recovered if r.get("resumed")),
            "tasks": recovered,
        }

    def resume_after_approval(self, approval_id: str, approved: bool, approver: str = "local_user", note: str = "") -> Dict[str, Any]:
        """Approve or reject a waiting HITL step and resume the remaining phases autonomously."""
        pending = [a for a in self.store.list_approvals("pending") if a["approval_id"] == approval_id]
        if not pending:
            return {"ok": False, "error": f"Approval not found or already decided: {approval_id}"}
        rec = self.store.decide_approval(approval_id, approved=approved, approver=approver, note=note)
        if not rec:
            return {"ok": False, "error": f"Approval not found: {approval_id}"}
        task_id = rec["task_id"]
        step_id = rec["step_id"]
        task = self.store.get_task(task_id) or {}
        state = task.get("state") or {}
        milestones = list(state.get("milestones") or [])
        checklist_path = Path(state["checklist_path"]) if state.get("checklist_path") else None
        prior_trace = list(state.get("phase_trace") or [])
        prior_written = list(state.get("written_files") or [])
        prior_preapproved = set(state.get("preapproved_step_ids") or [])
        auto_rollback = bool(state.get("auto_rollback_on_fail", True))
        if not approved:
            self.store.update_step(step_id, status="rejected", error=f"Rejected by {approver}: {note}", completed=True)
            rollback_info = self.tools.rollback_task(task_id) if (auto_rollback and (prior_written or task_id in self.tools._rollback_snapshots)) else None
            final_status = "rolled_back" if rollback_info else "failed"
            if milestones and checklist_path:
                milestones[1]["status"] = "failed"
                milestones[2]["status"] = "failed"
                milestones[2]["notes"] = f"Status={final_status}; Step {step_id} rejected by {approver}"
                self.checklists.update_checklist(task_id, task.get("goal", ""), milestones)
            self.store.update_task(task_id, status=final_status, error=f"Step {step_id} rejected by {approver}", completed=True)
            self.store.emit_event(task_id, "approval_rejected", f"Step {step_id} rejected by {approver}")
            return {"ok": False, "task_id": task_id, "status": final_status, "reason": "rejected", "rollback": rollback_info}

        self.store.emit_event(task_id, "approval_granted", f"Step {step_id} approved by {approver}")
        self.store.update_task(task_id, status="running")
        steps = self.store.get_steps(task_id)
        for s in steps:
            if s["step_id"] == step_id and s["status"] == "waiting_approval":
                s["status"] = "pending"
                self.store.update_step(step_id, status="pending")
        prior_trace.append({"phase": "hitl_resumed", "ok": True, "approval_id": approval_id, "elapsed_ms": 0.0})
        return self._execute_phases_3_to_6(
            task_id=task_id,
            goal=task.get("goal", ""),
            steps=steps,
            milestones=milestones,
            checklist_path=checklist_path,
            phase_trace=prior_trace,
            subagent_dispatches=None,
            t0=time.time(),
            auto_rollback_on_fail=auto_rollback,
            preapproved_step_ids=prior_preapproved | {step_id},
            initial_written_files=prior_written,
        )

    @staticmethod
    def _is_transient_step_error(res: Dict[str, Any], err: str) -> bool:
        """Return True only for transient runtime failures (never policy blocks, HITL, or syntax errors)."""
        combined = " ".join(str(x or "") for x in (err, res.get("error"), res.get("stderr"))).lower()
        non_transient_markers = (
            "policy", "blocked", "escapes allowed", "null byte", "exceeds max length",
            "not permitted", "hitl", "approval", "syntaxerror", "syntax error",
            "indentationerror", "invalid syntax", "unknown offline tool", "is required", "binary file",
        )
        if any(m in combined for m in non_transient_markers):
            return False
        if res.get("timed_out") is True:
            return True
        transient_markers = (
            "temporarily unavailable", "connection", "timed out", "timeout",
            "try again", "eagain", "econnreset", "econnrefused", "etimedout", "rate limit", "service unavailable",
        )
        return any(m in combined for m in transient_markers)

    def _execute_phases_3_to_6(
        self,
        *,
        task_id: str,
        goal: str,
        steps: List[Dict[str, Any]],
        milestones: List[Dict[str, Any]],
        checklist_path: Optional[Path],
        phase_trace: List[Dict[str, Any]],
        subagent_dispatches: Optional[List[Dict[str, Any]]],
        t0: float,
        auto_rollback_on_fail: bool = True,
        preapproved_step_ids: Optional[set] = None,
        initial_written_files: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        p3_t0 = time.time()
        preapproved = preapproved_step_ids or set()
        step_map = {s["step_id"]: dict(s) for s in steps}
        written_files: List[str] = list(initial_written_files or [])
        failed_steps: List[str] = []
        subagent_results: List[Dict[str, Any]] = []

        # Run optional parallel specialist sub-agents concurrently first
        if subagent_dispatches:
            subagent_results = self.subagents.run_parallel(task_id, subagent_dispatches)
            for sr in subagent_results:
                written_files.extend(sr.get("written_files") or [])
                if not sr.get("ok"):
                    failed_steps.append(f"subagent:{sr.get('role')}: failed")

        # Execute DAG steps in parallel waves
        while not failed_steps:
            ready = [
                s for s in step_map.values()
                if s["status"] == "pending"
                and all(step_map.get(dep, {}).get("status") == "completed" for dep in (s.get("depends_on") or []))
            ]
            if not ready:
                break

            for s in ready:
                if s["step_id"] in preapproved:
                    continue
                if hasattr(self.policy, "explain_decision") and not self.policy.explain_decision(s["tool"], s["args"]).get("allowed", True):
                    continue
                needs_hitl, reason = self.policy.requires_approval(s["tool"], s["args"])
                if needs_hitl:
                    aid = self.store.create_approval(
                        task_id, s["step_id"], s["tool"], reason,
                        {"tool": s["tool"], "args": s["args"], "name": s["name"]},
                    )
                    self.store.update_step(s["step_id"], status="waiting_approval")
                    phase_trace.append({
                        "phase": "phase_3_parallel_dag_and_subagents",
                        "ok": False,
                        "paused_for_approval": True,
                        "approval_id": aid,
                        "step_id": s["step_id"],
                        "elapsed_ms": round((time.time() - p3_t0) * 1000, 2),
                    })
                    existing_routing_mode = ((self.store.get_task(task_id) or {}).get("state") or {}).get("routing_mode", "")
                    self.store.update_task(
                        task_id,
                        status="waiting_approval",
                        state={
                            "routing_mode": existing_routing_mode,
                            "checklist_path": str(checklist_path) if checklist_path else None,
                            "milestones": milestones,
                            "phase_trace": phase_trace,
                            "written_files": list(dict.fromkeys(written_files)),
                            "preapproved_step_ids": sorted(preapproved),
                            "auto_rollback_on_fail": auto_rollback_on_fail,
                        },
                    )
                    return {
                        "ok": False,
                        "task_id": task_id,
                        "status": "waiting_approval",
                        "approval_id": aid,
                        "step_id": s["step_id"],
                        "reason": reason,
                        "phase_trace": phase_trace,
                    }

            default_max_retries = max(0, int(self.config.get("max_step_retries") or 0))

            def _run_step_with_retries(step_rec: Dict[str, Any], exec_args: Dict[str, Any], max_retries: int) -> Dict[str, Any]:
                sid_local = step_rec["step_id"]
                attempt_num = 0
                while True:
                    res_local = self.tools.execute(task_id, step_rec["tool"], exec_args)
                    if res_local.get("ok"):
                        return res_local
                    err_local = str(
                        res_local.get("error")
                        or "; ".join(str(x) for x in (res_local.get("errors") or res_local.get("issues") or []))
                        or "step failed"
                    )
                    if attempt_num >= max_retries or not self._is_transient_step_error(res_local, err_local):
                        return res_local
                    attempt_num += 1
                    backoff_sec = min(1.0, 0.15 * attempt_num)
                    self.store.emit_event(
                        task_id,
                        "step_retry",
                        f"[{sid_local}] {step_rec['name']} transient failure (retry {attempt_num}/{max_retries} in {backoff_sec:.2f}s): {err_local}",
                        payload={"step_id": sid_local, "tool": step_rec["tool"], "attempt": attempt_num, "max_retries": max_retries, "backoff_sec": backoff_sec, "error": err_local},
                        level="warn",
                    )
                    time.sleep(backoff_sec)
                    step_rec["attempts"] = step_rec.get("attempts", 0) + 1
                    self.store.update_step(sid_local, status="running", attempts=step_rec["attempts"])

            with ThreadPoolExecutor(max_workers=min(self.max_workers, len(ready))) as pool:
                fut_map = {}
                for s in ready:
                    sid = s["step_id"]
                    s_args = dict(s["args"])
                    if s["tool"] == "python_verify" and not s_args.get("files") and written_files:
                        s_args["files"] = list(dict.fromkeys(written_files))
                    raw_mr = s.get("max_retries")
                    try:
                        step_max_retries = max(0, int(raw_mr)) if raw_mr is not None else default_max_retries
                    except (TypeError, ValueError):
                        step_max_retries = default_max_retries
                    s["attempts"] = s.get("attempts", 0) + 1
                    self.store.update_step(sid, status="running", attempts=s["attempts"], started=True)
                    self.store.emit_event(task_id, "step_started", f"[{sid}] {s['name']} ({s['tool']})")
                    fut_map[pool.submit(_run_step_with_retries, s, s_args, step_max_retries)] = s

                for fut in as_completed(fut_map):
                    s = fut_map[fut]
                    sid = s["step_id"]
                    res = fut.result()
                    compacted = self._compact_step_output(res)
                    if res.get("ok"):
                        s["status"] = "completed"
                        s["output"] = compacted
                        for wf in res.get("written_files") or []:
                            written_files.append(wf)
                        self.store.update_step(sid, status="completed", output=compacted, completed=True)
                        self.store.emit_event(task_id, "step_completed", f"[{sid}] {s['name']} OK ({res.get('elapsed_ms', 0)}ms)")
                    else:
                        s["status"] = "failed"
                        s["output"] = compacted
                        for wf in res.get("written_files") or []:
                            written_files.append(wf)
                        err = str(res.get("error") or "; ".join(str(x) for x in (res.get("errors") or res.get("issues") or [])) or "step failed")
                        failed_steps.append(f"{sid}: {err}")
                        self.store.update_step(sid, status="failed", output=compacted, error=err, completed=True)
                        self.store.emit_event(task_id, "step_failed", f"[{sid}] {s['name']} FAILED: {err}", level="error")

        # Detect DAG deadlock (circular or missing dependencies)
        if not failed_steps:
            unexecuted = [s["step_id"] for s in step_map.values() if s["status"] == "pending"]
            if unexecuted:
                msg = f"DAG deadlock or unresolvable dependencies for step(s): {', '.join(unexecuted)}"
                for usid in unexecuted:
                    step_map[usid]["status"] = "failed"
                    self.store.update_step(usid, status="failed", error=msg, completed=True)
                failed_steps.append(msg)
                self.store.emit_event(task_id, "dag_deadlock", msg, level="error")

        # Self-healing LLM repair loop if python_verify failed on written files and a model is wired
        if failed_steps and written_files and self.models.is_wired:
            failed_verify_steps = [s for s in step_map.values() if s.get("tool") == "python_verify" and s.get("status") == "failed"]
            if failed_verify_steps:
                max_repairs = max(1, int(self.config.get("max_verify_iterations") or 2))
                healed = False
                for attempt in range(1, max_repairs + 1):
                    v_issues = []
                    for s in failed_verify_steps:
                        v_issues.extend((s.get("output") or {}).get("issues") or [s.get("error") or "verification failed"])
                    issues_str, _ = self._compact_str(json.dumps(v_issues, ensure_ascii=False), 3000, tail_heavy=True)
                    repair_prompt = (
                        f"Goal: {goal}\n"
                        f"Verification failed on generated file(s) with issues: {issues_str}\n"
                        f"Files: {list(dict.fromkeys(written_files))}\n"
                        'Emit the COMPLETE fixed file(s) using <orion_file path="...">...</orion_file>.'
                    )
                    resp = self.models.generate(repair_prompt, system="You are Task Agent pro Healer. Fix the exact syntax/verification error and return complete <orion_file> blocks.", timeout=30.0)
                    if not resp.ok or "<orion_file" not in (resp.text or ""):
                        break
                    ap_res = self.tools.execute(task_id, "blueprint_apply", {"blueprint": resp.text})
                    for wf in ap_res.get("written_files") or []:
                        written_files.append(wf)
                    if ap_res.get("ok"):
                        re_ver = self.tools.execute(task_id, "python_verify", {"files": list(dict.fromkeys(written_files))})
                        compacted_ver = self._compact_step_output(re_ver)
                        if re_ver.get("ok"):
                            healed_ids = {s["step_id"] for s in failed_verify_steps}
                            failed_steps = [f for f in failed_steps if not any(f.startswith(f"{hid}:") for hid in healed_ids)]
                            for s in failed_verify_steps:
                                s["status"] = "completed"
                                s["output"] = compacted_ver
                                self.store.update_step(s["step_id"], status="completed", output=compacted_ver, error="", completed=True)
                            self.store.emit_event(task_id, "self_healed", f"LLM self-healed verification errors on attempt {attempt}")
                            healed = True
                            break
                        else:
                            for s in failed_verify_steps:
                                s["output"] = compacted_ver
                                self.store.update_step(s["step_id"], status="failed", output=compacted_ver, error="; ".join(re_ver.get("issues") or ["verification failed"]))
                if not healed:
                    self.store.emit_event(task_id, "self_heal_failed", f"LLM failed to heal verification errors after {max_repairs} attempt(s)", level="error")

        phase_trace.append({
            "phase": "phase_3_parallel_dag_and_subagents",
            "ok": not failed_steps,
            "steps_completed": len([s for s in step_map.values() if s["status"] == "completed"]),
            "subagents_run": len(subagent_results),
            "written_files": len(set(written_files)),
            "elapsed_ms": round((time.time() - p3_t0) * 1000, 2),
        })

        # PHASE 4: Pre-Delivery Grounding & Verification Audit
        p4_t0 = time.time()
        unique_written = list(dict.fromkeys(written_files))
        audit_res = {"ok": True, "passed": True, "checked": [], "issues": []}
        audit_ran = False
        if unique_written and not failed_steps:
            audit_ran = True
            audit_res = self.tools.execute(task_id, "python_verify", {"files": unique_written})
            if not audit_res.get("ok"):
                for iss in audit_res.get("issues") or ["Verification audit failed"]:
                    failed_steps.append(f"grounding_audit: {iss}")
        phase_trace.append({
            "phase": "phase_4_grounding_and_verification_audit",
            "ok": not failed_steps,
            "skipped": not audit_ran and bool(failed_steps),
            "files_audited": len(unique_written) if audit_ran else 0,
            "issues": audit_res.get("issues") or [],
            "elapsed_ms": round((time.time() - p4_t0) * 1000, 2),
        })

        # PHASE 5: Reflection & Persistent Memory Update
        p5_t0 = time.time()
        if failed_steps:
            self.store.save_memory(
                key=f"reflection_fail_{task_id}",
                namespace="reflections",
                content=f"Goal failed: {goal[:120]} | Issues: {'; '.join(failed_steps)[:300]}",
                tags=["failure", "reflection"],
            )
        else:
            self.store.save_memory(
                key=f"completed_{task_id}",
                namespace="run_history",
                content=f"Completed offline goal: {goal[:160]} | Steps={len(step_map)} | Subagents={len(subagent_results)}",
                tags=["completed", "offline"],
            )
        phase_trace.append({
            "phase": "phase_5_reflection_and_memory_update",
            "ok": True,
            "saved_kind": "failure_reflection" if failed_steps else "run_history",
            "elapsed_ms": round((time.time() - p5_t0) * 1000, 2),
        })

        # PHASE 6: Final Checklist Closure & Synthesis
        p6_t0 = time.time()
        elapsed_ms = round((time.time() - t0) * 1000, 2)
        if failed_steps:
            rollback_info = self.tools.rollback_task(task_id) if (auto_rollback_on_fail and (unique_written or task_id in self.tools._rollback_snapshots)) else None
            final_status = "rolled_back" if rollback_info else "failed"
            if milestones and checklist_path:
                milestones[1]["status"] = "failed"
                milestones[2]["status"] = "failed"
                milestones[2]["notes"] = f"Status={final_status}; Errors={'; '.join(failed_steps)[:160]}"
                self.checklists.update_checklist(task_id, goal, milestones)
            phase_trace.append({"phase": "phase_6_synthesis_and_checklist_close", "ok": False, "final_status": final_status, "elapsed_ms": round((time.time() - p6_t0) * 1000, 2)})
            summary = {
                "ok": False,
                "task_id": task_id,
                "status": final_status,
                "elapsed_ms": elapsed_ms,
                "errors": failed_steps,
                "rollback": rollback_info,
                "phase_trace": phase_trace,
                "steps": self.store.get_steps(task_id),
            }
            self.store.update_task(task_id, status=final_status, result=summary, error="; ".join(failed_steps), completed=True)
            return summary

        if milestones and checklist_path:
            milestones[1]["status"] = "completed"
            milestones[1]["notes"] = f"Completed {len(step_map)} step(s), {len(subagent_results)} subagent(s)"
            milestones[2]["status"] = "completed"
            milestones[2]["notes"] = f"Grounding audit passed ({len(unique_written)} files audited); memory updated"
            self.checklists.update_checklist(task_id, goal, milestones)

        self.tools._rollback_snapshots.pop(task_id, None)
        phase_trace.append({"phase": "phase_6_synthesis_and_checklist_close", "ok": True, "final_status": "completed", "elapsed_ms": round((time.time() - p6_t0) * 1000, 2)})
        summary = {
            "ok": True,
            "task_id": task_id,
            "status": "completed",
            "version": self.config.get("version", "2.0.0"),
            "mode": self.config.get("mode", "hybrid_offline_first"),
            "model_wired": self.models.is_wired,
            "elapsed_ms": elapsed_ms,
            "steps_completed": len([s for s in step_map.values() if s["status"] == "completed"]),
            "subagents_completed": len(subagent_results),
            "written_files": unique_written,
            "checklist_path": str(checklist_path) if checklist_path else None,
            "phase_trace": phase_trace,
            "artifacts": self.store.list_artifacts(task_id),
            "subagents": subagent_results,
            "steps": self.store.get_steps(task_id),
        }
        self.store.update_task(task_id, status="completed", result=summary, completed=True)
        self.store.emit_event(task_id, "task_completed", f"Task completed offline in {elapsed_ms}ms across 6 logical phases")
        return summary
