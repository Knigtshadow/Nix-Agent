"""Optional bridge to the existing Nix-Agent-2 ADK engine (set NIX_LEGACY_PATH to the folder that contains adk_engine/).
Wraps proven modules as tools so the new core can use them without rewriting: decompose_video and the Ektifa-aware creative QA gate."""
from __future__ import annotations
import importlib, json, os, sys
from pathlib import Path
from .tools import Tool, ToolError

S = "string"


def legacy_root() -> Path | None:
    p = os.environ.get("NIX_LEGACY_PATH")
    if p and (Path(p) / "adk_engine").is_dir():
        return Path(p)
    auto = Path(__file__).resolve().parents[1]
    if (auto / "adk_engine").is_dir():
        return auto
    return None


def _load(name: str):
    root = legacy_root()
    if not root:
        raise ToolError("legacy engine not configured (set NIX_LEGACY_PATH)")
    for sub in (root, root / "adk_engine"):
        if str(sub) not in sys.path:
            sys.path.insert(0, str(sub))
    try:
        return importlib.import_module("adk_engine." + name)
    except Exception as e:
        raise ToolError(f"could not import legacy module {name}: {type(e).__name__}: {e}")


def _decompose(a, ctx):
    m = _load("visual_learning_engine"); src = ctx.path(a["path"]); out = ctx.path(a.get("out_dir", "decomp"))
    d = m.decompose_video(src, out, num_keyframes=int(a.get("keyframes", 9))).to_dict()
    keep = {k: d[k] for k in list(d)[:14]}
    return json.dumps(keep, indent=1, default=str)[:6000]


def _qa(a, ctx):
    m = _load("creative_qa_gate"); plan = json.loads(ctx.path(a["plan"]).read_text("utf-8"))
    res = m.run_qa_loop(plan, preset=a.get("preset") or None)
    passed, history = res[0], res[1]
    ctx.path(a["plan"]).write_text(json.dumps(plan, indent=2), "utf-8")
    return f"passed={passed}\n" + json.dumps(history, default=str)[:3000]


LEGACY_TOOLS = [
    Tool("LegacyDecomposeVideo", "Use the legacy Visual Learning Engine: shot boundaries, keyframes, contact sheet and Visual DNA for a video.", {"type": "object", "properties": {"path": {"type": S, "description": "video"}, "out_dir": {"type": S, "description": "work dir"}, "keyframes": {"type": "integer", "description": "keyframes"}}, "required": ["path"]}, _decompose, "write", False),
    Tool("LegacyCreativeQA", "Run the legacy Creative QA gate (presets: standard, ektifa) on a plan JSON, auto-fixing it in place.", {"type": "object", "properties": {"plan": {"type": S, "description": "plan .json"}, "preset": {"type": S, "description": "standard | ektifa"}}, "required": ["plan"]}, _qa, "write", False),
]
