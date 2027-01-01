"""What "@" and "/" call in the chat: plugins, skills, rules and connected tool servers.

catalog() lists them for the menu under the message box; expand() turns the ones a
message names into instructions for the agent. Skill texts stay on disk until opened.
"""
from __future__ import annotations

import json
import re
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ICON_TYPES = {".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp"}
_ICON_LIMIT = 2_000_000
_lock = threading.Lock()
_cache: dict = {"at": 0.0, "plugins": []}

_SWARM = (
    "The user wants a swarm on this. Split the work into 2 to 4 parts that do not depend on each other. "
    "For parts that only read, search or compare, call swarm_start with one clear brief per worker, then swarm_board "
    "to wait for them and read their reports. For parts that write files or run commands, start coder subagents in "
    "parallel with the Task tool, because swarm workers cannot write. Then join the results, check them, and say who did what."
)


def _engine():
    if str(ROOT) not in sys.path:
        sys.path.append(str(ROOT))
    from agent.plugins_engine import get_plugins_engine

    return get_plugins_engine()


def _json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _head(path: Path) -> dict:
    """name and description from the top of a SKILL.md, folded lines included."""
    try:
        with path.open(encoding="utf-8", errors="replace") as f:
            text = f.read(4000)
    except OSError:
        return {}
    block = re.match(r"\s*---\s*\n(.*?)\n---", text, re.S)
    found = {}
    for key in ("name", "description"):
        m = re.search(rf"^{key}:[ \t]*(.*(?:\n[ \t]+.*)*)", block.group(1) if block else "", re.M)
        if m:
            found[key] = " ".join(re.sub(r"^[>|][+-]?\s", "", m.group(1).strip() + " ").split()).strip("'\"")
    return found


def plugins(fresh: bool = False) -> list[dict]:
    """Plugins that are switched on, with their skills. Kept for a minute: it reads a few hundred files."""
    with _lock:
        if not fresh and time.time() - _cache["at"] < 60:
            return _cache["plugins"]
        out = []
        for p in _engine().list_all().get("plugins") or []:
            if not p.get("enabled", True):
                continue
            folder = Path(p["path"])
            meta = _json(folder / "plugin.json")
            skills = []
            for md in sorted((folder / "skills").glob("*/SKILL.md")):
                head = _head(md)
                skills.append({"name": f"{p['slug']}:{md.parent.name}", "description": head.get("description", ""), "path": str(md)})
            servers = set()
            for name in ("mcp_config.json", "mcp.json"):
                servers |= set(_json(folder / name).get("mcpServers") or {})
            out.append({
                "slug": p["slug"], "id": p["id"], "name": str(meta.get("displayName") or p["name"]), "folder": folder,
                "description": p.get("description") or "", "logo": str(meta.get("logo") or meta.get("icon") or ""),
                "skills": skills, "servers": sorted(servers), "source": p.get("source"),
            })
        _cache.update(at=time.time(), plugins=out)
        return out


def _useful(p: dict) -> bool:
    return bool(p["skills"] or p["servers"] or p["slug"] == "swarm")  # swarm's instructions live here, in _SWARM


def _logo(p: dict) -> str:
    """Where the page finds the plugin's icon: its own file, or Google's public logo server."""
    if p["logo"].startswith("https://www.gstatic.com/"):
        return p["logo"]
    return f"/api/mentions/icon?id={p['slug']}" if icon_file(p["slug"], [p]) else ""


def icon_file(slug: str, items: list[dict] | None = None) -> Path | None:
    """The logo a listed plugin names in its manifest, never a file outside its folder."""
    for p in plugins() if items is None else items:
        if p["slug"] != slug or not p["logo"] or "://" in p["logo"]:
            continue
        root = p["folder"].resolve()
        path = (root / p["logo"]).resolve()
        if root in path.parents and path.suffix.lower() in ICON_TYPES and path.is_file() and path.stat().st_size < _ICON_LIMIT:
            return path
    return None


