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

SKILLS = Path(__file__).resolve().parent.parent / ".orion" / "skills"

_WORDS = {
    "video_craft": re.compile(
        r"\b(videos?|reels?|promos?|ads?|adverts?|commercials?|cartoons?|animat\w+|explainers?|storyboards?|motion[- ]?graphics?)\b"
        r"|فيديو|ريلز|اعلان|إعلان|كرتون|موشن|ستوري ?بورد", re.IGNORECASE),
    "reel_studio": re.compile(
        r"\b(after ?effects|reels?|tiktok|shorts video|promo video|kinetic typography|lower third)\b"
        r"|ريلز|ريل\b|افتر ?افكت|أفتر ?إفكت", re.IGNORECASE),
    "motion_studio": re.compile(
        r"\b(blender|3d|motion[- ]?graphics?|animat\w+|render\w*|cinematic|storyboard|movie|film|title sequence)\b"
        r"|بلندر|موشن|انيميشن|أنيميشن|ثلاثي[ة]? ال[أا]بعاد|فيلم", re.IGNORECASE),
}


def read(name: str) -> str:
    try:
        text = (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
        return text.replace("{ORION}", SKILLS.parents[1].as_posix())   # tools are run from the user's folder
    except OSError:
        return ""


def wanted(message: str) -> list[str]:
    return [name for name, words in _WORDS.items() if words.search(message or "")]


def after_effects_folder() -> Path | None:
    """The newest installed "Support Files" folder, wherever Adobe apps were put."""
    if custom := os.environ.get("ORION_AE_SUPPORT_FILES"):
        return Path(custom)
    found: list[Path] = []
    for drive in "CDEF":
        for parent in ("Program Files/Adobe", "Adobe Apps", "Adobe"):
            found += Path(f"{drive}:/{parent}").glob("Adobe After Effects */Support Files")
    return max(found, key=lambda p: p.parent.name, default=None)


_VIDEO = re.compile(r"\b(video|videos|reels?|clips?|footage|timeline|trim|subtitles?|captions?|montage|movie|film)\b|فيديو|ريلز?|فيلم", re.IGNORECASE)

_REVERSE = re.compile(
    r"reverse[- ]?engineer|\b(recreate|rebuild|remake|replicate)\b.{0,40}\b(video|reel|clip|edit|ad|animation)\b"
    r"|\b(like|copy|match|analy[sz]e|break ?down)\b.{0,40}\b(video|reel|clip)\b|\S\.(mp4|mov|webm|mkv)\b",
    re.IGNORECASE)

_NAMES_AE = re.compile(r"after ?effects|\bAE\b|\.aep\b|افتر ?افكت|أفتر ?إفكت", re.IGNORECASE)
_NAMES_BLENDER = re.compile(r"blender|\.blend\b|بلندر", re.IGNORECASE)
_CUT = re.compile(r"cut editor|timeline\.json|\b(trim|subtitles?|captions?|footage|clips?|montage)\b", re.IGNORECASE)

_IMAGE = re.compile(r"\b(images?|photos?|pictures?|poster|thumbnail|banner|flyer)\b|صورة|بوستر", re.IGNORECASE)

PICTURE = """## Image studio
The user has a layered image editor beside this chat. It shows image/project.json in your working folder and reloads when you change it, so design by writing that file (keep fields you are not changing).
Format: {"version":1,"width":1080,"height":1080,"background":"#ffffff","layers":[layer]} — later layers draw on top.
layer: {"id","type":"text"|"rect"|"image","x","y","width","height","rotation","opacity","color","radius","text","size","src","brightness","contrast","saturation","blur"}
x,y are the layer's centre, 0-1 of the canvas. width/height are fractions of the canvas (an image keeps its own shape from width). size and radius are pixels; rotation is degrees. color is #rrggbb. "src" is an image path relative to the working folder.
The user exports a PNG with the editor's Export button."""

EDITOR = """## Video studio
The user has a video editor beside this chat. It shows the file video/timeline.json in your working folder and reloads when you change it, so edit the video by reading and writing that file (keep fields you are not changing).
Format: {"version":1,"width":1920,"height":1080,"fps":30,"tracks":{"video":[clip],"titles":[title],"audio":[sound]}}
clip: {"id","src","start","in","out","speed","volume","brightness","contrast","saturation","fadeIn","fadeOut"}
title: {"id","text","start","duration","x","y","size","color"}   sound: {"id","src","start","in","out","volume"}
Times are seconds. "start" is the place on the timeline; "in"/"out" trim the source (for an image, in=0 and out=seconds shown). "src" is a media file path relative to the working folder. x and y are 0-1, color is #rrggbb, brightness/contrast/saturation/speed/volume use 1 as unchanged.
The user exports with the editor's Export button; you cannot render."""


def _direction(message: str) -> str:
    """The trained motion brain's suggestion for a new video. A broken brain never stops a chat."""
    try:
        import motion_brain

        return motion_brain.advise(message)
    except Exception:  # noqa: BLE001
        return ""


def brief(message: str) -> str:
    import omni_tools

    names = wanted(message)
    here = project_folder.current(Path("."))
    # a short "proceed" says nothing about video, but the studio's folder does
    omni = bool(names or _VIDEO.search(message or "") or "Omni Studio" in (message or "") or (here / "omni").is_dir())
    if omni:   # one place to build in: other programs' instructions only when the user names them, or the agent works there unseen
        named = {"reel_studio": _NAMES_AE, "motion_studio": _NAMES_BLENDER}
        names = [name for name in names if name not in named or named[name].search(message or "")]
    parts = [read(name) for name in names]
    if _REVERSE.search(message or ""):
        parts.append(read("reverse_video"))
    if _CUT.search(message or "") or not omni and (here / "video" / "timeline.json").is_file():
        parts.append(EDITOR)
    video = _VIDEO.search(message or "")
    if (_IMAGE.search(message or "") and not video) or (
            project_folder.current(Path(".")) / "image" / "project.json").is_file():
        parts.append(PICTURE)
    if "reel_studio" in names:
        import ae_knowledge  # saved lessons and the installed tool list

        parts.append(ae_knowledge.knowledge(Path(__file__).resolve().parent.parent, after_effects_folder()))
    if (names or video) and not _REVERSE.search(message or "") and not _CUT.search(message or ""):
        parts.append(_direction(message))
    if omni:
        parts.append(omni_tools.BRIEF)   # last, so nothing before it wins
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
