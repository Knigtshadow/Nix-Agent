"""One video, one folder. `<video folder>/orion/` records every asset by path; media is never copied.

Command line (for agents):
    python tools/video_workspace.py open  "<video folder>" ["<b-roll folder>"]
    python tools/video_workspace.py add   "<video folder>" <role> "<file>" ["why"]
    python tools/video_workspace.py check "<video folder>"
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

ORION = Path(__file__).resolve().parent.parent
ROLES = ("a_roll", "b_roll", "music", "sfx", "template", "asset", "render")
_VIDEO = {".mp4", ".mov", ".webm", ".mkv"}
_AUDIO = {".wav", ".mp3", ".m4a", ".aac", ".flac"}
# names an exported edit carries; raw camera and phone files do not
_EARLIER_EDIT = re.compile(r"final|sample|render|export|master|style\s*\d|_cut", re.IGNORECASE)


def _folder(given: str) -> Path:
    path = Path(str(given).strip().strip('"'))
    if not str(given).strip() or not path.is_absolute() or not path.is_dir():
        raise ValueError(f"That folder was not found: {given}")
    if path.resolve().is_relative_to(ORION):
        raise ValueError("A video keeps its own folder, outside Orion.")
    return path.resolve()


def _manifest(video: Path) -> Path:
    return video / "orion" / "project.json"


def load(video: Path) -> dict:
    try:
        return json.loads(_manifest(video).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"name": video.name, "assets": []}


def _save(video: Path, data: dict, note: str) -> None:
    for name in ("renders", "work"):
        (video / "orion" / name).mkdir(parents=True, exist_ok=True)
    _manifest(video).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    with (video / "orion" / "HISTORY.md").open("a", encoding="utf-8") as log:
        log.write(f"- {time.strftime('%Y-%m-%d %H:%M')} {note}\n")


def _put(video: Path, data: dict, role: str, file: Path, why: str = "") -> bool:
    """Inside the video folder a path is kept relative; anything else stays where it lives."""
    file = file.resolve()
    where = file.relative_to(video).as_posix() if file.is_relative_to(video) else str(file)
    if any(a["path"] == where and a["role"] == role for a in data["assets"]):
        return False
    data["assets"].append({"role": role, "path": where, "bytes": file.stat().st_size, **({"why": why} if why else {})})
    return True


def open_workspace(folder: str, broll: str = "", template: str = "") -> dict:
    video = _folder(folder)
    data = load(video)
    added = 0
    for file in sorted(video.rglob("*")):
        inside = file.relative_to(video).parts
        scratch = any(p == "Auto-Save" or p.startswith("_") for p in inside[:-1])
        if not file.is_file() or inside[0] == "orion" or scratch:
            continue
        role = "a_roll" if file.suffix.lower() in _VIDEO else "music" if file.suffix.lower() in _AUDIO else None
        if role == "a_roll" and _EARLIER_EDIT.search(file.stem):
            role = "render"
        if role:
            added += _put(video, data, role, file)
    if broll:
        data["broll_folder"] = str(Path(broll))
    if template:
        data["template"] = template
    _save(video, data, f"workspace opened; {added} new files recorded")
    return {"workspace": str(video), "assets": len(data["assets"]), **check(str(video))}


def add(folder: str, role: str, file: str, why: str = "") -> dict:
    video, path = _folder(folder), Path(file)
    if role not in ROLES:
        raise ValueError(f"role is one of: {', '.join(ROLES)}")
    if not path.is_file():
        raise ValueError(f"No such file: {file}")
    data = load(video)
    if _put(video, data, role, path, why):
        _save(video, data, f"{role}: {path.name}{' - ' + why if why else ''}")
    return {"assets": len(data["assets"])}


def check(folder: str) -> dict:
    video = _folder(folder)
    return {"missing": [a["path"] for a in load(video)["assets"] if not (video / a["path"]).is_file()]}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    command, *rest = sys.argv[1:] or ["help"]
    run = {"open": open_workspace, "add": add, "check": check}.get(command)
    try:
        print(json.dumps(run(*rest), indent=2, ensure_ascii=False) if run else __doc__)
    except (ValueError, TypeError, OSError) as exc:
        sys.exit(str(exc))
