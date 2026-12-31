"""The video studio's timeline: a JSON file in the chat's project folder that the editor and the agent share."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path

TIMELINE = "video/timeline.json"
KINDS = {
    "video": {".mp4", ".m4v", ".mov", ".webm"},
    "image": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"},
    "audio": {".mp3", ".wav", ".m4a", ".ogg", ".flac"},
}
_SKIP = {"previews", "node_modules", "data", "__pycache__", "vendor", "archive", "backups", "updates", "setup", "dist", "target", "models"}
# clip field -> (default, lowest, highest)
_NUMBERS = {
    "video": {"start": (0, 0, 36000), "in": (0, 0, 36000), "out": (5, 0, 36000), "speed": (1, 0.25, 4),
              "volume": (1, 0, 1), "brightness": (1, 0, 2), "contrast": (1, 0, 2), "saturation": (1, 0, 2),
              "fadeIn": (0, 0, 10), "fadeOut": (0, 0, 10),
              "transDur": (0.5, 0.1, 2), "vignette": (0, 0, 1), "grain": (0, 0, 1)},
    "audio": {"start": (0, 0, 36000), "in": (0, 0, 36000), "out": (5, 0, 36000), "volume": (1, 0, 1)},
    "titles": {"start": (0, 0, 36000), "duration": (3, 0.1, 36000), "x": (0.5, 0, 1), "y": (0.85, 0, 1),
               "size": (64, 8, 400)},
    "elements": {"start": (0, 0, 36000), "duration": (3, 0.1, 36000), "x": (0.5, 0, 1), "y": (0.5, 0, 1),
                 "width": (0.3, 0.02, 1), "shadow": (0, 0, 1)},
}

# clip field -> allowed values; the first is the default
CHOICES = {
    "video": {"look": ("none", "cinematic", "warm", "cool", "vivid", "mono", "vintage"),
              "motion": ("none", "zoom-in", "zoom-out", "pan-left", "pan-right"),
              "transition": ("none", "fade", "slide-left", "slide-up", "zoom", "slide-right", "flash")},
    "titles": {"anim": ("none", "fade", "rise", "pop", "typewriter", "bounce", "shake", "boxed")},
    "elements": {"anim": ("pop", "none", "fade", "rise", "slide-left", "float")},
}


def empty() -> dict:
    return {"version": 1, "width": 1920, "height": 1080, "fps": 30, "tracks": {"video": [], "elements": [], "titles": [], "audio": []}}


def _number(value, default, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return default
    return min(high, max(low, value))


def clean(data) -> dict:
    """The timeline with every field typed and bounded; raises ValueError if it is not a timeline."""
    if not isinstance(data, dict) or not isinstance(data.get("tracks"), dict):
        raise ValueError("not a timeline: expected an object with 'tracks'")
    out = empty()
    out["width"] = int(_number(data.get("width"), 1920, 16, 3840))
    out["height"] = int(_number(data.get("height"), 1080, 16, 3840))
    out["fps"] = int(_number(data.get("fps"), 30, 1, 60))
    for track, fields in _NUMBERS.items():
        clips = data["tracks"].get(track) or []
        if not isinstance(clips, list) or len(clips) > 500:
            raise ValueError(f"track '{track}' must be a list of at most 500 clips")
        for i, clip in enumerate(clips):
            if not isinstance(clip, dict):
                raise ValueError(f"track '{track}' clip {i} is not an object")
            item = {"id": str(clip.get("id") or f"{track}-{i}")[:64]}
            for key, (default, low, high) in fields.items():
                item[key] = _number(clip.get(key), default, low, high)
            for key, allowed in CHOICES.get(track, {}).items():
                item[key] = clip.get(key) if clip.get(key) in allowed else allowed[0]
            if track == "titles":
                item["text"] = str(clip.get("text") or "")[:500]
                color = str(clip.get("color") or "")
                item["color"] = color if len(color) == 7 and color[0] == "#" and all(c in "0123456789abcdefABCDEF" for c in color[1:]) else "#ffffff"
            else:
                item["src"] = str(clip.get("src") or "")[:1000]
                if not item["src"]:
                    continue
                if "out" in fields:
                    item["out"] = max(item["out"], item["in"] + 0.1)
            if track != "audio" and isinstance(clip.get("ae"), list):   # After Effects effects on this clip
                item["ae"] = [{"match": str(e["match"])[:120], "set": e["set"] if isinstance(e.get("set"), dict) else {}}
                              for e in clip["ae"][:12] if isinstance(e, dict) and e.get("match")]
            out["tracks"][track].append(item)
    return out


def load(folder: Path) -> dict:
    """{timeline, rev, error}: rev changes whenever the file does, so the editor can follow the agent's edits."""
    path = folder / TIMELINE
    try:
        rev = str(path.stat().st_mtime_ns)
    except OSError:
        return {"timeline": empty(), "rev": "", "error": ""}
    try:
        return {"timeline": clean(json.loads(path.read_text(encoding="utf-8-sig"))), "rev": rev, "error": ""}
    except (OSError, ValueError) as exc:
        return {"timeline": None, "rev": rev, "error": f"{TIMELINE} cannot be read: {exc}"[:300]}


def save(folder: Path, data) -> dict:
    timeline = clean(data)
    path = folder / TIMELINE
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".json.part")
    part.write_text(json.dumps(timeline, indent=2), encoding="utf-8")
    os.replace(part, path)
    return {"timeline": timeline, "rev": str(path.stat().st_mtime_ns), "error": ""}


def media(folder: Path, uploads: Path, limit: int = 200) -> list[dict]:
    """Clips the editor can use: the project folder's media (relative) and files imported in a studio (absolute).

    The uploads folder also holds every chat attachment (screenshots and the like), so only studio imports count.
    """
    found: list[dict] = []

    def add(file: Path, src: str) -> None:
        kind = next((k for k, exts in KINDS.items() if file.suffix.lower() in exts), "")
        if kind and len(found) < limit:
            try:
                found.append({"src": src, "name": file.name, "kind": kind, "size": file.stat().st_size})
            except OSError:
                pass

    if uploads.is_dir():
        for file in sorted(uploads.iterdir(), key=lambda f: f.name):
            if file.is_file() and "studio-" in file.name:
                add(file, str(file))
    for base, dirs, files in os.walk(folder):
        depth = len(Path(base).relative_to(folder).parts)
        dirs[:] = sorted(d for d in dirs if d not in _SKIP and not d.startswith(".")) if depth < 3 else []
        for name in sorted(files):
            if not name.startswith("."):
                add(Path(base) / name, (Path(base) / name).relative_to(folder).as_posix())
        if len(found) >= limit:
            break
    return found
