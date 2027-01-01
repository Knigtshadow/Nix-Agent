"""The user's local video templates: what Omni Studio's Templates tab shows, and what was picked.

Command line (for agents):  python tools/template_library.py list | selection
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHOICE = ROOT / "data" / "template_selection.json"
THUMBS = ROOT / "data" / "template_thumbs"
_QUIET = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_VIDEO = {".mp4", ".mov", ".webm", ".mkv"}


def library() -> Path:
    return Path(os.environ.get("ORION_TEMPLATES_DIR") or "D:/Graphic Design/Projects/templates")


def _inside(base: Path, name: str) -> Path | None:
    """A catalog path, only if it stays inside the library."""
    path = (base / name).resolve()
    return path if path.is_relative_to(base.resolve()) else None


def _entries() -> list[dict]:
    """Every template, with the files behind it. Only these files are ever served."""
    base = library()
    try:
        items = json.loads((base / "CATALOG.json").read_text(encoding="utf-8"))["items"]
    except (OSError, ValueError, KeyError) as exc:
        raise ValueError(f"No template catalog in {base}: {exc}") from exc
    out = []
    for item in items:
        folder = str(item.get("folder") or "")
        title = str(item.get("title") or folder)
        video = _inside(base, item["reference_video"]) if item.get("reference_video") else None
        if video and (video.suffix.lower() not in _VIDEO or not video.is_file()):
            video = None
        where = _inside(base, folder)
        art = next(iter(sorted(where.glob("*.svg"))), None) if where and folder.startswith("Full_Templates") else None
        out.append({"key": hashlib.sha1(f"{folder}|{title}".encode()).hexdigest()[:12], "title": title,
                    "category": str(item.get("category") or ""), "folder": folder, "video": video, "art": art})
    return out


def _find(key: str) -> dict:
    for entry in _entries():
        if entry["key"] == key:
            return entry
    raise ValueError("That template is not in the catalog.")


def _public(entry: dict) -> dict:
    picture = "video" if entry["video"] else "art" if entry["art"] else None
    return {**{k: entry[k] for k in ("key", "title", "category", "folder")}, "picture": picture}


def selection() -> dict:
    try:
        return json.loads(CHOICE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _keep(changes: dict) -> dict:
    CHOICE.parent.mkdir(parents=True, exist_ok=True)
    now = {**selection(), **changes}
    CHOICE.write_text(json.dumps(now, indent=2, ensure_ascii=False), encoding="utf-8")
    return now


def listing() -> dict:
    return {"library": str(library()), "templates": [_public(e) for e in _entries()], "selection": selection()}


def confirm(key: str) -> dict:
    entry = _find(str(key))
    return _keep({"template": {**_public(entry), "path": str(library() / entry["folder"]),
                               "reference_video": str(entry["video"]) if entry["video"] else None}})


def set_broll(folder: str) -> dict:
    path = Path(str(folder).strip().strip('"'))
    if not str(folder).strip() or not path.is_absolute() or not path.is_dir():
        raise ValueError("That folder was not found. Paste the full path of your B-roll folder.")
    clips = sum(1 for p in path.rglob("*") if p.suffix.lower() in _VIDEO)
    return _keep({"broll": str(path), "broll_videos": clips})


def set_video(folder: str) -> dict:
    """The video being made: its own folder becomes the workspace."""
    import video_workspace

    chosen = selection()
    opened = video_workspace.open_workspace(folder, chosen.get("broll", ""), (chosen.get("template") or {}).get("path", ""))
    return _keep({"video": opened["workspace"], "video_assets": opened["assets"], "video_missing": len(opened["missing"])})


def media(key: str, kind: str) -> Path:
    """The file for a card: kind is video, art or poster (a still, made once)."""
    entry = _find(str(key))
    if kind in ("video", "art") and entry[kind]:
        return entry[kind]
    if kind == "poster" and entry["video"]:
        still = THUMBS / f"{entry['key']}.jpg"
        if not still.is_file():
            THUMBS.mkdir(parents=True, exist_ok=True)
            subprocess.run([shutil.which("ffmpeg") or "ffmpeg", "-v", "error", "-y", "-ss", "2", "-i", str(entry["video"]),
                            "-frames:v", "1", "-vf", "scale=360:-2", str(still)],
                           check=True, timeout=60, creationflags=_QUIET)
        return still
    raise ValueError("This template has no such preview.")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    command = sys.argv[1] if len(sys.argv) > 1 else "list"
    print(json.dumps(selection() if command == "selection" else listing(), indent=2, ensure_ascii=False))
