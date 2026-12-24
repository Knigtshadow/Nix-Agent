"""Brain Organ: Structured Prompt Refiner, Polish Prompt Generator & Multi-Agent Plan Orchestrator."""

from __future__ import annotations

import json
from typing import Any, Dict, List

from ..core.state import STATE, TaskStep, new_id
from ..providers import PROVIDER_REGISTRY
from ..tools import TOOL_REGISTRY
from .memory import MEMORY


def infer_cursor_role(tool_name: str) -> str:
    """Map every Blender tool to its specialized cursor in the 6-cursor swarm."""
    t = (tool_name or "").lower()
    if any(k in t for k in ("pavilion", "arch", "clear_default", "transform")):
        return "architect"
    if any(k in t for k in ("sculpt", "smooth", "subdivide")):
        return "sculptor"
    if any(k in t for k in ("pbr", "material", "shade")):
        return "materials"
    if any(k in t for k in ("light", "sky", "kelvin")):
        return "lighting"
    if any(k in t for k in ("camera", "animate", "render", "compositor")):
        return "director"
    return "critic"


def _deterministic_refine(raw_prompt: str, research_brief: Dict[str, Any]) -> Dict[str, Any]:
    """Structured offline prompt refiner used as baseline or when provider is offline."""
    g = (raw_prompt or "").lower()
    style = "Minimalist Architectural Pavilion"
    if "museum" in g or "gallery" in g:
        style = "Contemporary Sculptural Museum Gallery"
    elif "villa" in g or "house" in g:
        style = "Luxury Cantilevered Architectural Villa"
    elif "interior" in g or "room" in g:
        style = "Warm Architectural Interior Showcase"

    lighting = "golden_hour_archviz"
    if "museum" in g or "dramatic" in g or "dark" in g:
        lighting = "dramatic_museum"
    elif "studio" in g:
        lighting = "studio_three_point"
    elif "overcast" in g or "soft" in g:
        lighting = "overcast_soft"

    sculpture_mat = "brushed_brass" if ("brass" in g or "gold" in g) else "sculptural_marble"
    sculpture_style = "organic_form" if "organic" in g else "twisted_monolith"

    motion = "orbit_hero"
    if "walkthrough" in g:
        motion = "architectural_walkthrough"
    elif "dolly" in g or "push" in g:
        motion = "dolly_push_in"
    elif "crane" in g:
        motion = "crane_reveal"

    return {
        "project_title": style,
        "raw_intent": raw_prompt,
        "architecture": {
            "enabled": not ("sculpture only" in g),
            "dimensions_m": [12.0, 9.0, 4.2],
            "include_pool": "no pool" not in g,
            "key_elements": [
                "Cantilevered concrete roof + warm oak soffit",
                "Travertine rear feature wall + oak louver screen",
                "Floor-to-ceiling glazing with dark anodized mullions",
                "Museum plinth with brushed brass trim",
            ],
        },
        "sculpture": {
            "enabled": True,
            "style": sculpture_style,
            "material_preset": sculpture_mat,
            "height_m": 2.15,
        },
        "materials": {
            "palette": ["travertine_stone", "architectural_concrete", "warm_oak_wood", sculpture_mat, "dark_anodized_metal"],
            "pbr_rules": "Blender 5.2 Principled BSDF + Multifractal roughness & subtle bump",
        },
        "lighting": {
            "preset": lighting,
            "exposure": -0.65,
            "sky": "MULTIPLE_SCATTERING",
        },
        "cinematics": {
            "lens_mm": 32.0,
            "fstop": 2.8,
            "motion": motion,
            "frames": [1, 120],
            "fps": 24,
            "render_preset": "eevee_cinematic" if "eevee" in g else "cycles_archviz",
        },
        "quality_criteria": [
            "Open 3/4 sightline unobstructed by glass mullions",
            "Zero unshaded or faceted meshes",
            "Smooth Bezier camera choreography + Fog Glow compositor",
        ],
        "applied_lessons": research_brief.get("lessons", [])[:4],
    }


def format_refined_summary(refined: Dict[str, Any]) -> str:
    arch = refined.get("architecture", {})
    sc = refined.get("sculpture", {})
    lt = refined.get("lighting", {})
    cin = refined.get("cinematics", {})
    return (
        f"{refined.get('project_title', 'Aether Production')} | "
        f"Sculpture: {sc.get('style', 'twisted_monolith')} ({sc.get('material_preset', 'sculptural_marble')}) | "
        f"Lighting: {lt.get('preset', 'golden_hour_archviz')} | "
        f"Camera: {cin.get('lens_mm', 32)}mm {cin.get('motion', 'orbit_hero')} ({cin.get('render_preset', 'cycles_archviz')}) | "
        f"Pool: {arch.get('include_pool', True)}"
    )


