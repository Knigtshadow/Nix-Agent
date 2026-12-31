"""The image studio's document: layers in image/project.json, shared by the editor and the agent."""
from __future__ import annotations

import json
import os
from pathlib import Path

from video_studio import _number

PROJECT = "image/project.json"
TYPES = ("image", "text", "rect")
# field -> (default, lowest, highest)
_NUMBERS = {"x": (0.5, -1, 2), "y": (0.5, -1, 2), "width": (0.5, 0.01, 4), "height": (0.3, 0.01, 4),
            "rotation": (0, -360, 360), "opacity": (1, 0, 1), "brightness": (1, 0, 2), "contrast": (1, 0, 2),
            "saturation": (1, 0, 2), "blur": (0, 0, 100), "radius": (0, 0, 500), "size": (96, 8, 800)}


def empty() -> dict:
    return {"version": 1, "width": 1080, "height": 1080, "background": "#ffffff", "layers": []}


def _color(value, default: str) -> str:
    value = str(value or "")
    ok = len(value) == 7 and value[0] == "#" and all(c in "0123456789abcdefABCDEF" for c in value[1:])
    return value if ok else default


def clean(data) -> dict:
    """The document with every field typed and bounded; raises ValueError if it is not one."""
    if not isinstance(data, dict) or not isinstance(data.get("layers"), list) or len(data["layers"]) > 300:
        raise ValueError("not an image project: expected an object with a 'layers' list of at most 300")
    out = empty()
    out["width"] = int(_number(data.get("width"), 1080, 16, 4096))
    out["height"] = int(_number(data.get("height"), 1080, 16, 4096))
    out["background"] = _color(data.get("background"), "#ffffff")
    for i, layer in enumerate(data["layers"]):
        if not isinstance(layer, dict) or layer.get("type") not in TYPES:
            raise ValueError(f"layer {i} needs a type: {', '.join(TYPES)}")
        item = {"id": str(layer.get("id") or f"layer-{i}")[:64], "type": layer["type"]}
        for key, (default, low, high) in _NUMBERS.items():
            item[key] = _number(layer.get(key), default, low, high)
        item["color"] = _color(layer.get("color"), "#111111")
        item["text"] = str(layer.get("text") or "")[:1000]
        item["src"] = str(layer.get("src") or "")[:1000]
        if item["type"] == "image" and not item["src"]:
            continue
        out["layers"].append(item)
    return out


def load(folder: Path) -> dict:
    path = folder / PROJECT
    try:
        rev = str(path.stat().st_mtime_ns)
    except OSError:
        return {"project": empty(), "rev": "", "error": ""}
    try:
        return {"project": clean(json.loads(path.read_text(encoding="utf-8-sig"))), "rev": rev, "error": ""}
    except (OSError, ValueError) as exc:
        return {"project": None, "rev": rev, "error": f"{PROJECT} cannot be read: {exc}"[:300]}


def save(folder: Path, data) -> dict:
    doc = clean(data)
    path = folder / PROJECT
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".json.part")
    part.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    os.replace(part, path)
    return {"project": doc, "rev": str(path.stat().st_mtime_ns), "error": ""}
