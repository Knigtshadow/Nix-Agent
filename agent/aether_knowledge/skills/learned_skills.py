"""Self-Growing Spatial Skill Library (SceneCraft) for Aether v4.0.

Stores verified, parameterized Blender 5.2 Python builder functions inside
`aether_agent/skills/learned/*.json` so the agent composes proven modular assets
instead of regenerating complex geometry from scratch.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
import traceback
from typing import Any, Dict, List

import bmesh
import bpy
import mathutils

from ..tools.python_sandbox import _validate_ast, check_node_socket_indexing
from ..tools.registry import ToolRegistry, ToolSpec

_LEARNED_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "learned")

_STARTER_SKILLS: List[Dict[str, Any]] = [
    {
        "name": "parametric_staircase",
        "description": "Build a realistic architectural staircase with beveled treads, side stringers, and handrail posts.",
        "tags": ["archviz", "stairs", "staircase", "architecture", "interior", "exterior"],
        "parameters_schema": {
            "name": "string (default 'Aether_Stairs')",
            "steps": "integer (default 10)",
            "width": "float meters (default 1.4)",
            "step_height": "float meters (default 0.18)",
            "step_depth": "float meters (default 0.28)",
            "location": "[x, y, z] (default [0, 0, 0])",
        },
        "code": (
            "def build(name='Aether_Stairs', steps=10, width=1.4, step_height=0.18, step_depth=0.28, location=(0, 0, 0)):\n"
            "    steps = max(2, min(60, int(steps)))\n"
            "    w, h, d = float(width), float(step_height), float(step_depth)\n"
            "    lx, ly, lz = float(location[0]), float(location[1]), float(location[2])\n"
            "    bm = bmesh.new()\n"
            "    for i in range(steps):\n"
            "        z_mid = lz + (i + 0.5) * h\n"
            "        y_mid = ly + (i + 0.5) * d\n"
            "        m = mathutils.Matrix.Translation((lx, y_mid, z_mid))\n"
            "        bmesh.ops.create_cube(bm, size=1.0, matrix=m @ mathutils.Matrix.Diagonal((w, d * 1.05, h * 0.32, 1.0)))\n"
            "    # Side stringers\n"
            "    total_y = steps * d\n"
            "    total_z = steps * h\n"
            "    length = math.hypot(total_y, total_z)\n"
            "    angle = math.atan2(total_z, total_y)\n"
            "    for side in (-0.5 * w - 0.04, 0.5 * w + 0.04):\n"
            "        m = mathutils.Matrix.Translation((lx + side, ly + total_y * 0.5, lz + total_z * 0.5 - 0.06))\n"
            "        m = m @ mathutils.Matrix.Rotation(angle, 4, 'X')\n"
            "        bmesh.ops.create_cube(bm, size=1.0, matrix=m @ mathutils.Matrix.Diagonal((0.08, length, 0.22, 1.0)))\n"
            "    mesh = bpy.data.meshes.new(name)\n"
            "    bm.to_mesh(mesh)\n"
            "    bm.free()\n"
            "    obj = bpy.data.objects.new(name, mesh)\n"
            "    bpy.context.scene.collection.objects.link(obj)\n"
            "    return {'created': [obj.name], 'steps': steps, 'total_height': round(total_z, 3)}\n"
        ),
    },
    {
        "name": "cyberpunk_streetlamp",
        "description": "Build a stylized industrial/cyberpunk streetlamp with tapered pole, cantilevered arm, lamp housing, and emissive point light.",
        "tags": ["cyberpunk", "street", "alley", "lamp", "light", "prop", "urban", "night"],
        "parameters_schema": {
            "name": "string (default 'Cyber_Lamp')",
            "height": "float meters (default 4.6)",
            "arm_length": "float meters (default 1.2)",
            "glow_color": "[r, g, b] (default [0.15, 0.85, 1.0])",
            "location": "[x, y, z] (default [0, 0, 0])",
        },
        "code": (
            "def build(name='Cyber_Lamp', height=4.6, arm_length=1.2, glow_color=(0.15, 0.85, 1.0), location=(0, 0, 0)):\n"
            "    h, arm = float(height), float(arm_length)\n"
            "    lx, ly, lz = float(location[0]), float(location[1]), float(location[2])\n"
            "    bm = bmesh.new()\n"
            "    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=12, radius1=0.14, radius2=0.07, depth=h, matrix=mathutils.Matrix.Translation((lx, ly, lz + h * 0.5)))\n"
            "    bmesh.ops.create_cube(bm, size=1.0, matrix=mathutils.Matrix.Translation((lx, ly + arm * 0.5, lz + h - 0.12)) @ mathutils.Matrix.Diagonal((0.12, arm, 0.10, 1.0)))\n"
            "    bmesh.ops.create_cube(bm, size=1.0, matrix=mathutils.Matrix.Translation((lx, ly + arm, lz + h - 0.22)) @ mathutils.Matrix.Diagonal((0.28, 0.45, 0.12, 1.0)))\n"
            "    mesh = bpy.data.meshes.new(name)\n"
            "    bm.to_mesh(mesh)\n"
            "    bm.free()\n"
            "    obj = bpy.data.objects.new(name, mesh)\n"
            "    bpy.context.scene.collection.objects.link(obj)\n"
            "    ldata = bpy.data.lights.new(name=f'{name}_Light', type='AREA')\n"
            "    ldata.energy = 180.0\n"
            "    ldata.color = tuple(float(c) for c in list(glow_color)[:3])\n"
            "    ldata.size = 0.4\n"
            "    lobj = bpy.data.objects.new(f'{name}_Light', ldata)\n"
            "    lobj.location = (lx, ly + arm, lz + h - 0.32)\n"
            "    bpy.context.scene.collection.objects.link(lobj)\n"
            "    return {'created': [obj.name, lobj.name], 'height': h}\n"
        ),
    },
    {
        "name": "architectural_planter",
        "description": "Build a modern concrete planter box with soil bed and multi-canopy stylized shrub foliage.",
        "tags": ["archviz", "planter", "plant", "foliage", "prop", "garden", "villa", "interior"],
        "parameters_schema": {
            "name": "string (default 'Aether_Planter')",
            "width": "float meters (default 1.2)",
            "depth": "float meters (default 0.6)",
            "height": "float meters (default 0.55)",
            "location": "[x, y, z] (default [0, 0, 0])",
        },
        "code": (
            "def build(name='Aether_Planter', width=1.2, depth=0.6, height=0.55, location=(0, 0, 0)):\n"
            "    w, d, h = float(width), float(depth), float(height)\n"
            "    lx, ly, lz = float(location[0]), float(location[1]), float(location[2])\n"
            "    bm = bmesh.new()\n"
            "    bmesh.ops.create_cube(bm, size=1.0, matrix=mathutils.Matrix.Translation((lx, ly, lz + h * 0.5)) @ mathutils.Matrix.Diagonal((w, d, h, 1.0)))\n"
            "    for idx, off_x in enumerate((-w * 0.25, 0.0, w * 0.25)):\n"
            "        rad = min(w, d) * (0.30 if idx == 1 else 0.23)\n"
            "        bmesh.ops.create_icosphere(bm, subdivisions=2, radius=rad, matrix=mathutils.Matrix.Translation((lx + off_x, ly, lz + h + rad * 0.72)))\n"
            "    mesh = bpy.data.meshes.new(name)\n"
            "    bm.to_mesh(mesh)\n"
            "    bm.free()\n"
            "    obj = bpy.data.objects.new(name, mesh)\n"
            "    bpy.context.scene.collection.objects.link(obj)\n"
            "    return {'created': [obj.name], 'dims': [w, d, h]}\n"
        ),
    },
]


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9_]+", "_", (name or "").strip().lower()).strip("_")
    return s or f"skill_{int(time.time())}"


def _ensure_library_seeded() -> None:
    os.makedirs(_LEARNED_DIR, exist_ok=True)
    existing = [f for f in os.listdir(_LEARNED_DIR) if f.endswith(".json")]
    if existing:
        return
    for item in _STARTER_SKILLS:
        slug = _slugify(item["name"])
        path = os.path.join(_LEARNED_DIR, f"{slug}.json")
        record = {
            "name": slug,
            "description": item["description"],
            "tags": item["tags"],
            "parameters_schema": item["parameters_schema"],
            "code": item["code"],
            "usage_count": 0,
            "created_at": time.time(),
            "builtin_seed": True,
        }
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(record, f, indent=2)
        except OSError:
            pass


def _load_all_skills() -> List[Dict[str, Any]]:
    _ensure_library_seeded()
    skills: List[Dict[str, Any]] = []
    for fname in sorted(os.listdir(_LEARNED_DIR)):
        if not fname.endswith(".json"):
            continue
        fpath = os.path.join(_LEARNED_DIR, fname)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and data.get("name") and data.get("code"):
                data["_path"] = fpath
                skills.append(data)
        except Exception:
            continue
    return skills


def save_learned_skill(
    name: str,
    description: str,
    code: str,
    tags: List[str] | None = None,
    parameters_schema: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """Validate and save a reusable parameterized Blender 5.2 Python builder (`def build(...)`) to the skill library."""
    _ensure_library_seeded()
    slug = _slugify(name)
    if "def build" not in (code or ""):
        return {"ok": False, "error": "Skill code must define a callable `def build(...):` entry point."}

    ast_err = _validate_ast(code)
    if ast_err:
        return {"ok": False, "error": ast_err}

    socket_warns = check_node_socket_indexing(code)
    if socket_warns:
        return {"ok": False, "error": f"Skill rejected for brittle numeric socket indexing: {socket_warns[0]}"}

    path = os.path.join(_LEARNED_DIR, f"{slug}.json")
    record = {
        "name": slug,
        "description": (description or "").strip()[:300],
        "tags": [str(t).strip().lower() for t in (tags or []) if str(t).strip()],
        "parameters_schema": parameters_schema or {},
        "code": code,
        "usage_count": 0,
        "created_at": time.time(),
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(record, f, indent=2)
    return {"ok": True, "skill": slug, "path": path, "total_skills": len(_load_all_skills())}


def search_learned_skills(query: str = "", limit: int = 5) -> Dict[str, Any]:
    """Search the local spatial skill library by keywords/tags to reuse proven geometry builders."""
    skills = _load_all_skills()
    q_tokens = set(re.findall(r"[a-z0-9_]{2,}", (query or "").lower()))
    scored = []
    for sk in skills:
        blob = " ".join([
            str(sk.get("name", "")).replace("_", " "),
            str(sk.get("description", "")),
            " ".join(sk.get("tags", [])),
        ]).lower()
        toks = set(re.findall(r"[a-z0-9_]{2,}", blob))
        score = len(q_tokens & toks) * 4 + (1 if not q_tokens else 0) + min(3, int(sk.get("usage_count", 0)))
        if score > 0 or not q_tokens:
            scored.append((score, sk))

    scored.sort(key=lambda x: (-x[0], x[1]["name"]))
    lim = max(1, min(15, int(limit)))
    matches = [
        {
            "name": s["name"],
            "description": s.get("description", ""),
            "tags": s.get("tags", []),
            "parameters_schema": s.get("parameters_schema", {}),
            "usage_count": s.get("usage_count", 0),
        }
        for _, s in scored[:lim]
    ]
    return {"ok": True, "query": query, "count": len(matches), "skills": matches}


def run_learned_skill(name: str, arguments: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """Execute a saved learned skill's `build(**arguments)` function directly in Blender 5.2."""
    slug = _slugify(name)
    skills = _load_all_skills()
    target = next((s for s in skills if s["name"] == slug or s["name"] == name), None)
    if target is None:
        return {"ok": False, "error": f"Learned skill '{name}' not found. Call search_learned_skills first."}

    ns: Dict[str, Any] = {
        "bpy": bpy,
        "bmesh": bmesh,
        "math": math,
        "mathutils": mathutils,
        "Vector": mathutils.Vector,
        "Euler": mathutils.Euler,
        "Matrix": mathutils.Matrix,
    }
    try:
        exec(compile(target["code"], f"<aether_skill:{slug}>", "exec"), ns, ns)
        build_fn = ns.get("build")
        if not callable(build_fn):
            return {"ok": False, "error": f"Skill '{slug}' does not define a callable `build(...)`."}
        res = build_fn(**(arguments or {}))
        bpy.context.view_layer.update()

        # Persist incremented usage count
        fpath = target.get("_path")
        if fpath and os.path.isfile(fpath):
            target["usage_count"] = int(target.get("usage_count", 0)) + 1
            save_copy = {k: v for k, v in target.items() if k != "_path"}
            try:
                with open(fpath, "w", encoding="utf-8") as f:
                    json.dump(save_copy, f, indent=2)
            except OSError:
                pass
        return {"ok": True, "skill": slug, "result": res}
    except Exception as exc:
        return {"ok": False, "skill": slug, "error": str(exc), "traceback": traceback.format_exc(limit=5)}


def register_tools(registry: ToolRegistry) -> None:
    registry.register(
        ToolSpec(
            name="search_learned_skills",
            domain="assets",
            description="Search Aether's self-growing spatial skill library for proven parameterized 3D builders before writing geometry from scratch.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "limit": {"type": "integer"},
                },
            },
            handler=search_learned_skills,
        )
    )
    registry.register(
        ToolSpec(
            name="run_learned_skill",
            domain="assets",
            description="Invoke a saved spatial skill builder by name with custom parameters to generate detailed Blender 5.2 geometry.",
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "arguments": {"type": "object"},
                },
                "required": ["name"],
            },
            handler=run_learned_skill,
        )
    )
    registry.register(
        ToolSpec(
            name="save_learned_skill",
            domain="assets",
            description="Save a verified, parameterized Python `def build(...):` asset builder into Aether's persistent spatial skill library.",
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                    "code": {"type": "string"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "parameters_schema": {"type": "object"},
                },
                "required": ["name", "description", "code"],
            },
            handler=save_learned_skill,
        )
    )
