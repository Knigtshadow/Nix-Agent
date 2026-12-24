"""Selective Domain & Sub-Agent Tool Router for Aether AI.

Analyzes a prompt or expanded Smart Vision and selects ONLY the designated
Blender 5.2 tools and specialist sub-agents required for that task—never
dumping unrelated tools into the LLM context.
"""

from __future__ import annotations

from typing import Any, Dict, List, Set, Tuple

# Always-available core tools (scene awareness, custom bpy, spatial QA, constraint solver & internet research)
CORE_TOOLS: Set[str] = {
    "inspect_scene",
    "execute_blender_python",
    "preflight_validate_script",
    "audit_scene_spatial_qa",
    "solve_spatial_constraints",
    "search_learned_skills",
    "research_web_and_learn",
}

DOMAIN_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "terrain": ("terrain", "landscape", "mountain", "valley", "desert", "dune", "cliff", "island", "forest", "environment", "outdoor", "nature", "ground", "hill", "biome"),
    "archviz": ("pavilion", "villa", "building", "house", "room", "interior", "gallery", "museum", "architecture", "wall", "floor", "ceiling", "city", "alley", "street", "bridge", "stairs", "layout", "place"),
    "sculpt": ("sculpt", "statue", "monolith", "organic", "character", "creature", "bust", "carve", "smooth", "subdivide"),
    "geonodes": ("scatter", "array", "cable", "pipe", "facade", "procedural", "geonodes", "geometry nodes", "instancing", "trees", "rocks", "grass", "biome"),
    "material": ("material", "texture", "pbr", "uv", "unwrap", "shader", "metal", "wood", "stone", "marble", "glass", "roughness", "color", "paint", "brick", "concrete"),
    "lighting": ("light", "shadow", "sun", "hdri", "sky", "night", "sunset", "golden hour", "neon", "lamp", "studio", "dramatic", "mood", "atmosphere", "fog"),
    "cinematics": ("camera", "render", "orbit", "animate", "animation", "video", "dolly", "crane", "walkthrough", "dof", "compositor", "glare", "shot", "frame", "verify", "qa", "review"),
    "movie": ("movie", "film", "rig", "armature", "skeleton", "walk", "breathe", "cloth", "banner", "physics", "rigid body", "simulation", "wind", "fog", "volumetric", "cut", "sequence", "timeline", "act", "character"),
    "game": ("game", "lod", "low poly", "retopo", "collider", "collision", "ucx", "unity", "unreal", "godot", "glb", "gltf", "fbx", "export", "pivot", "triangulate"),
    "assets": ("polyhaven", "asset", "import", "library", "download", "hdri", "kitbash", "furniture", "prop", "skill", "reuse"),
}

DOMAIN_TOOL_MAP: Dict[str, Set[str]] = {
    "terrain": {"build_terrain_environment", "create_modular_gn_scatter_biome", "create_geonodes_scatter", "clear_default_scene", "snap_object_to_surface", "solve_spatial_constraints"},
    "archviz": {"build_modern_pavilion", "create_modular_gn_architecture_array", "solve_spatial_constraints", "clear_default_scene", "place_relative_to", "snap_object_to_surface", "run_learned_skill"},
    "sculpt": {"create_organic_sculpture", "smooth_and_subdivide_meshes"},
    "geonodes": {"create_modular_gn_scatter_biome", "create_modular_gn_architecture_array", "create_geonodes_scatter", "create_geonodes_array", "create_geonodes_cable_or_pipe", "create_geonodes_parametric_facade"},
    "material": {"unwrap_and_prep_uvs", "create_pbr_material", "apply_pbr_to_unshaded_objects", "import_polyhaven_pbr_material"},
    "lighting": {"setup_archviz_lighting", "import_polyhaven_hdri"},
    "cinematics": {"setup_cinema_camera", "animate_cinema_camera", "frame_camera_on_bounds", "setup_cinematic_render_and_compositor", "capture_preview_render", "capture_3view_qa_sheet", "run_vlm_visual_verification"},
    "movie": {"rig_and_animate_subject", "setup_movie_physics_fx", "build_movie_shot_sequence", "setup_cinematic_render_and_compositor", "run_vlm_visual_verification"},
    "game": {"prepare_game_asset_lods", "export_game_gltf_fbx", "unwrap_and_prep_uvs", "search_and_import_local_asset", "solve_spatial_constraints"},
    "assets": {"search_learned_skills", "run_learned_skill", "save_learned_skill", "search_and_import_local_asset", "search_polyhaven_assets", "import_polyhaven_hdri", "import_polyhaven_pbr_material", "list_local_asset_libraries"},
}


