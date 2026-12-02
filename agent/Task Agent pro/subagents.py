"""Parallel Specialist Sub-Agent Runtime for Task Agent pro (100% offline).

Replicates Gemini's `invoke_subagent` delegation pattern locally:
- Built-in specialist roles:
  - `research`: workspace layout audit, symbol/text search, memory recall
  - `coder`: blueprint/file creation, surgical edits, syntax validation
  - `verifier`: deterministic verification of files, Python/JSON syntax, media streams
  - `auditor`: policy, IPI, secret-leak, and hardware/environment inspection
  - `media`: ffprobe stream analysis & NVENC GPU readiness check
- Executes multiple sub-agents concurrently via ThreadPoolExecutor and returns
  structured, isolated reports to the parent coordinator.
"""

from __future__ import annotations

import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List

from tools_runtime import ToolRuntime


SUBAGENT_ROLES: Dict[str, Dict[str, Any]] = {
    "research": {
        "title": "Workspace & Memory Researcher",
        "read_only": True,
        "allowed_tools": {"fs_list", "fs_read", "fs_search", "fs_tree", "git_status_diff", "workspace_audit", "memory_search"},
    },
    "coder": {
        "title": "Offline Implementation Coder",
        "read_only": False,
        "allowed_tools": {"fs_read", "fs_write", "fs_edit", "fs_patch", "blueprint_apply", "python_verify", "run_tests", "shell_exec"},
    },
    "verifier": {
        "title": "Ground-Truth Verifier",
        "read_only": True,
        "allowed_tools": {"python_verify", "run_tests", "fs_read", "media_probe"},
    },
    "auditor": {
        "title": "System & Security Auditor",
        "read_only": True,
        "allowed_tools": {"system_diagnostics", "workspace_audit", "fs_search", "fs_tree", "git_status_diff", "memory_search"},
    },
    "media": {
        "title": "Local Media & GPU Specialist",
        "read_only": True,
        "allowed_tools": {"media_probe", "system_diagnostics", "fs_list"},
    },
}


class SubagentManager:
    """Dispatches and synthesizes parallel offline specialist sub-agents."""

    def __init__(self, tools: ToolRuntime, max_workers: int = 4) -> None:
        self.tools = tools
        self.max_workers = max(1, min(8, int(max_workers)))

    def list_roles(self) -> List[str]:
        return sorted(SUBAGENT_ROLES.keys())

    def run_subagent(self, parent_task_id: str, role: str, objective: str, actions: List[Dict[str, Any]]) -> Dict[str, Any]:
        spec = SUBAGENT_ROLES.get(role)
        if not spec:
            return {"ok": False, "role": role, "error": f"Unknown subagent role: {role}"}
        sub_id = f"sub_{role}_{uuid.uuid4().hex[:8]}"
        t0 = time.time()
        outputs: List[Dict[str, Any]] = []
        written_files: List[str] = []
        all_ok = True

        if not isinstance(actions, (list, tuple)):
            return {"ok": False, "subagent_id": sub_id, "role": role, "title": spec["title"], "objective": objective, "error": "Subagent actions must be a list", "written_files": [], "actions_run": 0, "outputs": []}

        for act in actions:
            if not isinstance(act, dict):
                outputs.append({"tool": "invalid", "ok": False, "error": "Subagent action must be a dict"})
                all_ok = False
                continue
            tool = str(act.get("tool") or "noop")
            raw_args = act.get("args")
            args = dict(raw_args) if isinstance(raw_args, dict) else {}
            if tool not in spec["allowed_tools"] and tool != "noop":
                outputs.append({"tool": tool, "ok": False, "error": f"Tool '{tool}' not permitted for role '{role}'"})
                all_ok = False
                continue
            if spec.get("read_only") and tool == "workspace_audit" and args.get("save_report"):
                outputs.append({"tool": tool, "ok": False, "error": f"Read-only role '{role}' cannot write save_report"})
                all_ok = False
                continue
            needs_hitl, hitl_reason = self.tools.policy.requires_approval(tool, args)
            if needs_hitl:
                outputs.append({"tool": tool, "ok": False, "error": f"Blocked in subagent (HITL required): {hitl_reason}"})
                all_ok = False
                continue
            res = self.tools.execute(parent_task_id, tool, args)
            outputs.append({"tool": tool, "result": res})
            written_files.extend(res.get("written_files") or [])
            if not res.get("ok"):
                all_ok = False

        return {
            "ok": all_ok,
            "subagent_id": sub_id,
            "role": role,
            "title": spec["title"],
            "objective": objective,
            "elapsed_ms": round((time.time() - t0) * 1000, 2),
            "written_files": list(dict.fromkeys(written_files)),
            "actions_run": len(outputs),
            "outputs": outputs,
        }

    def run_parallel(self, parent_task_id: str, dispatches: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Run multiple independent specialist sub-agents concurrently."""
        if not dispatches:
            return []
        results: List[Dict[str, Any]] = []
        valid_dispatches = []
        for d in dispatches:
            if not isinstance(d, dict):
                results.append({"ok": False, "role": "invalid", "error": "Subagent dispatch entry must be a dict", "written_files": [], "outputs": []})
                continue
            raw_actions = d.get("actions")
            if raw_actions is None:
                actions_list: List[Dict[str, Any]] = []
            elif isinstance(raw_actions, (list, tuple)):
                actions_list = list(raw_actions)
            else:
                results.append({"ok": False, "role": str(d.get("role") or "research"), "error": "Subagent dispatch 'actions' must be a list", "written_files": [], "outputs": []})
                continue
            valid_dispatches.append((str(d.get("role") or "research"), str(d.get("objective") or ""), actions_list))
        if not valid_dispatches:
            return results
        with ThreadPoolExecutor(max_workers=min(self.max_workers, len(valid_dispatches))) as pool:
            futs = [pool.submit(self.run_subagent, parent_task_id, r, o, a) for r, o, a in valid_dispatches]
            for fut in as_completed(futs):
                results.append(fut.result())
        return results
