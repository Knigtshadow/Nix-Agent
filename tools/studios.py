"""Which specialist studio a request needs, its brief, and its MCP server. Shared by both engines."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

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


def brief(message: str) -> str:
    names = wanted(message)
    parts = [read(name) for name in names]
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
