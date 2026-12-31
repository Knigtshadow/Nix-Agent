"""Lets the agent find and open the skills that Orion lists (workspace and installed plugins).

Only a short shortlist goes into the prompt; the full SKILL.md is read on demand,
so a large skill library costs almost no tokens until one is used.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAX_CHARS = 14000
_STOP = set(
    "the a an and or to of in on for with is are be it this that my me i you your please can could how what "
    "make build create use using need want add fix run get new app file files code".split()
)


def enabled_skills() -> list[dict]:
    """Skills the user has not switched off on the Plugins page."""
    if str(ROOT) not in sys.path:
        sys.path.append(str(ROOT))
    try:
        from agent.plugins_engine import get_plugins_engine

        items = get_plugins_engine().list_all().get("skills") or []
    except Exception:  # noqa: BLE001 - a broken plugin folder must not stop a chat
        return []
    found = [s for s in items if s.get("enabled", True) and s.get("path")]
    try:  # the skills inside installed plugins, named "plugin:skill"
        import mentions

        found += [s for p in mentions.plugins() for s in p["skills"]]
    except Exception:  # noqa: BLE001
        pass
    return found


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", str(text).lower()) if len(w) > 2 and w not in _STOP}


def search(query: str, limit: int = 8, skills: list[dict] | None = None) -> list[dict]:
    wanted = _words(query)
    scored = []
    for s in enabled_skills() if skills is None else skills:
        name = _words(str(s.get("name", "")).replace("_", " ").replace("-", " ").replace(":", " "))
        score = 3 * len(wanted & name) + len(wanted & _words(s.get("description", "")))
        if score >= 2:
            scored.append((-score, str(s.get("name")), s))
    return [s for _, _, s in sorted(scored, key=lambda t: t[:2])[:limit]]


def _line(s: dict) -> str:
    text = " ".join(str(s.get("description") or "").split())
    return f"- {s.get('name')}: {text[:150]}"


def shortlist(message: str, skills: list[dict] | None = None) -> str:
    """The prompt block: how to use skills, plus the few that look relevant."""
    items = enabled_skills() if skills is None else skills
    if not items:
        return ""
    found = search(message, 6, items)
    text = (
        f"[Skills] {len(items)} skills are installed. A skill is a written procedure for one kind of task. "
        "Before doing a task one covers, call mcp__orion__use_skill with its name and follow it. "
        "If none below fits, call mcp__orion__find_skill with a few keywords."
    )
    if found:
        text += "\nLikely relevant now:\n" + "\n".join(map(_line, found))
    return text


def find(query: str) -> str:
    found = search(query, 12)
    return "\n".join(map(_line, found)) or "No installed skill matches those words."


def read(name: str, skills: list[dict] | None = None) -> str:
    """Return one skill's instructions. Only paths the plugins engine listed are opened."""
    wanted = str(name or "").strip().lower()
    items = enabled_skills() if skills is None else skills
    for s in items:
        if wanted in (str(s.get("name", "")).lower(), str(s.get("id", "")).lower(), str(s.get("slug", "")).lower()):
            path = Path(s["path"])
            if path.is_dir():
                path = path / "SKILL.md"
            try:
                body = path.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                return f"tool error: could not read skill {name}: {exc}"
            more = "\n\n[skill text cut here]" if len(body) > MAX_CHARS else ""
            return f"Skill folder: {path.parent}\n\n{body[:MAX_CHARS]}{more}"
    return f"tool error: no enabled skill named '{name}'. Use find_skill to search. Carry on without it if none fits."
