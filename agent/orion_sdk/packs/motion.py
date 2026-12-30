"""Motion-graphics tools: the model writes a JSON scene; these tools validate, preview and render it."""
from __future__ import annotations
import json
from ..tools import Tool, ToolError
from . import motion_engine as me

S = "string"


def _load(a, ctx):
    p = ctx.path(a["scene"])
    if not p.is_file():
        raise ToolError(f"no such scene file: {a['scene']}")
    try:
        return me.validate(json.loads(p.read_text("utf-8")))
    except (ValueError, json.JSONDecodeError) as e:
        raise ToolError(f"invalid scene: {e}")


def _render(a, ctx):
    scene = _load(a, ctx); out = ctx.path(a.get("out", "motion.mp4")); out.parent.mkdir(parents=True, exist_ok=True)
    scale = None
    if a.get("scale"):
        try:
            w, h = (int(x) for x in a["scale"].lower().split("x")); scale = (w, h)
        except ValueError:
            raise ToolError("scale must look like 1080x1920")
    try:
        r = me.render_mp4(scene, str(out), scale)
    except RuntimeError as e:
        raise ToolError(str(e))
    return f"rendered {out.name}: {r['frames']} frames, {r['seconds']}s @ {r['fps']}fps, {r['size'][0]}x{r['size'][1]}"


def _frame(a, ctx):
    scene = _load(a, ctx); t = float(a.get("t", 0)); out = ctx.path(a.get("out", "frame.png"))
    me.write_png(str(out), me.render_frame(scene, max(0.0, min(t, scene["duration"]))))
    return f"wrote {out.name} (t={t}s)"


def _check(a, ctx):
    s = _load(a, ctx)
    return f"scene OK: {s['width']}x{s['height']} {s['fps']}fps {s['duration']}s, {len(s['layers'])} layers"


MOTION_TOOLS = [
    Tool("MotionCheck", "Validate a motion scene JSON file (size, layers, keyframes, easings).", {"type": "object", "properties": {"scene": {"type": S, "description": "path to scene .json"}}, "required": ["scene"]}, _check),
    Tool("MotionFrame", "Render one still frame (PNG) of a scene at time t to inspect your design before rendering video.", {"type": "object", "properties": {"scene": {"type": S, "description": "scene .json"}, "t": {"type": "number", "description": "seconds"}, "out": {"type": S, "description": "output .png"}}, "required": ["scene"]}, _frame, "write", False),
    Tool("MotionRender", "Render a motion scene JSON to an H.264 mp4. Optional scale like 1080x1920 to upscale.", {"type": "object", "properties": {"scene": {"type": S, "description": "scene .json"}, "out": {"type": S, "description": "output .mp4"}, "scale": {"type": S, "description": "e.g. 1080x1920"}}, "required": ["scene"]}, _render, "write", False),
]
