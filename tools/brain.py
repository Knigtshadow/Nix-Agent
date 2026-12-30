"""The agent's brain folder: craft notes it reads for each kind of work, and lessons it saves.

    .orion/brain/*.md           notes written by people
    .orion/brain/lessons/*.md   what the agent learned, one file per kind of work

A missing or unreadable brain never stops a chat: every read just returns less.
"""
from __future__ import annotations

import datetime
import os
import re
from pathlib import Path

_DEFAULT = Path(__file__).resolve().parent.parent / ".orion" / "brain"
CORE = "reading-a-request"
NOTES = {
    "code": ("web-and-code",),
    "web": ("web-and-code",),
    "app": ("web-and-code",),
    "audio": ("film-pipeline",),
    "files": (),
    "video": ("film-pipeline", "cinematography"),
    "motion": ("motion-graphics",),
    "three_d": ("animation-3d",),
    "image": ("cinematography",),
    "design": ("motion-graphics",),
    "research": (),
    "chat": (),
}
_SECRET = re.compile(r"(password|passwd|api[_ -]?key|secret|token)\s*[:=]|\b(sk|ghp|AIza)[-_A-Za-z0-9]{16,}", re.I)


def folder() -> Path:
    return Path(os.environ.get("ORION_BRAIN_DIR") or _DEFAULT)


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return ""


def note_files(kind: str) -> list[str]:
    """Paths (relative to the project) a helper with the folder open should read."""
    names = NOTES.get(kind, ())
    return [f".orion/brain/{name}.md" for name in names if (folder() / f"{name}.md").is_file()]


def for_kind(kind: str, limit: int = 4000) -> str:
    """The notes for one kind of work, newest lessons included."""
    parts = [_read(folder() / f"{name}.md") for name in (CORE, *NOTES.get(kind, ()))]
    lessons = _read(folder() / "lessons" / f"{kind}.md")
    if lessons:
        parts.append("# Lessons learned here\n" + "\n".join(lessons.splitlines()[-12:]))
    return "\n\n".join(p for p in parts if p)[:limit]


def search(query: str, limit: int = 3000) -> str:
    words = [w for w in re.findall(r"\w+", (query or "").lower()) if len(w) > 2]
    hits = []
    for path in sorted(folder().rglob("*.md")) if folder().is_dir() else []:
        for block in re.split(r"\n(?=#|- )", _read(path)):
            score = sum(word in block.lower() for word in words)
            if score:
                hits.append((score, path.stem, block.strip()))
    hits.sort(key=lambda hit: -hit[0])
    return "\n\n".join(f"[{name}] {block}" for _, name, block in hits[:8])[:limit] or "Nothing in the brain about that."


def learn(kind: str, lesson: str) -> str:
    """Keep one short lesson for next time."""
    lesson = " ".join((lesson or "").split())[:500]
    if kind not in NOTES:
        return f"Unknown kind. Use one of: {', '.join(NOTES)}."
    if len(lesson) < 12:
        return "Say what was learned in a full sentence."
    if _SECRET.search(lesson):
        return "Not saved: that looks like it holds a password or key."
    path = folder() / "lessons" / f"{kind}.md"
    old = _read(path)
    if lesson.lower() in old.lower():
        return "Already known."
    path.parent.mkdir(parents=True, exist_ok=True)
    line = f"- {datetime.date.today().isoformat()}: {lesson}"
    path.write_text((old + "\n" if old else "") + line + "\n", encoding="utf-8")
    return "Learned."
