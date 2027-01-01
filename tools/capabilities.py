"""What Orion can use: find an app already on this PC, offer to install a missing one, tidy its cache.

Only the packages listed here can be installed, and server.py asks the user before every install.
"""
from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import cache_home

ROOT = Path(__file__).resolve().parent.parent
DRIVES = ("C:/", "D:/", "E:/")
_QUIET = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,40}")


def _winget(package, exe, *places):
    return {"winget": package, "exe": exe, "places": places}


def _pip(package, module):
    return {"pip": package, "module": module}


def _paid(exe, *places):
    return {"exe": exe, "places": places}


CATALOG = {
    "ffmpeg": _winget("Gyan.FFmpeg", "ffmpeg"),
    "blender": _winget("BlenderFoundation.Blender", "blender", "Program Files/Blender Foundation/*/blender.exe"),
    "git": _winget("Git.Git", "git"),
    "node": _winget("OpenJS.NodeJS.LTS", "node"),
    "python": _winget("Python.Python.3.12", "python"),
    "inkscape": _winget("Inkscape.Inkscape", "inkscape", "Program Files/Inkscape/bin/inkscape.exe"),
    "gimp": _winget("GIMP.GIMP", "gimp", "Program Files/GIMP*/bin/gimp*.exe"),
    "imagemagick": _winget("ImageMagick.ImageMagick", "magick", "Program Files/ImageMagick*/magick.exe"),
    "7zip": _winget("7zip.7zip", "7z", "Program Files/7-Zip/7z.exe"),
    "yt-dlp": _winget("yt-dlp.yt-dlp", "yt-dlp"),
    "pillow": _pip("pillow", "PIL"),
    "pyautogui": _pip("pyautogui", "pyautogui"),
    "playwright": _pip("playwright", "playwright"),
    "after-effects": _paid("AfterFX", "*Adobe*/Adobe After Effects */Support Files/AfterFX.exe",
                           "Program Files/Adobe/Adobe After Effects */Support Files/AfterFX.exe"),
    "photoshop": _paid("Photoshop", "*Adobe*/Adobe Photoshop */Photoshop.exe",
                       "Program Files/Adobe/Adobe Photoshop */Photoshop.exe"),
    "premiere": _paid("Adobe Premiere Pro", "*Adobe*/Adobe Premiere Pro */Adobe Premiere Pro.exe",
                      "Program Files/Adobe/Adobe Premiere Pro */Adobe Premiere Pro.exe"),
}


def _find(name: str, which, drives) -> str:
    entry = CATALOG.get(name) or {"exe": name}
    if "module" in entry:
        return f"Python module {entry['module']}" if importlib.util.find_spec(entry["module"]) else ""
    found = which(entry["exe"])
    if found:
        return str(found)
    for drive in drives:
        for pattern in entry.get("places", ()):
            hits = sorted(Path(drive).glob(pattern))
            if hits:
                return str(hits[-1])
    return ""


def need(name: str, which=shutil.which, drives=DRIVES) -> str:
    """Where `name` is, or how to get it. Installs nothing."""
    name = str(name or "").strip().lower()
    if not _NAME.fullmatch(name):
        return f"Give one program name, for example: {', '.join(CATALOG)}."
    where = _find(name, which, drives)
    if where:
        return f"Found {name}: {where}"
    entry = CATALOG.get(name)
    if entry and "winget" in entry:
        return f"{name} is not installed. Ask to install it: install_capability(name='{name}') uses winget package {entry['winget']}."
    if entry and "pip" in entry:
        return f"{name} is not installed. Ask to install it: install_capability(name='{name}') uses pip package {entry['pip']}."
    if entry:
        return f"{name} is a paid app that was not found. Ask the user to install it or say where it is."
    return f"{name} was not found and is not in the install list. Tell the user what it is for and where it officially comes from."


def _run(command: list[str]) -> tuple[int, str]:
    done = subprocess.run(command, capture_output=True, timeout=900, creationflags=_QUIET)
    return done.returncode, (done.stdout + done.stderr).decode("utf-8", "replace")[-800:]


def install(name: str, run=_run) -> str:
    """Install one listed package. The caller has already asked the user."""
    name = str(name or "").strip().lower()
    entry = CATALOG.get(name)
    if not entry:
        return f"Not in the install list. Listed: {', '.join(CATALOG)}."
    if "winget" in entry:
        command = ["winget", "install", "--id", entry["winget"], "--exact", "--source", "winget",
                   "--silent", "--accept-package-agreements", "--accept-source-agreements"]
    elif "pip" in entry:
        command = [sys.executable, "-m", "pip", "install", entry["pip"]]
    else:
        return f"Orion cannot install {name}: it is a paid app. The user has to install it."
    try:
        code, output = run(command)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"Install failed: {exc}"
    if code:
        return f"Install failed (exit {code}): {output}"
    return f"Installed {name}. A program added to PATH may need an Orion restart to be found by name."


def clear_cache(root: Path = ROOT, hours: float = 1, now: float | None = None, created_counts: bool = True) -> str:
    """Delete files in Orion's own .cache older than `hours` (never under one hour)."""
    home = Path(root) / ".cache"

    def size() -> int:
        total = 0
        for path in home.rglob("*"):
            try:
                total += path.lstat().st_size if path.is_file() else 0
            except OSError:
                pass
        return total

    before = size()
    removed = cache_home.sweep(home, now or time.time(), max(float(hours or 1), 1.0) * 3600, created_counts)
    for folder in set(cache_home._FOLDERS.values()):
        (home / folder).mkdir(parents=True, exist_ok=True)
    return f"Cleared {removed} file{'s' if removed != 1 else ''} from Orion's cache, {max(before - size(), 0) / 1e6:.1f} MB freed."


_TEXT = {"type": "string"}


def schemas() -> list[dict]:
    def one(name, description, properties, required):
        return {"type": "function", "function": {"name": name, "description": description,
                "parameters": {"type": "object", "properties": properties, "required": required}}}

    return [
        one("need_capability", "Check whether a program or Python package a task needs is already on this PC, "
            "and how to get it if not. Call this before giving up on a task for a missing tool.", {"name": _TEXT}, ["name"]),
        one("install_capability", f"Install a missing tool after the user approves. Only: {', '.join(CATALOG)}. "
            "Accepts the package's licence terms.", {"name": _TEXT}, ["name"]),
        one("clear_cache", "Delete old files from Orion's own cache folder to free disk space.",
            {"hours": {"type": "number", "description": "Keep files newer than this many hours (minimum 1)"}}, []),
    ]


def call(name: str, args: dict) -> str:
    if name == "need_capability":
        return need(args.get("name"))
    if name == "install_capability":
        return install(args.get("name"))
    return clear_cache(hours=args.get("hours") or 1)