def classify_prompt_domains(prompt: str) -> List[str]:
    """Return ordered list of designated domains matched by `prompt`."""
    import re

    low = (prompt or "").lower()
    matched: List[str] = []
    for domain, kws in DOMAIN_KEYWORDS.items():
        if any(re.search(rf"\b{re.escape(k)}\b", low) for k in kws):
            matched.append(domain)

    # "Full render pipeline" / "final production" ALWAYS requires full materials + lighting + cinematics
    if any(k in low for k in ("full render pipeline", "render pipeline", "final production", "full render", "production render")):
        for req_d in ("material", "lighting", "cinematics"):
            if req_d not in matched:
                matched.append(req_d)

    # Full-scene fallback when prompt is general: material + lighting + cinematics
    if not matched:
        matched = ["archviz", "material", "lighting", "cinematics"]
    else:
        # Building geometry almost always benefits from UV/materials & lighting
        if any(d in matched for d in ("terrain", "archviz", "sculpt", "geonodes")):
            if "material" not in matched:
                matched.append("material")
            if "lighting" not in matched:
                matched.append("lighting")
    return matched


def select_designated_tool_schemas(prompt: str, max_tools: int = 6) -> Tuple[List[str], List[Dict[str, Any]]]:
    """RAG-MCP Top-K Tool Pruning: return `(domains, top_k_schemas)` with only the 3-6 most relevant tools."""
    import re
    from ..tools import TOOL_REGISTRY

    domains = classify_prompt_domains(prompt)
    allowed: Set[str] = set(CORE_TOOLS)
    for d in domains:
        allowed.update(DOMAIN_TOOL_MAP.get(d, set()))

    prompt_tokens = set(re.findall(r"[a-z0-9_]{3,}", (prompt or "").lower()))
    all_schemas = TOOL_REGISTRY.to_openai_schemas()
    candidates = [s for s in all_schemas if s["function"]["name"] in allowed]

    # Always keep execute_blender_python + inspect_scene; rank remaining by lexical relevance
    pinned_names = {"execute_blender_python", "inspect_scene"}
    pinned = [s for s in candidates if s["function"]["name"] in pinned_names]
    scored = []
    for s in candidates:
        name = s["function"]["name"]
        if name in pinned_names:
            continue
        blob = (name.replace("_", " ") + " " + s["function"].get("description", "")).lower()
        toks = set(re.findall(r"[a-z0-9_]{3,}", blob))
        overlap = len(prompt_tokens & toks)
        # Boost direct domain hits
        domain_boost = 2 if any(name in DOMAIN_TOOL_MAP.get(d, set()) for d in domains[:2]) else 0
        scored.append((overlap * 3 + domain_boost, name, s))

    scored.sort(key=lambda x: (-x[0], x[1]))
    k = max(3, min(6, int(max_tools)))
    top_rest = [item[2] for item in scored[: max(1, k - len(pinned))]]
    return domains, (pinned + top_rest)[:k]


def compile_gbnf_json_schema(tool_schemas: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Compile a flat JSON Schema (`additionalProperties: false`) for llama-server GBNF grammar enforcement."""
    tool_names = [s["function"]["name"] for s in tool_schemas] or ["execute_blender_python"]
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["thought", "tool_calls", "done"],
        "properties": {
            "thought": {"type": "string"},
            "plan": {"type": "array", "items": {"type": "string"}},
            "tool_calls": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["title", "tool_name", "arguments"],
                    "properties": {
                        "title": {"type": "string"},
                        "tool_name": {"type": "string", "enum": tool_names},
                        "arguments": {"type": "object"},
                        "target_object": {"type": "string"},
                    },
                },
            },
            "final_answer": {"type": "string"},
            "done": {"type": "boolean"},
        },
    }
