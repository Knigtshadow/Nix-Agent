"""Keep the agent's context small: clip long tool output and say when to compact.

The full text of anything clipped is kept in <app>/.cache/outputs (swept after
48 hours), so the agent can read the part it needs.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

LIMIT = 12000          # characters of one tool result the model is given
HEAD, TAIL = 8000, 3000
CHARS_PER_TOKEN = 4    # an estimate; no tokenizer is shipped
CONTEXT_TOKENS = int(os.environ.get("ORION_CONTEXT_TOKENS", "100000"))  # most we send a model
WINDOW_SHARE = 0.6     # of a model's window; the rest is for tool schemas and the reply
HISTORY_SHARE = 0.6    # of the budget; stored history past this is summarized
KEEP_RECENT = 8        # latest messages the first trimming passes leave alone
_MARK = "\n…[compacted in-turn]"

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


def needs_compaction(messages: list[tuple[str, str]], budget: int | None = None) -> bool:
    """messages: (role, content) in order. The latest two are always kept."""
    tokens = sum(len(c or "") for _, c in messages) // CHARS_PER_TOKEN
    return len(messages) > 2 and tokens >= int((budget or CONTEXT_TOKENS) * HISTORY_SHARE)


WORDS_HEAD, WORDS_END = "## What the user asked, in their own words", "## Summary of the work"
LATER = "\n\nLater wishes and files written, oldest first:"
FIRST_WORDS, LATER_WORDS, ALL_LATER = 4000, 700, 6000   # characters of the first request, of one later message, of all later ones


def user_words(rows) -> str:
    """What a summary must never lose: the first request whole, every later wish, and the files written. It goes in front of the summary.
    rows: messages with role, content and tool_calls, oldest first. The same part of an earlier compaction is carried on."""
    first, later = "", []
    for r in rows:
        text = str(r["content"] or "").strip()
        if r["role"] == "assistant" and text.startswith("[Compacted Context]") and WORDS_HEAD in text:
            first, _, old = text.split(WORDS_HEAD, 1)[1].split(WORDS_END, 1)[0].strip().partition(LATER)
            later = old.strip().removeprefix("- ").split("\n- ") if old.strip() else []
        elif r["role"] == "user" and text:
            short = " ".join(text.split())[:LATER_WORDS]
            if not first:
                first = text[:FIRST_WORDS] + (" …" if len(text) > FIRST_WORDS else "")
            elif text[:FIRST_WORDS] != first and short not in later:
                later.append(short)
        elif r["role"] == "assistant" and r["tool_calls"]:
            try:
                calls = [c.get("function") or {} for c in json.loads(r["tool_calls"])]
                for call in calls:
                    made = json.loads(call.get("arguments") or "{}")
                    path = made.get("path") or made.get("file_path")
                    if path and "write" in str(call.get("name")).lower() and (line := f"[file written] {path}"[:300]) not in later:
                        later.append(line)
            except (ValueError, TypeError, AttributeError):
                continue
    while later and sum(map(len, later)) > ALL_LATER:
        later.pop(0)   # the newest wishes count most; the first request always stays
    return f"{WORDS_HEAD}\n{first}" + (LATER + "".join(f"\n- {x}" for x in later) if later else "") + f"\n\n{WORDS_END}\n" if first else ""


def context_budget(window: int = 0) -> int:
    """Tokens of messages to send a model with this context window (0: unknown)."""
    return min(CONTEXT_TOKENS, int(window * WINDOW_SHARE)) if window > 0 else CONTEXT_TOKENS


def model_budget(model: str, models: list | None, local_window: int) -> int:
    """The budget for one model: the window its provider reports, else the local server's."""
    window = next((int(m.get("context_length") or 0) for m in models or [] if m.get("id") == model), 0)
    if not window and model.startswith(("local:", "custom-openai/")):
        window = local_window
    return context_budget(window)


def estimate_tokens(messages: list[dict]) -> int:
    chars = 0
    for m in messages:
        for part in (m.get("content"), m.get("tool_calls")):
            if part:
                chars += len(part if isinstance(part, str) else json.dumps(part, default=str))
    return chars // CHARS_PER_TOKEN


def _tool_results(message: dict) -> list[dict]:
    """The dicts in a message whose "content" is a tool result (OpenAI or Anthropic shape)."""
    if message.get("role") == "tool":
        return [message]
    content = message.get("content")
    if not isinstance(content, list):
        return []
    return [b for b in content if isinstance(b, dict) and b.get("type") == "tool_result"]


def compact_in_turn(messages: list[dict], budget: int) -> int:
    """Shorten old tool results, oldest first, once a run no longer fits the budget.

    Changes the messages in place and returns the estimated tokens removed.
    """
    before = estimate_tokens(messages)
    if before <= budget:
        return 0
    total = before
    target = int(budget * 0.8)  # leave room, so the next turns do not trim again
    older = max(0, len(messages) - KEEP_RECENT)
    # the results of the latest tool calls have not been read yet
    unread = max((i for i, m in enumerate(messages) if m.get("role") == "assistant"), default=len(messages))
    for end, limit, goal in ((older, 2000, target), (older, 600, target), (unread, 2000, budget)):
        for m in messages[:end]:
            for result in _tool_results(m):
                text = result.get("content")
                if total <= goal or not isinstance(text, str) or len(text) <= limit + 100:
                    continue
                result["content"] = text[:limit] + _MARK
                total -= (len(text) - len(result["content"])) // CHARS_PER_TOKEN
    return before - estimate_tokens(messages)
