"""Keep the agent's context small: clip long tool output and say when to compact.

The full text of anything clipped is kept in <app>/.cache/outputs (swept after
48 hours), so the agent can read the part it needs.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

LIMIT = 12000          # characters of one tool result the model is given
HEAD, TAIL = 8000, 3000
COMPACT_AT = 60000     # characters of stored history, about 15k tokens

_saved: dict[str, int] = {}


def reset() -> None:
    _saved.clear()


def saved(cid: str) -> int:
    """Estimated tokens kept out of this conversation (4 characters per token)."""
    return _saved.get(cid, 0)


def note(cid: str, chars: int) -> None:
    _saved[cid] = _saved.get(cid, 0) + max(0, chars) // 4


def clip(text: str, cid: str, tool: str, root: Path) -> str:
    if len(text) <= LIMIT:
        return text
    folder = Path(root) / ".cache" / "outputs"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{tool}-{hashlib.sha1(text.encode('utf-8', 'replace')).hexdigest()[:10]}.txt"
    (folder / name).write_text(text, encoding="utf-8", errors="replace")
    out = (f"{text[:HEAD]}\n\n[... {len(text) - HEAD - TAIL} characters left out to save context. "
           f"Full text: .cache/outputs/{name} (read_file with start/end) ...]\n\n{text[-TAIL:]}")
    note(cid, len(text) - len(out))
    return out


def needs_compaction(messages: list[tuple[str, str]]) -> bool:
    """messages: (role, content) in order. The latest two are always kept."""
    return len(messages) > 2 and sum(len(c or "") for _, c in messages) >= COMPACT_AT
