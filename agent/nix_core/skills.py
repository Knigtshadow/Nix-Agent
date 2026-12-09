"""Skill discovery, weighted matching and self-authored (draft) skills.

A skill is a Markdown file with a small frontmatter header:
---
name: reel-hooks
tags: [reel, hook, viral]
when_to_use: short vertical videos that must stop the scroll
description: One-line summary
status: active          # learned skills are written as 'draft' until a human promotes them
---
<body: rules, checklists, examples injected into the agent prompt>
"""
from __future__ import annotations
import re, time
from dataclasses import dataclass, field
from pathlib import Path

_WORD = re.compile(r"[a-z0-9]{2,}")


def _toks(s: str) -> set[str]:
    return set(_WORD.findall(s.lower()))


@dataclass
class Skill:
    name: str
    description: str = ""
    when_to_use: str = ""
    tags: list[str] = field(default_factory=list)
    status: str = "active"
    body: str = ""
    path: str = ""

    def public(self) -> dict:
        return {"name": self.name, "description": self.description, "tags": self.tags,
                "status": self.status, "when_to_use": self.when_to_use}


def parse_skill(text: str, path: str = "") -> Skill:
    meta, body = {}, text
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            for line in parts[1].strip().splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip()] = v.split("#")[0].strip() if k.strip() == "status" else v.strip()
            body = parts[2].strip()
    tags = meta.get("tags", "")
    tags = [t.strip().strip("'\"") for t in tags.strip("[]").split(",") if t.strip()]
    name = meta.get("name") or Path(path).stem
    return Skill(name, meta.get("description", ""), meta.get("when_to_use", ""), tags,
                 meta.get("status", "active"), body, path)


class SkillsEngine:
    def __init__(self, directory: str | Path):
        self.dir = Path(directory)
        self.skills: dict[str, Skill] = {}
        self.discover()

    def discover(self):
        self.skills = {}
        if not self.dir.exists():
            return
        for p in sorted(self.dir.rglob("*.md")):
            if p.is_symlink():
                continue
            s = parse_skill(p.read_text("utf-8", errors="replace"), str(p))
            self.skills[s.name] = s

    def get(self, name):
        return self.skills.get(name)

    def match(self, goal: str, top_k=3, include_drafts=False, stats: dict | None = None):
        """Weighted scoring: name 3x, tags 2x, when_to_use 2x, description 1x (+ small win-rate boost)."""
        g = _toks(goal)
        out = []
        for s in self.skills.values():
            if s.status == "draft" and not include_drafts:
                continue
            score = (3 * len(g & _toks(s.name)) + 2 * len(g & _toks(" ".join(s.tags)))
                     + 2 * len(g & _toks(s.when_to_use)) + len(g & _toks(s.description)))
            if score and stats and s.name in stats and stats[s.name]["uses"] >= 3:
                score *= 0.75 + 0.5 * stats[s.name]["wins"] / stats[s.name]["uses"]
            if score:
                out.append((score, s))
        out.sort(key=lambda t: (-t[0], t[1].name))
        return out[:top_k]

    def draft(self, name: str, description: str, tags: list[str], body: str) -> Skill:
        """Persist a self-authored skill as DRAFT. It is ignored by match() until promoted."""
        safe = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")[:60] or f"skill-{int(time.time())}"
        p = self.dir / "learned" / f"{safe}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        text = (f"---\nname: {safe}\ntags: [{', '.join(tags)}]\nwhen_to_use: {description}\n"
                f"description: {description}\nstatus: draft\n---\n{body}\n")
        p.write_text(text, "utf-8")
        s = parse_skill(text, str(p)); self.skills[s.name] = s
        return s

    def promote(self, name: str) -> bool:
        s = self.skills.get(name)
        if not s or not s.path:
            return False
        p = Path(s.path); p.write_text(p.read_text("utf-8").replace("status: draft", "status: active", 1), "utf-8")
        s.status = "active"
        return True
