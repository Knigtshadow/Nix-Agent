"""Helper agents for the lead model: Antigravity CLI and the Gemini desktop app.

Delegating reading, research and first drafts moves those tokens onto the helpers'
quotas. Each reply is short, and each conversation has a call limit.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_CALLS = int(os.environ.get("ORION_HELPER_CALLS", "6"))
MAX_REPLY = 4000
ANTIGRAVITY_MODEL = os.environ.get("ORION_HELPER_MODEL", "gemini-4-neon-low")
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_BRIEF = "You are a helper for another agent. Answer directly, under 300 words, no preamble.\n\n"
# headless plan mode cannot approve shell commands: one attempt ends the reply empty
_NO_SHELL = ("Never run shell commands and never call MCP tools. Use only your built-in file viewing and "
             "search tools.\n\n")

_calls: dict[str, int] = {}
_calls_lock = threading.Lock()
_gemini_lock = threading.Lock()  # one window and one clipboard


def _count(cid: str) -> None:
    with _calls_lock:
        if _calls.get(cid, 0) >= MAX_CALLS:
            raise RuntimeError(f"helper limit reached ({MAX_CALLS} calls); finish the work yourself")
        _calls[cid] = _calls.get(cid, 0) + 1


def _trim(text: str) -> str:
    text = text.strip()
    return text if len(text) <= MAX_REPLY else text[:MAX_REPLY] + "\n[reply cut]"


def antigravity_command(binary: str, prompt: str, model: str = "") -> list[str]:
    # plan mode: the helper can read and think but not change anything
    return [binary, "--model", model or ANTIGRAVITY_MODEL, "--mode", "plan",
            "--print-timeout", "180s", f"--print={_BRIEF}{_NO_SHELL}{prompt}"]


def ask_antigravity(prompt: str, cid: str = "", workspace: str | None = None, model: str = "") -> str:
    sys.path.insert(0, str(ROOT / "agent"))
    from antigravity_exact_engine import AntigravityExactEngine

    binary = AntigravityExactEngine.discover_binary()
    if not binary:
        raise RuntimeError("the Antigravity CLI is not installed")
    if not prompt.strip():
        raise ValueError("prompt is empty")
    _count(cid)
    done = subprocess.run(
        antigravity_command(binary, prompt[:6000], model), cwd=workspace or str(ROOT), stdin=subprocess.DEVNULL,
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=200,
        creationflags=_NO_WINDOW,
    )
    if done.returncode or not done.stdout.strip():
        raise RuntimeError((done.stderr or done.stdout or "no reply from Antigravity").strip()[-600:])
    return _trim(done.stdout)


def _gemini_app_dir() -> Path:
    return Path(os.environ.get("ORION_GEMINI_APP_MCP") or ROOT.parent / "gemini-app-mcp")


def gemini_command(app: Path, folder: str) -> list[str]:
    python = app / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return [str(python), str(ROOT / "tools" / "gemini_task.py"), str(app), folder]


def gemini_reply(prompt: str, workspace: str | None = None, *, new_images: bool = False,
                 timeout: float = 300.0, status=None, cancelled=None) -> str:
    """Send `prompt` to a new Gemini app Task (Neon) behind the other windows; return the whole answer.

    The background driver keeps Gemini's window see-through and hands focus back, so it never
    comes to the front. Read-only unless `new_images`, which allows new image files only.
    Afterwards Gemini is back on the model and conversation the user had open.
    """
    if not prompt.strip():
        raise ValueError("prompt is empty")
    rule = ("Work in the attached folder. You may create new image files in the one output folder named "
            "below. Do not change, move or delete any existing file.\n\n" if new_images else
            "Work in the attached folder. Read what you need, but do not create, change or delete any file "
            "and do not run anything that changes it.\n\n")
    sys.path.insert(0, str(ROOT / "agent"))
    import gemini_app_driver

    with _gemini_lock:
        for event in gemini_app_driver.stream_reply(rule + prompt, mode="Neon", task=True,
                                                    folder=workspace or str(ROOT), timeout=timeout,
                                                    cancelled=cancelled, restore=True, tool="image" if new_images else ""):
            if event.get("type") == "done" and event.get("text"):
                return str(event["text"]).strip()
            if event.get("type") == "status":
                print(event.get("text", ""), file=sys.stderr, flush=True)   # includes "waiting for permission"
                if status:
                    status(str(event.get("text") or ""))
            if event.get("type") in ("error", "stopped"):
                raise RuntimeError(str(event.get("text") or "Gemini stopped"))
    raise RuntimeError("no reply from Gemini")


def ask_gemini(prompt: str, cid: str = "", workspace: str | None = None) -> str:
    """A short answer for the lead agent: counted per chat and cut to length."""
    if not prompt.strip():
        raise ValueError("prompt is empty")
    _count(cid)
    return _trim(gemini_reply(_BRIEF + prompt[:6000], workspace))
