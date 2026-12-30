"""Hybrid Offline + Model-Powered DAG Planner for Task Agent pro v3.0.

- Always works 100% offline deterministically when no model is wired/reachable.
- When Google Gemini or Nous Portal / Hermes is connected AND `use_llm=True`,
  asks the live model to decompose complex open-ended goals into validated
  tool DAGs or `<orion_file>`/`<orion_edit>`/`<orion_cmd>` blueprints, falling back
  cleanly to the deterministic planner if offline or invalid JSON.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from model_adapter import ModelRegistry

_ALLOWED_PLAN_TOOLS = frozenset({
    "fs_list", "fs_read", "fs_write", "fs_edit", "fs_patch", "fs_search",
    "fs_tree", "git_status_diff", "run_tests",
    "shell_exec", "python_verify", "system_diagnostics", "media_probe",
    "workspace_audit", "memory_save", "memory_search", "blueprint_apply", "noop",
})

_LLM_PLAN_SYSTEM = """You are the Planner inside Task Agent pro.
Decompose the user's goal into a minimal, safe JSON execution DAG using ONLY these tools:
fs_list, fs_read, fs_write, fs_edit, fs_patch, fs_search, fs_tree, git_status_diff, run_tests, shell_exec, python_verify, system_diagnostics, media_probe, workspace_audit, memory_save, memory_search, blueprint_apply.

