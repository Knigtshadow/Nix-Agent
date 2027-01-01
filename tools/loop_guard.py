"""Stops a run that is going round in circles and asks the user which way to go.

Every engine reports its tool calls and text through one stream, so one guard covers them all.
"""
from __future__ import annotations

import json
import os
import re
from collections import deque
from pathlib import Path

try:
    import project_folder
except ImportError:
    from tools import project_folder

WINDOW = 20      # recent finished calls that are compared
REPEATS = 4      # this many identical calls, or identical errors, inside the window
BUDGET = int(os.environ.get("ORION_MAX_TOOL_CALLS") or 300)   # calls in one reply before checking in

# what differs each time although nothing new is said: names of saved pictures, ids, times taken, a count of looks
_ALWAYS_NEW = re.compile(r"blob-\d+-\w+|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f-]{20,}\b|\b(?=\w*\d)[0-9a-f]{12,}\b|\b\d{10,}\b|"
                         r"\b\d+(?:\.\d+)? ?(?:ms|milliseconds|seconds elapsed)\b|\(look \d+ at", re.IGNORECASE)
_WORKING = re.compile(r"\d+ of \d+ done, working")   # Blender is still drawing: waiting is right
_STOPPED = "ORION STOP: "   # video_gates: the film's own tests saw no progress

_POLLING = re.compile(r"status|wait|poll|read_terminal|manage_task|sleep|board", re.IGNORECASE)

GROUND_RULES = """## Ground rules (always)
- Never invent. No made-up facts, numbers, prices, quotes, reviews, client names, approvals, file contents or results. If it did not come from the user, a file you read or a command you ran, leave it out or label it a placeholder.
- Look before you claim. Read a file or picture before describing it. Say something works only after you ran it and saw it work.
- Say "I don't know" or "I did not check" when that is the truth.
- Do not loop. If the same step fails twice, or you are repeating yourself without progress, stop, say what you tried and what happened, and ask the user which way to go."""


class LoopGuard:
    def __init__(self) -> None:
        self.pending: dict = {}      # call id -> (name, args)
        self.finished: set = set()
        self.recent: deque = deque(maxlen=WINDOW)   # (same-call key, same-error key)
        self.text = ""
        self.unchecked = 0
        self.tripped = False

    def see(self, kind: str, data: dict) -> str | None:
        """Feed one stream event. Returns the message for the user the moment the run should stop."""
        if self.tripped or not isinstance(data, dict):
            return None
        reason = None
        if kind == "tool":
            call = data.get("id")
            self.pending[call] = (str(data.get("name") or ""), _text(data.get("args")))
            if data.get("status") in ("done", "error"):   # one event that carries the result
                reason = self._finish(call, data.get("ok", data.get("status") == "done"), data.get("output"))
        elif kind == "tool_result":
            reason = self._finish(data.get("id"), data.get("ok", True), data.get("output"))
        elif kind == "delta":
            reason = self._repeating_text(str(data.get("text") or ""))
        if not reason:
            return None
        self.tripped = True
        if reason.startswith("READY: "):   # not a circle: the work is done and the model did not notice
            return f"\n\n**The film is ready:** {reason[7:]}"
        return (f"\n\n**I stopped because I was going round in circles:** {reason} "
                "Tell me how you want to go on: try a different approach, skip this step, "
                "or give me the detail I am missing.")

    def _finish(self, call, ok, output) -> str | None:
        if call in self.finished or call not in self.pending:
            return None
        self.finished.add(call)
        name, args = self.pending[call]
        if len(self.finished) > BUDGET:
            return f"this reply has used {BUDGET} tool calls without finishing."
        if "studio_" in name and _text(output).startswith(_STOPPED):
            return _text(output)[len(_STOPPED):].partition("\n")[0][:500]
        if _POLLING.search(name):    # checking on long work is expected to repeat
            return None
        unchanged = "studio_look" in name and _text(output).startswith("NOTHING CHANGED") and not _WORKING.search(_text(output))
        if unchanged:
            args = ""   # the same picture, however the look was asked for
        result = _ALWAYS_NEW.sub("_", _text(output)[:4000])[:2000]
        same = (name, args, result, _files(args))
        error = (name, result) if ok is False else None
        self.recent.append((same, error))
        if sum(s == same for s, _ in self.recent) >= REPEATS:
            if unchanged:
                return f"the same unchanged film was looked at {REPEATS} times more."
            return f"`{name}` ran {REPEATS} times with the same input and the same result."
        if error and sum(e == error for _, e in self.recent) >= REPEATS:
            return f"`{name}` failed {REPEATS} times with the same error: {result[:200]}"
        return None

    def _repeating_text(self, piece: str) -> str | None:
        self.text = (self.text + piece)[-4000:]
        self.unchecked += len(piece)
        if self.unchecked < 400:
            return None
        self.unchecked = 0
        chunk = self.text[-160:]
        if len(chunk) == 160 and chunk.strip(" -=|_*#.\n") and self.text.count(chunk) >= 5:
            return "my answer kept repeating the same text."
        return None


def _files(args: str) -> tuple:
    """When the files a call names were last changed. Looking again at a picture that was redrawn is work, not a loop."""
    try:
        values = json.loads(args)
    except ValueError:
        return ()
    out = []
    for value in values.values() if isinstance(values, dict) else ():
        if isinstance(value, str) and 0 < len(value) < 400 and "\n" not in value:
            try:
                path = project_folder.current(Path.cwd()) / value
                if path.is_file():
                    out.append(path.stat().st_mtime_ns)
            except (OSError, ValueError):
                pass
    return tuple(out)


def _text(value) -> str:
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, sort_keys=True, default=str)
    except (TypeError, ValueError):
        return str(value)
