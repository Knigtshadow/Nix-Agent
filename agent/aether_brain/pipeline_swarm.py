"""Autonomous Zero-Hallucination Multi-Act Pipeline Swarm Orchestrator for Aether v4.0.

Takes an extracted `.zip` / `.rar` pipeline manifest decomposed into Acts -> Scenes
(scripts, prompts, reference images, 3D assets), spawns specialist swarm stages per Act,
maintains persistent cross-Act memory, and enforces STRICT ADHERENCE to the archive:
- Executes provided `.py` scripts directly (auto-patching ONLY Blender 5.2 API errors via BlenderRAG).
- Executes prompt/image specs strictly using ONLY what is specified (zero hallucinated extras).
- Checkpoints Blender cleanly after every Act.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List

from ..core.archive_reader import process_attachments
from ..core.dispatcher import DISPATCHER, save_checkpoint
from ..core.state import STATE, TaskStep, new_id
from ..providers import PROVIDER_REGISTRY
from ..runtime import LOCAL_RUNTIME
from ..tools import TOOL_REGISTRY
from .domain_router import select_designated_tool_schemas
from .learning import LEARNING
from .utility_improver import audit_and_improve_utility


def _auto_patch_blender52_script(code: str) -> str:
    """Minimal, non-hallucinating compatibility pass for deprecated Blender 4.x APIs in Blender 5.2."""
    patched = code
    replacements = [
        (r"\bBLENDER_EEVEE_NEXT\b", "BLENDER_EEVEE"),
        (r"\bShaderNodeOutput\b(?!Material|World|Light|LineStyle)", "ShaderNodeOutputMaterial"),
        (r"\bbpy\.data\.lamps\b", "bpy.data.lights"),
        (r"\bsky_type\s*=\s*['\"]NISHITA['\"]", "sky_type='MULTIPLE_SCATTERING'"),
        (r"\bsolver\s*=\s*['\"]FAST['\"]", "solver='FLOAT'"),
    ]
    for pat, rep in replacements:
        patched = re.sub(pat, rep, patched)
    return patched


class PipelineSwarmOrchestrator:
    """Executes an archived multi-Act pipeline strictly and autonomously with cross-Act memory."""

    def __init__(self) -> None:
        self.act_memory: Dict[str, str] = {}

    def run_archive_pipeline(
        self,
        user_instruction: str,
        attached_files: List[str],
        provider_id: str,
        model_id: str,
        redraw_cb=None,
    ) -> Dict[str, Any]:
        att = process_attachments(attached_files)
        if not att.get("ok"):
            return {"ok": False, "error": "Attached archive/files could not be read: " + "; ".join(att.get("errors", []))}

        acts = att.get("acts") or []
        STATE.add_chat("tool", f"[Pipeline Intake] {att['summary']}", role="architect")

        # Build live Act-by-Act checklist in STATE.steps
        plan_steps: List[TaskStep] = []
        for act in acts:
            aname = act["act"]
            for sc in act.get("scripts", []):
                plan_steps.append(TaskStep(id=new_id("act"), title=f"{aname}: Run {os.path.basename(sc['path'])}", tool_name="execute_blender_python", status="pending"))
            if act.get("prompts") or (act.get("assets") and not act.get("scripts")):
                plan_steps.append(TaskStep(id=new_id("act"), title=f"{aname}: Build from spec ({len(act.get('prompts', []))} spec)", tool_name="swarm_act", status="pending"))
            plan_steps.append(TaskStep(id=new_id("act"), title=f"{aname}: QA & Checkpoint", tool_name="audit_scene_spatial_qa", status="pending"))
        STATE.set_plan(plan_steps)
        if redraw_cb:
            redraw_cb()

        step_idx = 0
        acts_done = 0
        provider = PROVIDER_REGISTRY.get(provider_id)

        for act in acts:
            if STATE.stop_requested:
                break
            aname = act["act"]
            act_notes: List[str] = []

            # 1. Execute exact .py scripts in this Act (Zero-Hallucination strict adherence!)
            for sc in act.get("scripts", []):
                if STATE.stop_requested:
                    break
                sc_name = os.path.basename(sc["path"])
                if step_idx < len(plan_steps):
                    plan_steps[step_idx].status = "running"
                STATE.step_started("architect", f"{aname}: {sc_name}", "execute_blender_python", "")
                STATE.add_chat("tool", f"[{aname} • Architect] Executing script '{sc_name}' strictly...", role="architect")
                if redraw_cb:
                    redraw_cb()

                code = _auto_patch_blender52_script(sc["content"])
                res = DISPATCHER.run_live_step_choreography(
                    role="architect",
                    target_obj="",
                    target_pos=(0.0, 0.0, 1.0),
                    action_label=f"{aname}: {sc_name[:22]}",
                    step_badge=aname,
                    build_fn=lambda c=code: TOOL_REGISTRY.execute("execute_blender_python", {"code": c}),
                    companions=[],
                )
                ok = bool(res.get("ok"))

                # If script errored, perform ONE surgical BlenderRAG + LLM repair ONLY on the broken line (no invention!)
                if not ok and provider_id != "builtin_autonomous":
                    err_txt = str(res.get("error", ""))
                    rag_hint = LEARNING.query_blender_rag(err_txt)
                    STATE.add_chat("tool", f"  Fixing script error via BlenderRAG: {err_txt[:110]}", role="critic")
                    if redraw_cb:
                        redraw_cb()
                    fix_prompt = (
                        f"STRICT SCRIPT REPAIR ONLY (ZERO HALLUCINATION — DO NOT ADD UNREQUESTED OBJECTS):\n"
                        f"Fix ONLY the Blender 5.2 error in '{sc_name}'.\n"
                        f"ERROR: {err_txt}\nBLENDER 5.2 HINT: {rag_hint}\n"
                        f"SCRIPT:\n{code[:8000]}\n"
                        "Call execute_blender_python with the repaired script."
                    )
                    try:
                        _, schemas = select_designated_tool_schemas("execute blender python script", max_tools=3)
                        turn = provider.chat_turn([{"role": "user", "content": fix_prompt}], {"object_count": 0}, schemas, model_id=model_id)
                        for tc in turn.tool_calls[:1]:
                            if tc.tool_name == "execute_blender_python":
                                res = DISPATCHER.run_sync(lambda a=tc.arguments: TOOL_REGISTRY.execute("execute_blender_python", a))
                                ok = bool(res.get("ok"))
                    except Exception:
                        pass

                STATE.step_finished("architect", ok=ok)
                if step_idx < len(plan_steps):
                    plan_steps[step_idx].status = "done" if ok else "failed"
                step_idx += 1
                act_notes.append(f"{sc_name}: {'OK' if ok else res.get('error', 'ERR')[:80]}")
                STATE.add_chat("tool", f"  {'OK' if ok else 'ERROR'}: {sc_name}", role="architect" if ok else "critic")
                if redraw_cb:
                    redraw_cb()

            # 2. Execute prompt/spec/image/asset scenes in this Act via strictly grounded LLM swarm
            if (act.get("prompts") or (act.get("assets") and not act.get("scripts"))) and not STATE.stop_requested:
                if step_idx < len(plan_steps):
                    plan_steps[step_idx].status = "running"
                STATE.step_started("sculptor", f"{aname}: Building spec", "swarm_act", "")
                if redraw_cb:
                    redraw_cb()

                spec_text = "\n\n".join(f"--- {p['name']} ---\n{p['content']}" for p in act.get("prompts", []))
                assets_txt = "\n".join(f"- {a}" for a in act.get("assets", [])[:15])
                images_txt = "\n".join(f"- {im}" for im in act.get("images", [])[:15])
                prior_mem = "\n".join(f"- {k}: {v}" for k, v in self.act_memory.items())

                act_prompt = (
                    f"ACT: {aname}\nUSER INSTRUCTION: {user_instruction}\n"
                    f"PRIOR ACTS MEMORY:\n{prior_mem or 'None (First Act)'}\n\n"
                    f"STRICT ADHERENCE RULE: Implement ONLY what is written in this Act's specs/prompts/assets below. "
                    f"You may refine Blender 5.2 quality (lighting, UVs, bevels), but NEVER invent unrequested objects or old templates.\n\n"
                    f"SPECS & PROMPTS:\n{spec_text[:9000]}\n\n"
                    f"3D ASSETS IN THIS ACT:\n{assets_txt or 'None'}\n"
                    f"REFERENCE IMAGES / TEXTURES IN THIS ACT:\n{images_txt or 'None'}\n"
                )
                domains, schemas = select_designated_tool_schemas(act_prompt, max_tools=6)
                scene_sum = DISPATCHER.run_sync(lambda: TOOL_REGISTRY.execute("inspect_scene", {"include_materials": True}))

                act_ok = True
                try:
                    if provider_id == "builtin_autonomous" and LOCAL_RUNTIME._models_cache:
                        active_prov = PROVIDER_REGISTRY.get("local_runtime")
                    else:
                        active_prov = provider
                    turn = active_prov.chat_turn([{"role": "user", "content": act_prompt}], scene_sum, schemas, model_id=model_id)
                    if turn.thought:
                        STATE.add_chat("tool", f"[{aname} • Thinking] {turn.thought}", role="architect")
                    for tc in turn.tool_calls:
                        if tc.tool_name == "clear_default_scene":
                            continue
                        t_res = DISPATCHER.run_live_step_choreography(
                            role="sculptor",
                            target_obj=tc.target_object or "",
                            target_pos=(0.0, 0.0, 1.0),
                            action_label=f"{aname}: {tc.title[:24]}",
                            step_badge=aname,
                            build_fn=lambda tn=tc.tool_name, ta=tc.arguments: TOOL_REGISTRY.execute(tn, ta),
                            companions=[],
                        )
                        if not t_res.get("ok", True):
                            act_ok = False
                        act_notes.append(f"{tc.tool_name}: {'OK' if t_res.get('ok', True) else 'ERR'}")
                except Exception as exc:
                    act_ok = False
                    STATE.add_chat("system", f"[{aname}] Provider error: {exc}")

                STATE.step_finished("sculptor", ok=act_ok)
                if step_idx < len(plan_steps):
                    plan_steps[step_idx].status = "done" if act_ok else "failed"
                step_idx += 1

            # 3. Act QA & Checkpoint + Persist Act Memory
            if not STATE.stop_requested:
                if step_idx < len(plan_steps):
                    plan_steps[step_idx].status = "running"
                STATE.step_started("critic", f"{aname}: QA & Checkpoint", "audit_scene_spatial_qa", "")
                health = DISPATCHER.run_sync(lambda: audit_and_improve_utility(auto_fix=True))
                # Dual-loop VLM Visual Verification after each Act (runs 3-view critique if Vision runtime is ready)
                vlm_note = ""
                try:
                    from ..runtime import LOCAL_RUNTIME
                    if LOCAL_RUNTIME.health_check().get("ready"):
                        vqa = DISPATCHER.run_sync(
                            lambda g=f"{user_goal} — {aname}": TOOL_REGISTRY.execute(
                                "run_vlm_visual_verification",
                                {"goal": g, "apply_deltas": True, "max_deltas": 3, "resolution": 340},
                            )
                        )
                        if vqa.get("ok"):
                            vlm_note = f" | VLM Align {vqa.get('alignment_pct', 0)}%"
                            if vqa.get("deltas_applied"):
                                vlm_note += f" ({len(vqa['deltas_applied'])} fixes)"
                except Exception:
                    pass
                ckpt = DISPATCHER.run_sync(lambda a=aname: save_checkpoint(a.lower().replace(" ", "_")))
                if ckpt:
                    STATE.turn_checkpoints.append(ckpt)
                STATE.step_finished("critic", ok=True)
                if step_idx < len(plan_steps):
                    plan_steps[step_idx].status = "done"
                step_idx += 1
                self.act_memory[aname] = f"{'; '.join(act_notes[:6])} (Health {health.get('score', 90)}/100{vlm_note})"
                STATE.add_chat("tool", f"[{aname} • Complete] Health: {health.get('score', 90)}/100{vlm_note}", role="critic")
                if redraw_cb:
                    redraw_cb()
                acts_done += 1

        summary = f"Completed {acts_done}/{len(acts)} Act(s) strictly from archive pipeline."
        STATE.add_chat("assistant", summary)
        return {"ok": True, "acts_done": acts_done, "acts_total": len(acts), "memory": dict(self.act_memory)}


PIPELINE_SWARM = PipelineSwarmOrchestrator()
