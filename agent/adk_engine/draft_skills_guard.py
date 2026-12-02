"""Human-in-the-loop Draft Skills Manager for Nix-Agent-2.

Prevents skill poisoning: self-authored skills are saved under learned/ with
status: draft and excluded from production matching until explicitly promoted.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

_WORD_RE = re.compile(r"[a-z0-9]{2,}")


def _tokens(text: str) -> set[str]:
    return set(_WORD_RE.findall((text or "").lower()))


@dataclass
class SkillRecord:
    name: str
    description: str = ""
    when_to_use: str = ""
    tags: List[str] = field(default_factory=list)
    status: str = "active"
    body: str = ""
    path: str = ""

    def to_public(self) -> Dict[str, object]:
        return {
            "name": self.name,
            "description": self.description,
            "when_to_use": self.when_to_use,
            "tags": list(self.tags),
            "status": self.status,
        }


def parse_skill_md(text: str, path: str = "") -> SkillRecord:
    meta: Dict[str, str] = {}
    body = text
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            for line in parts[1].strip().splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    key = k.strip()
                    meta[key] = v.split("#")[0].strip() if key == "status" else v.strip()
            body = parts[2].strip()
    raw_tags = meta.get("tags", "").strip("[]")
    tags = [t.strip().strip("'\"") for t in raw_tags.split(",") if t.strip()]
    name = meta.get("name") or Path(path).stem
    return SkillRecord(
        name=name,
        description=meta.get("description", ""),
        when_to_use=meta.get("when_to_use", ""),
        tags=tags,
        status=meta.get("status", "active"),
        body=body,
        path=path,
    )


class DraftSkillsManager:
    """Weighted skill discovery, draft isolation, and explicit promotion."""

    def __init__(self, skills_dir: str | Path) -> None:
        self.dir = Path(skills_dir)
        self.skills: Dict[str, SkillRecord] = {}
        self.discover()

    def discover(self) -> None:
        self.skills = {}
        if not self.dir.exists():
            return
        for p in sorted(self.dir.rglob("*.md")):
            if p.is_symlink():
                continue
            rec = parse_skill_md(p.read_text("utf-8", errors="replace"), str(p))
            self.skills[rec.name] = rec

    def match(
        self,
        goal: str,
        *,
        top_k: int = 3,
        include_drafts: bool = False,
        stats: Optional[Dict[str, Dict[str, int]]] = None,
    ) -> List[Tuple[float, SkillRecord]]:
        g = _tokens(goal)
        scored: List[Tuple[float, SkillRecord]] = []
        for s in self.skills.values():
            if s.status == "draft" and not include_drafts:
                continue
            score: float = (
                3 * len(g & _tokens(s.name))
                + 2 * len(g & _tokens(" ".join(s.tags)))
                + 2 * len(g & _tokens(s.when_to_use))
                + 1 * len(g & _tokens(s.description))
            )
            if score and stats and s.name in stats and stats[s.name].get("uses", 0) >= 3:
                uses = stats[s.name]["uses"]
                wins = stats[s.name].get("wins", 0)
                score *= 0.75 + 0.5 * (wins / uses)
            if score > 0:
                scored.append((round(score, 3), s))
        scored.sort(key=lambda pair: (-pair[0], pair[1].name))
        return scored[:top_k]

    def save_draft(self, name: str, description: str, tags: List[str], body: str) -> SkillRecord:
        safe = re.sub(r"[^a-z0-9-]+", "-", (name or "").lower()).strip("-")[:60] or f"skill-{int(time.time())}"
        p = self.dir / "learned" / f"{safe}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        content = (
            f"---\nname: {safe}\ntags: [{', '.join(tags)}]\n"
            f"when_to_use: {description}\ndescription: {description}\nstatus: draft\n---\n{body.strip()}\n"
        )
        p.write_text(content, encoding="utf-8")
        rec = parse_skill_md(content, str(p))
        self.skills[rec.name] = rec
        return rec

    def promote(self, name: str) -> bool:
        rec = self.skills.get(name)
        if not rec or not rec.path or rec.status != "draft":
            return False
        p = Path(rec.path)
        updated = p.read_text("utf-8").replace("status: draft", "status: active", 1)
        p.write_text(updated, encoding="utf-8")
        rec.status = "active"
        return True