def catalog() -> dict:
    data = _engine().list_all()
    import agent_skills
    from agent.agent_engine import SLASH_MODES

    names = [s for s in agent_skills.enabled_skills() if ":" not in str(s.get("name"))]
    listed = [p for p in plugins() if _useful(p)]
    commands = [{"name": c.lstrip("/"), "hint": m["label"], "kind": "command"} for c, m in SLASH_MODES.items()]
    taken = {c["name"] for c in commands}
    commands += [{"name": s["name"], "hint": s.get("description") or "", "kind": "skill"} for s in names if s["name"].lower() not in taken]
    commands += [{"name": s["name"], "hint": s["description"], "kind": "skill", "plugin": p["slug"]} for p in listed for s in p["skills"]]
    return {
        "plugins": sorted(({"slug": p["slug"], "id": p["id"], "name": p["name"], "description": p["description"], "logo": _logo(p),
                            "skills": len(p["skills"]), "servers": len(p["servers"])} for p in listed),
                          key=lambda p: (p["slug"] != "swarm", p["name"].lower())),
        "commands": commands,
        "rules": [{"id": r["id"], "name": r.get("name") or r["id"]} for r in data.get("rules") or []],
        "servers": [{"id": s["id"], "name": s.get("name") or s["id"], "description": s.get("description") or ""}
                    for s in data.get("mcp_servers") or [] if s.get("enabled", True)],
    }


def _named(text: str, name: str) -> bool:
    return bool(re.search(rf"(?<![\w@./]){re.escape('@' + name)}(?![\w-])", text, re.I))


def _plugin_brief(p: dict) -> str:
    lines = [f"[Plugin called by the user: {p['name']}] {p['description']}".strip()]
    if p["slug"] == "swarm":
        lines.append(_SWARM)
    if p["skills"]:
        lines.append("Use it for this request. Open the skill that fits with use_skill, then follow it:")
        lines += [f"- {s['name']}: {s['description'][:160]}" for s in p["skills"][:30]]
        if len(p["skills"]) > 30:
            lines.append(f"- and {len(p['skills']) - 30} more: search them with find_skill")
    if p["servers"] or (p["folder"] / "auth.json").is_file():
        lines.append("Its live connection and sign-in belong to Antigravity. For steps that need them, call ask_antigravity and "
                     f"name the {p['name']} plugin. If that tool is not available, say so. Never invent the result.")
    return "\n".join(lines)


def expand(message: str, items: list | None = None) -> str:
    """Instructions for everything the message calls, or '' when it calls nothing."""
    text = str(message or "")
    if "@" not in text and not text.startswith("/") and not items:
        return ""
    parts = []
    longest_first = sorted((p for p in plugins() if _useful(p)), key=lambda p: -len(p["name"]))
    rest = text
    for p in longest_first:
        hits = [n for n in (p["name"], p["slug"]) if _named(rest, n)]
        if hits:
            parts.append(_plugin_brief(p))
            for n in hits:  # "@Gemini API" must not also call a plugin named "Gemini"
                rest = re.sub(re.escape("@" + n), " ", rest, flags=re.I)
    m = re.match(r"/([\w:.-]+)", text)
    if m and ":" in m.group(1):
        import agent_skills

        body = agent_skills.read(m.group(1))
        if not body.startswith("tool error"):
            parts.append(f"[Skill called by the user: {m.group(1)}] Follow it for this request.\n{body}")
    for item in (items or [])[:8]:
        if not isinstance(item, dict):
            continue
        kind, wanted = item.get("kind"), str(item.get("id") or "")
        if kind == "rule":
            for r in _engine().list_rules():
                if r["id"] == wanted:
                    body = str(r.get("content") or "")
                    if not body and r.get("path"):
                        try:
                            body = Path(r["path"]).read_text(encoding="utf-8", errors="replace")
                        except OSError:
                            body = ""
                    parts.append(f"[Rule the user pointed to: {wanted}] Follow it strictly.\n{body[:6000]}")
        elif kind == "server":
            parts.append(f"[Tool server the user pointed to: {wanted}] Prefer its tools for this request.")
    return "\n\n".join(parts)