Return ONLY valid JSON with this exact schema (no markdown prose):
{"steps": [{"step_id": "s1", "name": "short title", "tool": "tool_name", "args": {}, "depends_on": []}]}
"""


class OfflinePlanner:
    """Hybrid deterministic-first + optional live LLM DAG planner."""

    def __init__(self, workspace: str | Path, models: Optional[ModelRegistry] = None) -> None:
        self.workspace = Path(workspace).resolve()
        self.models = models or ModelRegistry()

    def build_plan(
        self,
        goal: str,
        *,
        explicit_steps: Optional[List[Dict[str, Any]]] = None,
        blueprint: Optional[str] = None,
        use_llm: bool = False,
    ) -> Dict[str, Any]:
        if explicit_steps:
            if not isinstance(explicit_steps, list) or not all(isinstance(st, dict) for st in explicit_steps):
                return {
                    "strategy": "invalid_explicit_dag",
                    "model_used": "none (explicit)",
                    "blocked_reason": "explicit_steps must be a list of step dicts",
                    "steps": [],
                }
            norm = self._normalize_steps(explicit_steps)
            if not self._validate_dag(norm):
                return {
                    "strategy": "invalid_explicit_dag",
                    "model_used": "none (explicit)",
                    "blocked_reason": "DAG deadlock/cycle or invalid explicit_steps (duplicate step_ids, cycles, self-dependencies, or dangling depends_on)",
                    "steps": [],
                }
            return {
                "strategy": "explicit_dag",
                "model_used": "none (explicit)",
                "steps": norm,
            }

        goal_str = str(goal or "").strip()
        if blueprint or "<orion_file" in goal_str or "<orion_edit" in goal_str or "<orion_cmd" in goal_str:
            raw_bp = blueprint or goal_str
            bp_steps: List[Dict[str, Any]] = [
                {"step_id": "s1", "name": "Apply offline blueprint", "tool": "blueprint_apply", "args": {"blueprint": raw_bp}, "depends_on": []},
            ]
            if re.search(r"<orion_(?:file|edit)\b", raw_bp, re.I):
                bp_steps.append(
                    {"step_id": "s2", "name": "Verify created/edited files", "tool": "python_verify", "args": {"files": []}, "depends_on": ["s1"]}
                )
            return {
                "strategy": "offline_blueprint_executor",
                "model_used": "none (offline)",
                "steps": bp_steps,
            }

        if not goal_str:
            return {
                "strategy": "empty_goal",
                "model_used": "none (offline)",
                "steps": [
                    {"step_id": "s1", "name": "No-op (empty goal)", "tool": "noop", "args": {"note": "Empty goal provided"}, "depends_on": []},
                ],
            }

        goal = goal_str
        low = goal.lower()
        has_gen_verb = bool(re.search(r"\b(create|build|generate|write|implement|scaffold|develop|code|make)\b", low))
        has_artifact_noun = bool(re.search(r"\b(script|file|code|app|tool|module|program|function|class|service|engine|assistant|bot|api|website|dashboard|cli|pipeline|library|package|test|tests|suite|report)\b", low))
        has_readonly_kw = bool(re.search(r"\b(diagnostic|diagnostics|hardware|audit|search|find|grep|probe)\b", low))
        is_gen_goal = has_gen_verb and (has_artifact_noun or not has_readonly_kw)

        if (use_llm or is_gen_goal) and self.models.is_wired:
            if is_gen_goal:
                llm_bp = self._try_llm_blueprint(goal)
                if llm_bp:
                    return llm_bp
            llm_plan = self._try_llm_plan(goal)
            if llm_plan:
                return llm_plan

        if is_gen_goal:
            return {
                "strategy": "needs_model_or_blueprint",
                "model_used": "none (offline)",
                "blocked_reason": (
                    "Open-ended file/code generation requires either a live connected model "
                    "(Google Gemini CLI/API or Nous Portal :8645) or an explicit <orion_file> blueprint. "
                    "Refusing to run an unrelated audit or write fake stub files."
                ),
                "steps": [],
            }

        steps: List[Dict[str, Any]] = []

        cmd_match = re.search(r"(?:run|exec|execute)\s+(?:command|cmd|powershell)?\s*[:`]\s*([^`\n]+)", goal, re.I)
        if cmd_match:
            cmd_str = cmd_match.group(1).strip()
            steps.append({
                "step_id": "s1",
                "name": f"Execute local command: {cmd_str[:60]}",
                "tool": "shell_exec",
                "args": {"command": cmd_str},
                "depends_on": [],
            })
            return {"strategy": "offline_shell_task", "model_used": "none (offline)", "steps": steps}

        search_match = re.search(r"(?:search|find|grep)\s+(?:for\s+)?[\"']([^\"']+)[\"']", goal, re.I)
        if search_match:
            q = search_match.group(1).strip()
            steps.append({
                "step_id": "s1",
                "name": f"Search workspace for '{q}'",
                "tool": "fs_search",
                "args": {"path": ".", "query": q},
                "depends_on": [],
            })
            return {"strategy": "offline_code_search", "model_used": "none (offline)", "steps": steps}

        media_match = re.search(r"([A-Za-z]:\\[^\s\"']+\.(?:mp4|mov|mkv|webm|wav|mp3)|/[^\s\"']+\.(?:mp4|mov|mkv|webm|wav|mp3))", goal, re.I)
        if media_match:
            mpath = media_match.group(1).strip()
            steps.append({"step_id": "s1", "name": "Probe media streams & metadata", "tool": "media_probe", "args": {"path": mpath}, "depends_on": []})
            steps.append({"step_id": "s2", "name": "Check GPU / FFmpeg hardware", "tool": "system_diagnostics", "args": {}, "depends_on": []})
            return {"strategy": "offline_media_analysis", "model_used": "none (offline)", "steps": steps}

        if re.search(r"\b(?:run\s+(?:unit\s+|all\s+|the\s+)?tests?|unittest|test\s+suite)\b", low):
            steps.append({"step_id": "s1", "name": "Run offline test suite", "tool": "run_tests", "args": {"path": "."}, "depends_on": []})
            return {"strategy": "offline_test_execution", "model_used": "none (offline)", "steps": steps}

        has_git_kw = bool(re.search(r"\b(?:git|diff|changes|status)\b", low))
        has_repo_ctx = bool(re.search(r"\b(?:git|repo|repository|branch|commit|diff|codebase|working\s+tree)\b", low))
        if has_git_kw and has_repo_ctx and "system status" not in low:
            steps.append({"step_id": "s1", "name": "Inspect git status and diff", "tool": "git_status_diff", "args": {"path": "."}, "depends_on": []})
            steps.append({"step_id": "s2", "name": "Inspect workspace file tree", "tool": "fs_tree", "args": {"path": "."}, "depends_on": []})
            return {"strategy": "offline_git_inspection", "model_used": "none (offline)", "steps": steps}

        if any(k in low for k in ("diagnostic", "hardware", "gpu", "cpu", "ram", "disk", "system status", "health")):
            steps.append({"step_id": "s1", "name": "Collect PC hardware & GPU diagnostics", "tool": "system_diagnostics", "args": {}, "depends_on": []})
            steps.append({"step_id": "s2", "name": "Audit workspace structure", "tool": "workspace_audit", "args": {"path": "."}, "depends_on": []})
            steps.append({"step_id": "s3", "name": "Record diagnostics snapshot in offline memory", "tool": "memory_save", "args": {"key": "last_diagnostics", "namespace": "diagnostics", "content": f"Diagnostics completed for goal: {goal}"}, "depends_on": ["s1", "s2"]})
            return {"strategy": "offline_system_diagnostics", "model_used": "none (offline)", "steps": steps}

        if any(k in low for k in ("audit", "inspect", "scan", "verify", "check project", "workspace")):
            steps.append({"step_id": "s1", "name": "Audit workspace layout & files", "tool": "workspace_audit", "args": {"path": "."}, "depends_on": []})
            steps.append({"step_id": "s2", "name": "Collect PC hardware telemetry", "tool": "system_diagnostics", "args": {}, "depends_on": []})
            steps.append({"step_id": "s3", "name": "Save audit summary to offline memory", "tool": "memory_save", "args": {"key": "last_workspace_audit", "namespace": "audits", "content": f"Completed autonomous offline audit for goal: {goal}"}, "depends_on": ["s1", "s2"]})
            return {"strategy": "offline_workspace_audit", "model_used": "none (offline)", "steps": steps}

        steps = [
            {"step_id": "s1", "name": "Recall related offline memory", "tool": "memory_search", "args": {"query": goal[:80]}, "depends_on": []},
            {"step_id": "s2", "name": "Audit target workspace", "tool": "workspace_audit", "args": {"path": "."}, "depends_on": []},
            {"step_id": "s3", "name": "Collect local hardware telemetry", "tool": "system_diagnostics", "args": {}, "depends_on": []},
            {"step_id": "s4", "name": "Record goal checkpoint in offline memory", "tool": "memory_save", "args": {"key": f"goal_{abs(hash(goal)) % 100000}", "namespace": "tasks", "content": goal}, "depends_on": ["s1", "s2", "s3"]},
        ]
        return {"strategy": "offline_autonomous_default", "model_used": "none (offline)", "steps": steps}

    @staticmethod
    def _check_step_policy_block(tool: str, args: Dict[str, Any], policy: Any) -> str:
        if policy is None:
            return ""
        if hasattr(policy, "explain_decision"):
            dec = policy.explain_decision(tool, args)
            return "" if dec.get("allowed", True) else str(dec.get("reason") or "Blocked by policy")
        if tool == "shell_exec" and hasattr(policy, "check_command"):
            ok, msg = policy.check_command(str(args.get("command") or ""))
            return "" if ok else msg
        return ""

    def preview_plan(
        self,
        goal: str,
        policy: Optional[Any] = None,
        blueprint: Optional[str] = None,
        explicit_steps: Optional[List[Dict[str, Any]]] = None,
        use_llm: bool = False,
    ) -> Dict[str, Any]:
        """Dry-run planner returning plan metadata, HITL steps, and policy-blocked steps without side effects."""
        plan = self.build_plan(goal, explicit_steps=explicit_steps, blueprint=blueprint, use_llm=use_llm)
        strategy = str(plan.get("strategy") or "")
        model_used = str(plan.get("model_used") or "none (offline)")
        raw_steps = list(plan.get("steps") or [])
        plan_blocked = strategy in ("needs_model_or_blueprint", "invalid_explicit_dag")

        hitl_steps: List[Dict[str, Any]] = []
        blocked_steps: List[Dict[str, Any]] = []
        preview_steps: List[Dict[str, Any]] = []

        for st in raw_steps:
            sid = str(st.get("step_id") or "")
            name = str(st.get("name") or "")
            tool = str(st.get("tool") or "noop")
            args = dict(st.get("args") or {}) if isinstance(st.get("args"), dict) else {}
            block_reason = self._check_step_policy_block(tool, args, policy)
            needs_hitl = False
            hitl_reason = ""
            if not block_reason and policy is not None and hasattr(policy, "requires_approval"):
                needs_hitl, hitl_reason = policy.requires_approval(tool, args)
            if block_reason:
                blocked_steps.append({"step_id": sid, "name": name, "tool": tool, "reason": block_reason})
            if needs_hitl:
                hitl_steps.append({"step_id": sid, "name": name, "tool": tool, "reason": hitl_reason})
            preview_steps.append({
                **st,
                "requires_approval": bool(needs_hitl),
                "approval_reason": hitl_reason,
                "blocked": bool(block_reason),
                "blocked_reason": block_reason,
            })

        result: Dict[str, Any] = {
            "ok": (not plan_blocked) and (len(blocked_steps) == 0),
            "strategy": strategy,
            "model_used": model_used,
            "step_count": len(preview_steps),
            "hitl_steps": hitl_steps,
            "blocked_steps": blocked_steps,
            "steps": preview_steps,
        }
        if plan.get("blocked_reason"):
            result["blocked_reason"] = plan["blocked_reason"]
        return result

    def _try_llm_blueprint(self, goal: str) -> Optional[Dict[str, Any]]:
        sys_prompt = (
            "You are Task Agent pro's Code Generator. Emit COMPLETE, runnable files wrapped in exact tags:\n"
            "<orion_file path=\"relative/file.py\">\nfull code here\n</orion_file>\n"
            "NEVER emit stubs, placeholders, or dummy functions."
        )
        resp = self.models.generate(f"Workspace: {self.workspace}\nGoal: {goal}", system=sys_prompt, timeout=35.0)
        if not resp.ok or not resp.text or not re.search(
            r'<orion_file\s+[^>]*path\s*=\s*["\']([^"\']+)["\'][^>]*>.*?</orion_file>', resp.text, re.S | re.I
        ):
            return None
        return {
            "strategy": "llm_generated_blueprint",
            "model_used": f"{resp.provider}:{resp.model}",
            "steps": [
                {"step_id": "s1", "name": "Apply LLM-generated blueprint", "tool": "blueprint_apply", "args": {"blueprint": resp.text}, "depends_on": []},
                {"step_id": "s2", "name": "Verify generated files", "tool": "python_verify", "args": {"files": []}, "depends_on": ["s1"]},
            ],
        }

    @staticmethod
    def _extract_json_object(raw: str) -> Optional[Dict[str, Any]]:
        dec = json.JSONDecoder()
        for idx, ch in enumerate(raw):
            if ch != "{":
                continue
            try:
                obj, _ = dec.raw_decode(raw, idx)
                if isinstance(obj, dict) and "steps" in obj:
                    return obj
            except json.JSONDecodeError:
                continue
        return None

    @staticmethod
    def _coerce_deps(raw_deps: Any) -> List[str]:
        if raw_deps is None:
            return []
        if isinstance(raw_deps, str):
            return [raw_deps.strip()] if raw_deps.strip() else []
        if isinstance(raw_deps, list):
            return [str(d).strip() for d in raw_deps if str(d).strip()]
        return []

    @staticmethod
    def _validate_dag(steps: List[Dict[str, Any]]) -> bool:
        ids = [s["step_id"] for s in steps]
        if len(ids) != len(set(ids)):
            return False
        id_set = set(ids)
        adj: Dict[str, List[str]] = {sid: [] for sid in ids}
        indeg: Dict[str, int] = {sid: 0 for sid in ids}
        for s in steps:
            sid = s["step_id"]
            for dep in s["depends_on"]:
                if dep not in id_set or dep == sid:
                    return False
                adj[dep].append(sid)
                indeg[sid] += 1
        queue = [sid for sid, d in indeg.items() if d == 0]
        visited = 0
        while queue:
            cur = queue.pop(0)
            visited += 1
            for nxt in adj[cur]:
                indeg[nxt] -= 1
                if indeg[nxt] == 0:
                    queue.append(nxt)
        return visited == len(ids)

    def _try_llm_plan(self, goal: str) -> Optional[Dict[str, Any]]:
        resp = self.models.generate(f"Workspace: {self.workspace}\nGoal: {goal}", system=_LLM_PLAN_SYSTEM, timeout=25.0)
        if not resp.ok or not resp.text:
            return None
        obj = self._extract_json_object(resp.text.strip())
        if not obj:
            return None
        try:
            steps = obj.get("steps")
            if not isinstance(steps, list) or not steps:
                return None
            clean: List[Dict[str, Any]] = []
            for i, st in enumerate(steps[:8], start=1):
                if not isinstance(st, dict):
                    return None
                tool = str(st.get("tool") or "")
                if tool not in _ALLOWED_PLAN_TOOLS:
                    return None
                raw_args = st.get("args")
                if raw_args is not None and not isinstance(raw_args, dict):
                    return None
                clean.append({
                    "step_id": str(st.get("step_id") or "").strip() or f"s{i}",
                    "name": str(st.get("name") or f"Step {i}"),
                    "tool": tool,
                    "args": dict(raw_args or {}),
                    "depends_on": self._coerce_deps(st.get("depends_on")),
                })
            if not self._validate_dag(clean):
                return None
            return {
                "strategy": "llm_planned_dag",
                "model_used": f"{resp.provider}:{resp.model}",
                "steps": clean,
            }
        except Exception:
            return None

    @classmethod
    def _normalize_steps(cls, raw_steps: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for i, st in enumerate(raw_steps, start=1):
            raw_args = st.get("args")
            entry: Dict[str, Any] = {
                "step_id": str(st.get("step_id") or "").strip() or f"s{i}",
                "name": str(st.get("name") or f"Step {i}"),
                "tool": str(st.get("tool") or "noop"),
                "args": dict(raw_args) if isinstance(raw_args, dict) else {},
                "depends_on": cls._coerce_deps(st.get("depends_on")),
            }
            if st.get("max_retries") is not None:
                try:
                    entry["max_retries"] = max(0, int(st["max_retries"]))
                except (TypeError, ValueError):
                    pass
            out.append(entry)
        return out
