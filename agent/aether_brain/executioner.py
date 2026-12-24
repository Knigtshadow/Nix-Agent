"""Executioner Organ: SDK Hook-Guarded, Self-Healing, Multi-Cursor Swarm Executor."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

import bpy

from ..core.dispatcher import DISPATCHER, get_object_world_center, save_checkpoint
from ..core.state import STATE, TaskStep
from ..sdk_core import (
    ClaudeAgentOptions,
    HookContext,
    HookDecision,
    HookMatcher,
    InProcessMCPBridge,
)
from ..sdk_core.protocol import DEFAULT_AGENT_ROSTER
from ..tools import TOOL_REGISTRY
from .learning import LEARNING
from .memory import MEMORY


_READ_ONLY_TOOLS = {
    "inspect_scene",
    "hover_object",
    "capture_preview_render",
    "capture_multiview_sheet",
    "audit_scene_spatial_qa",
    "search_polyhaven_assets",
    "list_local_asset_libraries",
}


def _pre_tool_safety_hook(ctx: HookContext) -> HookDecision:
    """Deterministic Claude Agent SDK PreToolUse guardrail + Permission Control hook."""
    pmode = getattr(STATE, "permission_mode", "turbo")
    if pmode == "read_only" and ctx.tool_name not in _READ_ONLY_TOOLS:
        return HookDecision(
            action="deny",
            reason=f"Blocked by Permission Mode 'read_only': '{ctx.tool_name}' modifies the scene.",
        )
    if pmode == "ask" and ctx.tool_name in {"clear_default_scene", "execute_blender_python"}:
        return HookDecision(
            action="deny",
            reason=f"Permission Mode 'ask' requires switching to Auto/Turbo before running '{ctx.tool_name}'.",
        )
    if ctx.tool_name == "execute_blender_python":
        from ..tools.python_sandbox import check_blender52_deprecations

        code = str(ctx.tool_input.get("code", ""))
        violations = check_blender52_deprecations(code)
        if violations:
            return HookDecision(
                action="deny",
                reason=f"Blocked by Blender 5.2 guardrail hook: {violations[0]}",
            )
    return HookDecision(action="allow")


def _post_tool_learning_hook(ctx: HookContext) -> Optional[HookDecision]:
    if ctx.tool_output and ctx.tool_output.get("ok"):
        STATE.log(f"[Hook:PostToolUse] {ctx.tool_name} succeeded ({ctx.cursor_role})")
    return None


def _on_error_learning_hook(ctx: HookContext) -> Optional[HookDecision]:
    if ctx.error:
        LEARNING.record_error_fix(
            ctx.tool_name,
            ctx.error,
            "Validate Blender 5.2 object names/parameters and retry cleanly.",
        )
    return None


class ExecutionerAgent:
    """Executes structured plans via InProcessMCPBridge while animating all 6 Swarm Cursors."""

    def __init__(self) -> None:
        self.options = ClaudeAgentOptions(
            system_prompt="Aether Executioner — deterministic Blender 5.2 tool execution with safety hooks.",
            max_turns=24,
            max_retries=2,
            agents=DEFAULT_AGENT_ROSTER,
            hooks={
                "PreToolUse": [HookMatcher(matcher="*", handler=_pre_tool_safety_hook, name="blender52_guardrail")],
                "PostToolUse": [HookMatcher(matcher="*", handler=_post_tool_learning_hook, name="telemetry_logger")],
                "OnError": [HookMatcher(matcher="*", handler=_on_error_learning_hook, name="lesson_recorder")],
            },
        )
        self.mcp = InProcessMCPBridge(TOOL_REGISTRY, self.options)

    def _activate_swarm_companions(self, active_role: str, step_title: str) -> None:
        """Zero-Idle Rule (v4.0): Never activate or pulse idle companion cursors."""
        return

    def execute_steps(self, steps: List[TaskStep], step_delay: float = 0.2) -> Dict[str, Any]:
        STATE.phase = "EXECUTING"
        STATE.active_organ = "EXECUTIONER"
        STATE.set_plan(steps)
        DISPATCHER.run_sync(lambda: save_checkpoint("pre_execute"))

        results: List[Dict[str, Any]] = []
        for idx, step in enumerate(steps):
            if STATE.stop_requested:
                step.status = "skipped"
                continue

            STATE.current_step_index = idx
            step.status = "running"
            step.started_at = time.time()
            role = step.cursor_role or "architect"
            STATE.log(f"[{idx + 1}/{len(steps)}] ({role.upper()}) {step.title}")

            def _resolve_target_pos(s: TaskStep = step, r: str = role) -> tuple:
                args = s.arguments if isinstance(s.arguments, dict) else {}
                obj_name = s.target_object or str(args.get("name") or args.get("object_name") or "")
                obj = bpy.data.objects.get(obj_name) if obj_name else None
                if obj is not None:
                    return (obj.name, get_object_world_center(obj))
                loc = args.get("location")
                if isinstance(loc, (list, tuple)) and len(loc) == 3:
                    return (obj_name, (float(loc[0]), float(loc[1]), float(loc[2])))
                cur = STATE.cursors.get(r)
                return (obj_name, cur.target_world_pos if cur else (0.0, 0.0, 1.0))

            target_obj_name, target_pos = DISPATCHER.run_sync(_resolve_target_pos)

            # Build 1-2 parallel companion cursor targets from upcoming/related steps
            companions = []
            for look_idx in (idx + 1, idx + 2):
                if look_idx < len(steps):
                    nxt = steps[look_idx]
                    nr = nxt.cursor_role or "critic"
                    if nr != role:
                        n_args = nxt.arguments if isinstance(nxt.arguments, dict) else {}
                        n_loc = n_args.get("location")
                        c_pos = (
                            (float(n_loc[0]), float(n_loc[1]), float(n_loc[2]))
                            if isinstance(n_loc, (list, tuple)) and len(n_loc) == 3
                            else (target_pos[0] + 0.9 * (look_idx - idx), target_pos[1] - 0.6, target_pos[2] + 0.4)
                        )
                        companions.append((nr, nxt.target_object or "", c_pos, f"Prep: {nxt.title[:22]}"))

            def _run_one(s: TaskStep = step, r: str = role) -> Dict[str, Any]:
                res = self.mcp.invoke(
                    tool_name=s.tool_name,
                    arguments=s.arguments,
                    agent_name=r,
                    cursor_role=r,
                )
                self._activate_swarm_companions(r, s.title)
                return res

            res = DISPATCHER.run_live_step_choreography(
                role=role,
                target_obj=target_obj_name,
                target_pos=target_pos,
                action_label=step.title,
                step_badge=f"Step {idx + 1}/{len(steps)}",
                build_fn=_run_one,
                companions=companions,
            )
            step.finished_at = time.time()

            if res.get("ok", False):
                step.status = "done"
                step.result_summary = str({k: v for k, v in res.items() if k != "scene"})[:180]
            else:
                step.status = "failed"
                step.error = str(res.get("error", "Tool error"))
                STATE.log(f"Step failed ({step.tool_name}): {step.error}")

            results.append({"step": step.title, "tool": step.tool_name, "role": role, "result": res})

            if step_delay > 0.0:
                time.sleep(step_delay)

        done_count = sum(1 for s in steps if s.status == "done")
        MEMORY.remember(
            kind="execution_run",
            summary=f"Executed {done_count}/{len(steps)} steps for '{STATE.active_goal[:60]}'",
            payload={"done": done_count, "total": len(steps), "goal": STATE.active_goal},
            tags=["execution", STATE.active_provider],
        )
        return {"ok": done_count == len(steps), "steps_done": done_count, "steps_total": len(steps), "results": results}


EXECUTIONER = ExecutionerAgent()
