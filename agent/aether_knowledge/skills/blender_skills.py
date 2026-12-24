"""Modular Blender 5.2 specialist skill playbooks dynamically injected into the Claude Agent SDK."""

from __future__ import annotations

from typing import Dict, List

BLENDER_52_SKILLS: Dict[str, Dict[str, object]] = {
    "core_blender52": {
        "keywords": [],
        "playbook": (
            "[SKILL: BLENDER 5.2 LTS CORE]\n"
            "- Engine ID: 'BLENDER_EEVEE' (never BLENDER_EEVEE_NEXT) or 'CYCLES' with ensure_cycles_gpu(prefer_optix=True).\n"
            "- Compositor: scene.compositing_node_group (never scene.node_tree); OutputFile uses file_output_items.\n"
            "- Shaders: ShaderNodeTexNoise(noise_type='MULTIFRACTAL') (never ShaderNodeTexMusgrave); World sky uses 'MULTIPLE_SCATTERING' (never 'NISHITA').\n"
            "- Booleans: solver='FLOAT' or 'EXACT' (never 'FAST').\n"
            "- Always verify spatial hygiene via audit_scene_spatial_qa and snap floating objects with snap_object_to_surface."
        ),
    },
    "archviz": {
        "keywords": ["arch", "pavilion", "villa", "building", "room", "interior", "wall", "facade", "stairs"],
        "playbook": (
            "[SKILL: ARCHVIZ & PARAMETRIC ARCHITECTURE]\n"
            "- Maintain realistic metric scale (ceiling 3.0-4.5m, doors 2.1m, plinths 0.7-0.9m).\n"
            "- Use beveled edges (ArchBevel 0.008-0.02m) so every edge catches specular highlights.\n"
            "- Use create_geonodes_parametric_facade and place_relative_to for deterministic non-overlapping layouts.\n"
            "- Frame cameras with 24-35mm architectural lens on an unobstructed 3/4 sightline."
        ),
    },
    "sculpting": {
        "keywords": ["sculpt", "statue", "organic", "monolith", "carve", "clay", "brush", "mesh"],
        "playbook": (
            "[SKILL: LIVE ORGANIC SCULPTING]\n"
            "- Select the target mesh via select_and_focus, switch visibly via switch_mode_live('SCULPT'), "
            "and execute incremental sculpt_brush_stroke_live strokes so the user sees every pass live.\n"
            "- Pair Subdivision Surface (levels=1, render_levels=2) with smooth shading and sculptural PBR marble/brass."
        ),
    },
    "geonodes": {
        "keywords": ["scatter", "array", "cable", "pipe", "procedural", "geonode", "geometry node", "facade", "louver"],
        "playbook": (
            "[SKILL: BLENDER 5.2 GEOMETRY NODES]\n"
            "- Use create_geonodes_scatter, create_geonodes_array, create_geonodes_cable_or_pipe, or create_geonodes_parametric_facade.\n"
            "- Expose clean modifier inputs via node_group.interface.new_socket(...)."
        ),
    },
    "materials_lighting": {
        "keywords": ["material", "shader", "pbr", "texture", "hdri", "light", "golden", "museum", "studio", "polyhaven"],
        "playbook": (
            "[SKILL: PBR MATERIALS & KELVIN LIGHTING]\n"
            "- Flip Properties visibly with switch_properties_tab('MATERIAL') or ('WORLD').\n"
            "- Prefer CC0 Poly Haven HDRIs/PBRs (search_polyhaven_assets -> import_polyhaven_hdri/pbr_material) or procedural Principled BSDF.\n"
            "- Pair warm key (3200-3800K) with cool sky bounce (6800-7600K) and exposure around -0.5 to -0.7."
        ),
    },
    "cinematics": {
        "keywords": ["video", "cinema", "camera", "orbit", "dolly", "crane", "walkthrough", "animate", "render", "film"],
        "playbook": (
            "[SKILL: CINEMA CAMERA & VIDEO PRODUCTION]\n"
            "- Frame with setup_cinema_camera or frame_camera_on_bounds, enable Depth of Field (f/2.8), and animate with Bezier F-curves.\n"
            "- Verify framing & lighting across all 4 angles via capture_multiview_sheet on RTX OptiX GPU."
        ),
    },
}


def select_blender_skills(prompt: str) -> str:
    """Select the core Blender 5.2 skill + matching specialist playbooks for `prompt`."""
    low = (prompt or "").lower()
    blocks: List[str] = [str(BLENDER_52_SKILLS["core_blender52"]["playbook"])]
    for key, spec in BLENDER_52_SKILLS.items():
        if key == "core_blender52":
            continue
        kws = spec.get("keywords", [])
        if any(k in low for k in kws):
            blocks.append(str(spec["playbook"]))
    return "\n\n".join(blocks)
