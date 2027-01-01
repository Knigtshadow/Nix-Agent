"""Parser for model output blocks (compatible with the v3.1 <orion_file>/<orion_edit> convention)."""
from __future__ import annotations
import re

FILE_RE = re.compile(r'<orion_file\s+path="([^"]+)"\s*>\n?(.*?)</orion_file>', re.S)
EDIT_RE = re.compile(r'<orion_edit\s+path="([^"]+)"\s*>\s*<search>\n?(.*?)</search>\s*<replace>\n?(.*?)</replace>\s*</orion_edit>', re.S)
NOTE_RE = re.compile(r"<orion_note>(.*?)</orion_note>", re.S)
FENCE_RE = re.compile(r"^```[\w+-]*\n(.*?)\n?```\s*$", re.S)


def _unfence(s: str) -> str:
    m = FENCE_RE.match(s.strip("\n"))
    return (m.group(1) + "\n") if m else s


def parse(text: str) -> dict:
    files, seen = [], {}
    for path, body in FILE_RE.findall(text):
        seen[path.strip()] = _unfence(body)              # latest block wins on duplicate paths
    files = list(seen.items())
    edits = [(p.strip(), s.rstrip("\n"), r.rstrip("\n")) for p, s, r in EDIT_RE.findall(text)]
    notes = [n.strip() for n in NOTE_RE.findall(text)]
    return {"files": files, "edits": edits, "notes": notes}


def apply(blocks: dict, tools) -> list[str]:
    changed = []
    for path, body in blocks["files"]:
        tools.write_file(path, body); changed.append(path)
    for path, old, new in blocks["edits"]:
        tools.patch(path, old, new)
        if path not in changed:
            changed.append(path)
    return changed