class BrainOrchestrator:
    """Coordinates Stage 1 (Refined Prompt), Stage 2 (Build Plan), and Stage 3 (Polish on Refined Prompt)."""

    def refine_prompt(
        self,
        raw_prompt: str,
        research_brief: Dict[str, Any],
        provider_id: str | None = None,
    ) -> Dict[str, Any]:
        STATE.phase = "REFINING_PROMPT"
        STATE.active_organ = "BRAIN"
        STATE.raw_prompt = raw_prompt
        STATE.set_cursor_target(
            role="architect",
            action_label="Brain: Refining Prompt Spec",
            detail_label=raw_prompt[:42],
            pulse=True,
        )

        baseline = _deterministic_refine(raw_prompt, research_brief)
        pid = provider_id or STATE.active_provider
        provider = PROVIDER_REGISTRY.get(pid)

        # If using an LLM/CLI provider that supports custom prompt refinement, let it enrich the spec
        if hasattr(provider, "refine_prompt") and pid != "builtin_autonomous":
            try:
                enriched = provider.refine_prompt(raw_prompt, research_brief, baseline)
                if isinstance(enriched, dict) and enriched.get("project_title"):
                    baseline.update(enriched)
            except Exception as exc:
                STATE.log(f"Provider refine fallback to structured baseline: {exc}")

        STATE.refined_prompt = baseline
        STATE.refined_prompt_text = format_refined_summary(baseline)

        # Auto-seed a smart Polish Prompt that explicitly targets this Refined Prompt
        if not STATE.polish_prompt.strip():
            STATE.polish_prompt = self.suggest_polish_prompt(baseline, [])

        MEMORY.remember(
            kind="refined_prompt",
            summary=f"{baseline.get('project_title')}: {raw_prompt[:90]}",
            payload=baseline,
            tags=["archviz", "refined", baseline.get("lighting", {}).get("preset", "")],
        )
        STATE.log(f"Refined prompt locked: {STATE.refined_prompt_text}")
        return baseline

    def suggest_polish_prompt(
        self,
        refined_prompt: Dict[str, Any],
        suggestions: List[Any],
    ) -> str:
        title = refined_prompt.get("project_title", "the scene")
        lighting = refined_prompt.get("lighting", {}).get("preset", "golden_hour_archviz")
        motion = refined_prompt.get("cinematics", {}).get("motion", "orbit_hero")
        issue_note = ""
        if suggestions:
            issue_note = f" Fix {len(suggestions)} audit issue(s): " + ", ".join(
                getattr(s, "title", str(s)) for s in suggestions[:3]
            ) + "."
        return (
            f"Polish '{title}' based on the refined specification: sharpen PBR surface micro-detail, "
            f"ensure smooth bevels on all architecture/sculptures, balance {lighting} contrast, "
            f"refine {motion} Bezier camera easing, and verify denoised Fog Glow compositing.{issue_note}"
        )

    def plan_build(
        self,
        refined_prompt: Dict[str, Any],
        research_brief: Dict[str, Any],
        provider_id: str | None = None,
    ) -> List[TaskStep]:
        STATE.phase = "PLANNING"
        STATE.active_organ = "BRAIN"
        pid = provider_id or STATE.active_provider
        provider = PROVIDER_REGISTRY.get(pid)

        structured_goal = (
            f"REFINED SPECIFICATION:\n{json.dumps(refined_prompt, indent=2)}\n\n"
            f"ORIGINAL USER PROMPT: {refined_prompt.get('raw_intent', '')}\n"
            f"LESSONS TO OBEY: {research_brief.get('lessons', [])[:6]}"
        )

        plan_resp = provider.plan(
            goal=structured_goal,
            scene_summary=research_brief.get("scene_summary", {}),
            tool_schemas=TOOL_REGISTRY.to_openai_schemas(),
        )
        STATE.log(f"Brain ({provider.display_name}): {plan_resp.reasoning}")

        steps: List[TaskStep] = []
        for s in plan_resp.steps:
            steps.append(
                TaskStep(
                    id=new_id("step"),
                    title=s.title,
                    tool_name=s.tool_name,
                    arguments=dict(s.arguments),
                    target_object=s.target_object,
                    cursor_role=infer_cursor_role(s.tool_name),
                )
            )
        return steps

    def plan_polish(
        self,
        refined_prompt: Dict[str, Any],
        polish_prompt: str,
        research_brief: Dict[str, Any],
        provider_id: str | None = None,
        render_path: str = "",
    ) -> List[TaskStep]:
        """Generate a targeted polish plan that acts explicitly on the Refined Prompt + live scene."""
        STATE.phase = "POLISHING"
        STATE.active_organ = "BRAIN"
        pid = provider_id or STATE.active_provider
        provider = PROVIDER_REGISTRY.get(pid)

        combined_goal = (
            f"POLISH PASS ACTING ON REFINED SPECIFICATION.\n"
            f"REFINED SPEC: {json.dumps(refined_prompt)}\n"
            f"POLISH INSTRUCTIONS: {polish_prompt}\n"
            f"Do NOT clear the scene. Only refine materials, geometry bevels/smoothing, lighting balance, "
            f"camera framing/easing, and compositor polish."
        )

        # Let external/local LLM provider plan polish if available (with optional vision render!)
        if pid != "builtin_autonomous":
            try:
                if hasattr(provider, "plan_with_vision") and render_path:
                    plan_resp = provider.plan_with_vision(
                        goal=combined_goal,
                        scene_summary=research_brief.get("scene_summary", {}),
                        tool_schemas=TOOL_REGISTRY.to_openai_schemas(),
                        image_path=render_path,
                    )
                else:
                    plan_resp = provider.plan(
                        goal=combined_goal,
                        scene_summary=research_brief.get("scene_summary", {}),
                        tool_schemas=TOOL_REGISTRY.to_openai_schemas(),
                    )
                if plan_resp.steps:
                    return [
                        TaskStep(
                            id=new_id("pol"),
                            title=s.title,
                            tool_name=s.tool_name,
                            arguments=dict(s.arguments),
                            target_object=s.target_object,
                            cursor_role=infer_cursor_role(s.tool_name),
                        )
                        for s in plan_resp.steps
                        if s.tool_name != "clear_default_scene"
                    ]
            except Exception as exc:
                STATE.log(f"Polish planner fallback to deterministic polish pass: {exc}")

        # Deterministic precision polish pass acting directly on the Refined Prompt
        lt_preset = refined_prompt.get("lighting", {}).get("preset", "golden_hour_archviz")
        p_low = (polish_prompt or "").lower()
        if "dramatic" in p_low or "museum" in p_low:
            lt_preset = "dramatic_museum"
        elif "studio" in p_low:
            lt_preset = "studio_three_point"
        elif "golden" in p_low:
            lt_preset = "golden_hour_archviz"

        motion = refined_prompt.get("cinematics", {}).get("motion", "orbit_hero")
        if "dolly" in p_low:
            motion = "dolly_push_in"
        elif "crane" in p_low:
            motion = "crane_reveal"
        elif "walkthrough" in p_low:
            motion = "architectural_walkthrough"

        mat_preset = refined_prompt.get("sculpture", {}).get("material_preset", "sculptural_marble")
        if "brass" in p_low or "gold" in p_low:
            mat_preset = "brushed_brass"
        elif "marble" in p_low:
            mat_preset = "sculptural_marble"

        steps = [
            TaskStep(
                id=new_id("pol"),
                title="Audit scene against refined specification",
                tool_name="inspect_scene",
                arguments={"include_materials": True},
                cursor_role="critic",
            ),
            TaskStep(
                id=new_id("pol"),
                title=f"Polish hero sculpture PBR ({mat_preset})",
                tool_name="create_pbr_material",
                arguments={
                    "material_name": f"Polish_{mat_preset}",
                    "preset": mat_preset,
                    "assign_to": "Hero_Sculpture",
                },
                target_object="Hero_Sculpture",
                cursor_role="materials",
            ),
            TaskStep(
                id=new_id("pol"),
                title="Smooth & bevel any unrefined geometry",
                tool_name="smooth_and_subdivide_meshes",
                arguments={"min_subsurf_levels": 1},
                target_object="Hero_Sculpture",
                cursor_role="sculptor",
            ),
            TaskStep(
                id=new_id("pol"),
                title=f"Refine lighting contrast ({lt_preset})",
                tool_name="setup_archviz_lighting",
                arguments={"preset": lt_preset, "replace_existing": True},
                cursor_role="lighting",
            ),
            TaskStep(
                id=new_id("pol"),
                title=f"Refine cinema camera easing ({motion})",
                tool_name="animate_cinema_camera",
                arguments={"motion": motion, "frame_start": 1, "frame_end": 120, "fps": 24},
                target_object="Aether_Cinema_Cam",
                cursor_role="director",
            ),
            TaskStep(
                id=new_id("pol"),
                title="Verify denoised render & Fog Glow compositor",
                tool_name="setup_cinematic_render_and_compositor",
                arguments={
                    "preset": refined_prompt.get("cinematics", {}).get("render_preset", "cycles_archviz"),
                    "width": 1920,
                    "height": 1080,
                },
                cursor_role="director",
            ),
        ]
        return steps


BRAIN = BrainOrchestrator()
