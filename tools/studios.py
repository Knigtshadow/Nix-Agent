"""Which specialist studio a request needs, its brief, and its MCP server. Shared by both engines."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

try:
    import project_folder
except ImportError:  # imported as tools.studios
    from tools import project_folder

SKILLS = Path(__file__).resolve().parent.parent / ".nix" / "skills"

_WORDS = {
    "reel_studio": re.compile(
        r"\b(after ?effects|reels?|tiktok|shorts video|promo video|kinetic typography|lower third)\b"
        r"|ريلز|ريل\b|افتر ?افكت|أفتر ?إفكت", re.IGNORECASE),
    "motion_studio": re.compile(
        r"\b(blender|3d|motion[- ]?graphics?|animat\w+|render\w*|cinematic|storyboard|movie|film|title sequence)\b"
        r"|بلندر|موشن|انيميشن|أنيميشن|ثلاثي[ة]? ال[أا]بعاد|فيلم", re.IGNORECASE),
}


def read(name: str) -> str:
    try:
        return (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
    except OSError:
        return ""


def wanted(message: str) -> list[str]:
    return [name for name, words in _WORDS.items() if words.search(message or "")]


def after_effects_folder() -> Path | None:
    """The newest installed "Support Files" folder, wherever Adobe apps were put."""
    if custom := os.environ.get("NIX_AE_SUPPORT_FILES"):
        return Path(custom)
    found: list[Path] = []
    for drive in "CDEF":
        for parent in ("Program Files/Adobe", "Adobe Apps", "Adobe"):
            found += Path(f"{drive}:/{parent}").glob("Adobe After Effects */Support Files")
    return max(found, key=lambda p: p.parent.name, default=None)


_VIDEO = re.compile(r"\b(video|videos|reels?|clips?|footage|timeline|trim|subtitles?|captions?|montage|movie|film)\b|فيديو|ريلز?|فيلم", re.IGNORECASE)

EDITOR = """## Video studio
The user has a video editor beside this chat. It shows the file video/timeline.json in your working folder and reloads when you change it, so edit the video by reading and writing that file (keep fields you are not changing).
Format: {"version":1,"width":1920,"height":1080,"fps":30,"tracks":{"video":[clip],"titles":[title],"audio":[sound]}}
clip: {"id","src","start","in","out","speed","volume","brightness","contrast","saturation","fadeIn","fadeOut"}
title: {"id","text","start","duration","x","y","size","color"}   sound: {"id","src","start","in","out","volume"}
Times are seconds. "start" is the place on the timeline; "in"/"out" trim the source (for an image, in=0 and out=seconds shown). "src" is a media file path relative to the working folder. x and y are 0-1, color is #rrggbb, brightness/contrast/saturation/speed/volume use 1 as unchanged.
The user exports with the editor's Export button; you cannot render."""


def brief(message: str) -> str:
    names = wanted(message)
    parts = [read(name) for name in names]
    if _VIDEO.search(message or "") or (project_folder.current(Path(".")) / "video" / "timeline.json").is_file():
        parts.append(EDITOR)
    if "reel_studio" in names:
        import ae_knowledge  # saved lessons and the installed tool list

        parts.append(ae_knowledge.knowledge(Path(__file__).resolve().parent.parent, after_effects_folder()))
    return "\n\n".join(filter(None, parts))


def after_effects_server() -> dict | None:
    """The After Effects MCP server the user already set up for Antigravity."""
    for path in ("~/.gemini/config/mcp_config.json", "~/.gemini/antigravity/mcp_config.json"):
        try:
            data = json.loads(Path(os.path.expanduser(path)).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        entry = (data.get("mcpServers") or {}).get("after-effects-bridge")
        if entry and entry.get("command") and not entry.get("disabled"):
            return {"type": "stdio", "command": entry["command"], "args": entry.get("args", []),
                    "env": entry.get("env", {})}
    return None
