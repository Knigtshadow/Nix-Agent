"""Progressive-Disclosure Skills & Workspace Rules Engine for Task Agent pro.

Replicates Gemini's skill routing and workspace rule loading 100% offline:
- Discovers `AGENTS.md` and `.orion/rules/*.md`
- Scans `.orion/skills/*/SKILL.md` and `skills/*/SKILL.md` (parses YAML frontmatter)
- Matches relevant skills to a task goal by lexical overlap without any LLM call
- Loads full `SKILL.md` instructions only when matched (progressive disclosure)
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _unquote_yaml(val: str) -> str:
    v = val.strip()
    if len(v) >= 2 and v[0] in ('"', "'") and v[-1] == v[0]:
        q = v[0]
        inner = v[1:-1]
        if q not in inner.replace(f"\\{q}", ""):
            return inner
    return v


def _split_csv_respecting_quotes(raw: str) -> List[str]:
    parts: List[str] = []
    buf: List[str] = []
    quote: str = ""
    i = 0
    while i < len(raw):
        ch = raw[i]
        if quote:
            if ch == "\\" and i + 1 < len(raw) and raw[i + 1] == quote:
                buf.append(raw[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = ""
            buf.append(ch)
        else:
            if ch in ('"', "'"):
                quote = ch
                buf.append(ch)
            elif ch == ",":
                parts.append("".join(buf))
                buf = []
            else:
                buf.append(ch)
        i += 1
    parts.append("".join(buf))
    return parts


def _parse_tags(raw: str) -> List[str]:
    v = (raw or "").strip()
    if not v:
        return []
    if v.startswith("[") and v.endswith("]"):
        v = v[1:-1].strip()
    seen: set[str] = set()
    tags: List[str] = []
    for part in _split_csv_respecting_quotes(v):
        tag = _unquote_yaml(part).strip()
        if not tag:
            continue
        low = tag.lower()
        if low in seen:
            continue
        seen.add(low)
        tags.append(tag)
    return tags


def _parse_frontmatter(text: str) -> Tuple[Dict[str, str], str]:
    cleaned = (text or "").lstrip("\ufeff")
    if not re.match(r"^---[ \t]*\r?\n", cleaned):
        return {}, cleaned
    lines = cleaned.splitlines()
    close_idx = -1
    for i in range(1, len(lines)):
        if re.match(r"^---[ \t]*$", lines[i]):
            close_idx = i
            break
    if close_idx == -1:
        return {}, cleaned
    fm_lines = lines[1:close_idx]
    for fl in fm_lines:
        stripped = fl.strip()
        if not stripped or stripped.startswith("#") or fl[0] in (" ", "\t"):
            continue
        if not re.match(r"^[A-Za-z0-9_-]+\s*:", fl):
            return {}, cleaned
    meta: Dict[str, str] = {}
    cur_key: str = ""
    cur_mode: str = ""
    block_buf: List[str] = []
    for fl in fm_lines:
        stripped = fl.strip()
        if not stripped or (stripped.startswith("#") and not cur_key):
            continue
        if cur_key and (fl.startswith(" ") or fl.startswith("\t")):
            if cur_mode == "list" and stripped.startswith("- "):
                block_buf.append(stripped[2:].strip())
                meta[cur_key] = ", ".join(block_buf)
            elif cur_mode == "block":
                block_buf.append(stripped)
                meta[cur_key] = " ".join(block_buf).strip()
            continue
        cur_key = ""
        cur_mode = ""
        block_buf = []
        if ":" in fl:
            k, v = fl.split(":", 1)
            key = k.strip().lower()
            val = v.strip()
            if val in (">", "|", ">-", "|-"):
                cur_key = key
                cur_mode = "block"
                block_buf = []
                meta[key] = ""
            elif val == "":
                cur_key = key
                cur_mode = "list"
                block_buf = []
                meta[key] = ""
            else:
                meta[key] = _unquote_yaml(val)
    body = "\n".join(lines[close_idx + 1 :]).strip()
    return meta, body


class SkillsEngine:
    """Offline progressive-disclosure skill & workspace rule loader."""

    def __init__(self, workspace: str | Path) -> None:
        self.workspace = Path(workspace).resolve()

    def _is_within_workspace(self, path: Path) -> bool:
        try:
            return path.resolve().is_relative_to(self.workspace)
        except (OSError, ValueError, RuntimeError):
            return False

    def load_rules(self) -> Dict[str, Any]:
        rules: List[Dict[str, str]] = []
        agents_md = self.workspace / "AGENTS.md"
        if agents_md.is_file() and self._is_within_workspace(agents_md):
            try:
                rules.append({
                    "source": "AGENTS.md",
                    "preview": agents_md.read_text(encoding="utf-8", errors="replace")[:2000],
                })
            except OSError:
                pass
        rules_dir = self.workspace / ".orion" / "rules"
        if rules_dir.is_dir() and self._is_within_workspace(rules_dir):
            for rf in sorted(rules_dir.glob("*.md")):
                if not self._is_within_workspace(rf):
                    continue
                try:
                    txt = rf.read_text(encoding="utf-8", errors="replace").strip()
                    if txt:
                        rules.append({"source": str(rf.relative_to(self.workspace)), "preview": txt[:1500]})
                except OSError:
                    continue
        return {"count": len(rules), "rules": rules}

    def discover_skills(self) -> List[Dict[str, Any]]:
        roots = [self.workspace / ".orion" / "skills", self.workspace / "skills"]
        seen = set()
        found: List[Dict[str, Any]] = []
        for root in roots:
            if not root.is_dir() or not self._is_within_workspace(root):
                continue
            for smd in sorted(root.glob("*/SKILL.md")):
                if not self._is_within_workspace(smd):
                    continue
                try:
                    raw = smd.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                meta, _ = _parse_frontmatter(raw)
                name = (meta.get("name") or "").strip() or smd.parent.name
                if name in seen:
                    continue
                seen.add(name)
                found.append({
                    "name": name,
                    "description": (meta.get("description") or "").strip() or "Workspace skill",
                    "path": str(smd.relative_to(self.workspace)).replace("\\", "/"),
                    "tags": _parse_tags(meta.get("tags") or ""),
                    "when_to_use": (meta.get("when_to_use") or "").strip(),
                })
        return found

    def get_skill(self, name: str) -> Optional[Dict[str, Any]]:
        """Retrieve full skill metadata and full body instructions by exact or case-insensitive name."""
        target = (name or "").strip()
        if not target:
            return None
        skills = self.discover_skills()
        matched: Optional[Dict[str, Any]] = None
        for s in skills:
            if s["name"] == target:
                matched = s
                break
        if matched is None:
            target_low = target.lower()
            for s in skills:
                if s["name"].lower() == target_low:
                    matched = s
                    break
        if matched is None:
            return None
        p = self.workspace / matched["path"]
        if not self._is_within_workspace(p):
            return None
        try:
            raw = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        meta, body = _parse_frontmatter(raw)
        return {**matched, "body": body, "instructions": body, "frontmatter": meta}

    def match_skills(self, goal: str, top_k: int = 3) -> List[Dict[str, Any]]:
        k = int(top_k)
        if k <= 0:
            return []
        tokens = set(re.findall(r"[a-z0-9_]{3,}", (goal or "").lower()))
        if not tokens:
            return []
        scored: List[Tuple[int, Dict[str, Any]]] = []
        for s in self.discover_skills():
            name_text = s["name"].lower()
            tags_text = " ".join(s.get("tags") or []).lower()
            when_text = (s.get("when_to_use") or "").lower()
            desc_text = s["description"].lower()
            score = 0
            for t in tokens:
                if t in name_text:
                    score += 3
                if t in tags_text:
                    score += 2
                if t in when_text:
                    score += 2
                if t in desc_text:
                    score += 1
            if score > 0:
                scored.append((score, s))
        scored.sort(key=lambda x: (-x[0], x[1]["name"].lower(), x[1]["name"]))
        loaded: List[Dict[str, Any]] = []
        for score, s in scored[:k]:
            p = self.workspace / s["path"]
            if not self._is_within_workspace(p):
                continue
            body = ""
            try:
                _, body = _parse_frontmatter(p.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                pass
            loaded.append({**s, "score": score, "instructions_preview": body[:1200]})
        return loaded
