"""The folder a chat works in.

A project is a folder on this computer that the user picked in the system's own folder dialog.
While one of its chats runs, that folder is the workspace: relative paths, commands, searches and
the file panel all use it. Chats without a project keep the app's default workspace.
"""
from __future__ import annotations

import contextlib
import contextvars
import os
import subprocess
import sys
import threading
from pathlib import Path

_current: contextvars.ContextVar[Path | None] = contextvars.ContextVar("orion_project_folder", default=None)
_picked: set[str] = set()
_dialog = threading.Lock()

# Own process: a window toolkit must not run inside the server's threads.
_DIALOG = """
import sys, tkinter
from tkinter import filedialog
root = tkinter.Tk(); root.withdraw(); root.attributes('-topmost', True); root.update()
sys.stdout.reconfigure(encoding='utf-8')
print(filedialog.askdirectory(parent=root, title='Choose a project folder', initialdir=sys.argv[1] or None, mustexist=False), end='')
"""


def current(default: Path) -> Path:
    return _current.get() or default


@contextlib.contextmanager
def using(folder: Path | None):
    """Run the block with this folder as the workspace; None means the default one."""
    token = _current.set(folder)
    try:
        yield
    finally:
        _current.reset(token)


def check(raw: str) -> Path:
    """The folder, resolved, or ValueError when it cannot be a project."""
    text = str(raw or "").strip()
    if not text or text.replace("/", "\\").startswith("\\\\") or not Path(text).is_absolute():
        raise ValueError("Choose a folder on this computer")
    folder = Path(text).resolve()
    if not folder.is_dir():
        raise ValueError(f"Folder not found: {folder}")
    if folder == Path(folder.anchor):
        raise ValueError("A whole drive cannot be a project. Choose a folder inside it.")
    home = Path.home().resolve()
    if folder == home or folder in home.parents:
        raise ValueError("Your whole user folder cannot be a project. Choose a folder inside it.")
    for name in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData"):
        system = os.environ.get(name)
        if system and folder.is_relative_to(Path(system).resolve()):
            raise ValueError("That folder belongs to Windows or to installed programs")
    for private in (home / ".ssh", home / ".claude", home / ".gemini", home / "AppData"):
        if folder.is_relative_to(private):
            raise ValueError("That folder holds private app data")
    return folder


def pick(start: str = "") -> str:
    """Open the system's folder dialog; '' when the user cancels."""
    if not _dialog.acquire(blocking=False):
        raise ValueError("The folder window is already open")
    try:
        exe = Path(sys.executable)
        if exe.name.lower() == "python.exe" and (exe.parent / "pythonw.exe").is_file():
            exe = exe.parent / "pythonw.exe"
        done = subprocess.run([str(exe), "-c", _DIALOG, start if Path(start or "?").is_dir() else ""],
                              capture_output=True, text=True, encoding="utf-8", timeout=600)
        if done.returncode:
            raise ValueError("The folder window could not be opened")
        if not done.stdout.strip():
            return ""
        folder = str(check(done.stdout.strip()))
        _picked.add(os.path.normcase(folder))
        return folder
    except subprocess.TimeoutExpired:
        return ""
    finally:
        _dialog.release()


def was_picked(folder: Path) -> bool:
    """Only the user's own choice in the dialog can open a new folder to the agent."""
    return os.path.normcase(str(folder)) in _picked


def missing(rows: list[dict], name: str) -> str:
    """Why this project cannot be worked in, or "". Another folder must never quietly take its place."""
    row = next((r for r in rows if str(r.get("name") or "").lower() == name.lower()), None)
    if not name:
        return ""
    if row is None:
        return f"There is no project called “{name}” here. Create it, or choose another project."
    if str(row.get("path") or ".").strip() not in ("", ".") and of_project(rows, name) is None:
        return f"The folder of “{name}” cannot be used: {row['path']}"
    return ""


def of_project(rows: list[dict], name: str) -> Path | None:
    """The folder of the project with this name; None when it has none or it is gone."""
    for row in rows:
        if name and str(row.get("name") or "").lower() == name.lower():
            if str(row.get("path") or ".").strip() in ("", "."):
                return None
            try:
                return check(row["path"])
            except (ValueError, OSError):
                return None
    return None
