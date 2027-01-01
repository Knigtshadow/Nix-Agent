"""Omni Studio: one layered composition that the user and any number of agents edit together.

    python omni.py show                         the composition as JSON
    python omni.py guide                        layer types, actions, effects and presets
    python omni.py act actions.json --as Nova   do a list of actions (watched live in the studio)
    python omni.py look                         a list of the layers and a fresh omni/preview.jpg
    python omni.py model picture.png --as Nova  turn a picture into a 3D layer with Blender

Run it from the project folder. The composition is omni/comp.json; never write that file by hand,
because actions are merged under a lock and hand edits would undo other agents' work.
"""
from __future__ import annotations

import contextlib
import json
import math
import os
import re
import sys
import threading
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMP, LIVE, IDEAS = "omni/comp.json", "omni/live.json", "omni/ideas.json"
BUILT_IN = ROOT / "Frontend" / "omni" / "effects.glsl"
OWN_EFFECTS = Path(os.environ.get("ORION_STUDIO_EFFECTS") or ROOT / ".orion" / "studio" / "effects")
MAX_LAYERS, MAX_EVENTS, MAX_ACTIONS = 300, 160, 100

TYPES = ("text", "shape", "image", "video", "audio", "solid", "adjustment", "null", "camera", "light", "model")
TEXT_ANIMS = ("none", "fade", "rise", "drop", "pop", "typewriter", "decode", "wave", "flip", "spin", "spread", "blurin")
MOTIONS = ("none", "fade", "rise", "drop", "slide-left", "slide-right", "pop", "zoom", "spin", "flip")
LOOPS = ("none", "float", "swing", "pulse", "spin", "orbit", "shake")
CHOICES = {
    "blend": ("normal", "add", "screen", "multiply", "overlay", "softlight", "difference", "darken", "lighten"),
    "anim": TEXT_ANIMS, "animOut": TEXT_ANIMS, "by": ("letter", "word", "line"),
    "motion": MOTIONS, "motionOut": MOTIONS, "loop": LOOPS,
    "align": ("center", "left", "right"), "kind": ("rect", "ellipse", "polygon", "star", "path"),
    "light": ("point", "sun", "spot", "ambient"), "buildBy": ("pixels", "scan", "dissolve"),
    "matteBy": ("alpha", "alpha-out", "luma", "luma-out"),
}
# How a property moves from one key to the next: a third item on the key it leaves. The same curves are in Frontend/js/omni-engine.js.
# A key without one is After Effects' own Easy Ease: influence 33.33, speed 0 at both ends.
EASES = {"linear": (1 / 3, 1 / 3, 2 / 3, 2 / 3), "in": (.32, 0, .67, 0), "out": (.33, 1, .68, 1), "inout": (.65, 0, .35, 1),
         "snap": (.16, 1, .3, 1), "whip": (.87, 0, .13, 1), "back": (.34, 1.56, .64, 1), "anticipate": (.36, 0, .66, -.56)}
EASE_NAMES = ("smooth", *EASES, "hold", "spring", "bounce")
SHAPES = {"circle": {"kind": "ellipse"}, "oval": {"kind": "ellipse"}, "round": {"kind": "ellipse"}, "rectangle": {"kind": "rect"}, "square": {"kind": "rect"},
          "roundrect": {"kind": "rect"}, "line": {"kind": "rect"}, "triangle": {"kind": "polygon", "sides": 3}, "hexagon": {"kind": "polygon", "sides": 6}}
# field -> (default, lowest, highest). Animated fields may also have keyframes.
SPACE = {"x": (0, -20000, 20000), "y": (0, -20000, 20000), "z": (0, -20000, 20000), "rx": (0, -36000, 36000),
         "ry": (0, -36000, 36000), "rz": (0, -36000, 36000), "scale": (100, 0, 5000), "opacity": (100, 0, 100)}
TIMED = {"start": (0, 0, 3600), "end": (5, 0.04, 3600)}
OWN = {
    "text": {"size": (96, 4, 1200), "weight": (700, 100, 900), "spacing": (0, -50, 300), "animTime": (0.6, 0.05, 10), "stagger": (0.05, 0, 2)},
    "shape": {"width": (300, 1, 8000), "height": (300, 1, 8000), "radius": (0, 0, 4000), "sides": (5, 3, 40),
              "strokeWidth": (0, 0, 400), "reveal": (100, 0, 100)},
    "image": {"width": (0, 0, 8000)},
    "video": {"width": (0, 0, 8000), "in": (0, 0, 36000), "speed": (1, 0.1, 8), "volume": (100, 0, 100)},
    "audio": {"in": (0, 0, 36000), "volume": (100, 0, 100), "fadeIn": (0, 0, 30), "fadeOut": (0, 0, 30)},
    "solid": {}, "adjustment": {}, "null": {},
    "camera": {"zoom": (100, 10, 1000)},
    "light": {"intensity": (100, 0, 1000)},
    "model": {"size": (500, 10, 8000), "metal": (10, 0, 100), "rough": (45, 0, 100), "explode": (0, 0, 300), "open": (0, 0, 100), "build": (100, 0, 100)},
}
ANIMATED = {*SPACE, "size", "zoom", "intensity", "reveal", "volume", "width", "height", "spacing", "explode", "open", "build"}


def moves(kind: str, prop: str) -> bool:
    """May this property have keys? Keys on a video's "in" say which second of the clip is seen: time remapping."""
    return prop in fields(kind) and (prop in ANIMATED or kind == "video" and prop == "in")


COLOURS = {"text": {"color": "#ffffff", "stroke": ""}, "shape": {"color": "#6ea8ff", "color2": "", "stroke": ""},
           "solid": {"color": "#1b2140", "color2": ""}, "light": {"color": "#ffffff"}, "model": {"color": ""}}
FLAGS = {"visible": True, "locked": False, "three": False, "shadow": False}
_HEX = re.compile(r"#[0-9a-fA-F]{6}")
_NAME = re.compile(r"[a-z][a-z0-9_]{1,30}")
_HEADER = re.compile(r"^//# *([a-z][a-z0-9_]*) *\| *([^|\n]+?) *\| *([^|\n]+?) *(?:\| *([^\n]*))?$", re.M)
_thread_lock = threading.RLock()


# ---------- effects ----------

def parse_effects(text: str, own: bool = False) -> dict[str, dict]:
    """Effects from their source text: name -> label, shelf, params, passes, ae, body."""
    marks = list(_HEADER.finditer(text))
    out = {}
    for mark, after in zip(marks, [*marks[1:], None]):
        name, label, shelf, rest = mark.group(1), mark.group(2), mark.group(3), mark.group(4) or ""
        info = {"label": label[:40], "shelf": shelf[:20], "params": {}, "passes": 1, "ae": "", "own": own,
                "body": text[mark.end():after.start() if after else len(text)].strip()}
        for part in rest.split("|"):
            part = part.strip()
            if part.startswith("passes="):
                info["passes"] = min(3, max(1, int(part[7:] or 1)))
            elif part.startswith("ae="):
                info["ae"] = part[3:].strip()
            else:
                for key, value in re.findall(r"(#?[a-z]\w*)=(\S+)", part):
                    if key[0] == "#":
                        if _HEX.fullmatch(value):
                            info["params"][key[1:]] = value
                    else:
                        low = [float(x) for x in value.split(":")]
                        if len(low) == 3:
                            info["params"][key] = low
        out[name] = info
    return out


def effects(waiting: bool = False) -> dict[str, dict]:
    found = parse_effects(BUILT_IN.read_text(encoding="utf-8"))
    for path in sorted(OWN_EFFECTS.glob("*.glsl")) if OWN_EFFECTS.is_dir() else []:
        found.update(parse_effects(path.read_text(encoding="utf-8"), own=True))
    for path in sorted(OWN_EFFECTS.glob("*.json")) if OWN_EFFECTS.is_dir() else []:   # combinations of the effects above
        mix = _read(path, {})
        parts = [f for f in clean_fx(mix.get("mix")) if f["type"] in found and not found[f["type"]].get("mix")]
        if parts and _NAME.fullmatch(path.stem):
            found[path.stem] = {"label": str(mix.get("label") or path.stem)[:40], "shelf": "Made by Orion", "params": {}, "passes": 1, "ae": "",
                                "own": True, "body": "", "mix": parts}
    if waiting:
        for path in sorted((OWN_EFFECTS / "waiting").glob("*.glsl")):
            found.update({k: {**v, "waiting": True} for k, v in parse_effects(path.read_text(encoding="utf-8"), own=True).items()})
    return found


# shader text can only draw, but these words could reach outside the one function it is meant to be
_NOT_IN_SHADER = re.compile(r"#|\bmain\b|gl_Frag|\buniform\b|\bwhile\b|\bdiscard\b", re.I)


def new_effect(name, label, params, body, passes=1, mix=None) -> None:
    """Put an effect an agent made into the studio: its own GLSL, or a mix of effects that exist. It may replace one it made before."""
    name = str(name or "")
    known = effects()
    if not _NAME.fullmatch(name) or name in known and not known[name]["own"]:
        raise ValueError("effect name must be lower case letters, digits or _, and not the name of a built-in effect")
    if mix is not None:
        parts = clean_fx(mix)
        bad = [f["type"] for f in parts if f["type"] not in known or known[f["type"]].get("mix")]
        if not parts or bad or len({f["type"] for f in parts}) < len(parts):
            raise ValueError("mix is a list of different existing effects, each {\"type\",\"v\"}" + (f"; not usable: {', '.join(bad)}" if bad else "")
                             + f". Existing: {', '.join(k for k, v in known.items() if not v.get('mix'))}. For anything else send your own GLSL in body")
        _write(OWN_EFFECTS / f"{name}.json", {"label": str(label or name)[:40], "mix": parts})
        (OWN_EFFECTS / f"{name}.glsl").unlink(missing_ok=True)
        return
    body = str(body or "").strip()
    if not re.match(r"vec4 fx\(vec2 uv\)\s*\{", body) or len(body) > 6000 or body.count("{") != body.count("}"):
        raise ValueError("body must be one GLSL function: vec4 fx(vec2 uv){ ... }")
    if _NOT_IN_SHADER.search(body):
        raise ValueError("body may not use #, main, gl_Frag*, uniform, while or discard")
    parts = []
    for key, value in (params or {}).items():
        if not re.fullmatch(r"[a-z]\w{0,20}", str(key)):
            raise ValueError(f"bad parameter name: {key}")
        if isinstance(value, str) and _HEX.fullmatch(value):
            parts.append(f"#{key}={value}")
        elif isinstance(value, list) and len(value) == 3 and all(isinstance(v, (int, float)) for v in value):
            parts.append(f"{key}={':'.join(str(v) for v in value)}")
        else:
            raise ValueError(f"parameter {key} must be [default, lowest, highest] or '#rrggbb'")
    clean_label = re.sub(r"[|\n]", " ", str(label or name))[:40]
    source = f"//# {name} | {clean_label} | Made by Orion | {' '.join(parts)} | passes={min(3, max(1, int(passes or 1)))}\n{body}\n"
    OWN_EFFECTS.mkdir(parents=True, exist_ok=True)
    (OWN_EFFECTS / f"{name}.glsl").write_text(source, encoding="utf-8")
    (OWN_EFFECTS / f"{name}.json").unlink(missing_ok=True)


def drop_effect(name: str) -> None:
    """The user took a made effect out of the studio. It is set aside, not deleted."""
    if not _NAME.fullmatch(str(name or "")):
        raise ValueError("unknown effect")
    for ext in (".glsl", ".json"):
        path = OWN_EFFECTS / f"{name}{ext}"
        if path.is_file():
            (OWN_EFFECTS / "removed").mkdir(exist_ok=True)
            os.replace(path, OWN_EFFECTS / "removed" / path.name)


def settle_effect(name: str, keep: bool) -> None:
    if not _NAME.fullmatch(str(name or "")):
        raise ValueError("unknown effect")
    waiting = OWN_EFFECTS / "waiting" / f"{name}.glsl"
    if not waiting.is_file():
        return
    os.replace(waiting, OWN_EFFECTS / waiting.name) if keep else waiting.unlink()


# ---------- the composition ----------

def number(value, default, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return default
    return min(high, max(low, value))


def fields(kind: str) -> dict:
    return {**TIMED, **SPACE, **OWN[kind]}


def clean_fx(items) -> list[dict]:
    out = []
    if isinstance(items, dict):   # {"glow":{"amount":1}} is how some models write it
        items = [{"type": k, "v": v} for k, v in items.items()]
    for item in items[:12] if isinstance(items, list) else []:
        if isinstance(item, str):
            item = {"type": item}
        if isinstance(item, dict) and "type" not in item:
            item = {**item, "type": next((item[k] for k in ("effect", "fx", "name") if isinstance(item.get(k), str)), "")}
        if isinstance(item, dict) and not isinstance(item.get("v"), dict):
            item = {**item, "v": next((item[k] for k in ("params", "values") if isinstance(item.get(k), dict)),
                                      {k: v for k, v in item.items() if k not in ("type", "effect", "fx", "name", "on", "v")})}
        if not isinstance(item, dict) or not _NAME.fullmatch(str(item.get("type") or "")):
            continue
        values = {}
        for key, value in (item.get("v") if isinstance(item.get("v"), dict) else {}).items():
            if re.fullmatch(r"[a-z]\w{0,20}", str(key)):
                if isinstance(value, str) and _HEX.fullmatch(value):
                    values[key] = value
                elif isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
                    values[key] = value
                elif isinstance(value, list):   # keyframes
                    values[key] = clean_keys(value, (0, -1e5, 1e5))
        out.append({"type": item["type"], "on": item.get("on") is not False, "v": values})
    return out


def clean_ease(ease):
    """A name from EASE_NAMES, four Bezier numbers as in CSS cubic-bezier, or None for the usual smooth one."""
    if isinstance(ease, str):
        ease = ease.lower().strip()
        return ease if ease in EASE_NAMES and ease != "smooth" else None
    if isinstance(ease, (list, tuple)) and len(ease) == 4 and all(isinstance(n, (int, float)) and not isinstance(n, bool) and math.isfinite(n) for n in ease):
        return [round(min(1, max(0, ease[0])), 3), round(min(3, max(-2, ease[1])), 3), round(min(1, max(0, ease[2])), 3), round(min(3, max(-2, ease[3])), 3)]
    return None


def eased(q: float, ease=None) -> float:
    """How far along the way the value is when the part q (0 to 1) of the time is over."""
    if ease is None or ease == "smooth":
        return q * q * (3 - 2 * q)
    if ease == "hold":
        return 0.0
    if ease == "spring":
        return 1 - math.exp(-6 * q) * math.cos(4.5 * math.pi * q)
    if ease == "bounce":
        for edge, back, up in ((1 / 2.75, 0, 0), (2 / 2.75, 1.5, .75), (2.5 / 2.75, 2.25, .9375), (9, 2.625, .984375)):
            if q < edge:
                return 7.5625 * (q - back / 2.75) ** 2 + up
    x1, y1, x2, y2 = EASES[ease] if isinstance(ease, str) else ease
    low, high = 0.0, 1.0
    for _ in range(24):
        s = (low + high) / 2
        if 3 * (1 - s) ** 2 * s * x1 + 3 * (1 - s) * s * s * x2 + s ** 3 < q:
            low = s
        else:
            high = s
    s = (low + high) / 2
    return 3 * (1 - s) ** 2 * s * y1 + 3 * (1 - s) * s * s * y2 + s ** 3


def along(keys: list, t: float) -> float:
    """The value of a keyframed property at a time."""
    if t <= keys[0][0]:
        return keys[0][1]
    for a, b in zip(keys, keys[1:]):
        if t < b[0]:
            return a[1] + (b[1] - a[1]) * eased((t - a[0]) / max(b[0] - a[0], 1e-6), a[2] if len(a) > 2 else None)
    return keys[-1][1]


def clean_keys(items, limits) -> list[list]:
    keys = {}
    for item in items[:200]:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            at = number(item[0], None, 0, 3600)
            if at is not None:
                ease = clean_ease(item[2]) if len(item) > 2 else None
                keys[round(at, 3)] = [number(item[1], limits[0], limits[1], limits[2]), *([ease] if ease else [])]
    return [[at, *rest] for at, rest in sorted(keys.items())]


def clean_layer(data: dict, comp: dict) -> dict:
    """A layer with every field typed and bounded. Unknown fields are dropped."""
    kind = data.get("type")
    if kind not in TYPES:
        raise ValueError(f"layer type must be one of: {', '.join(TYPES)}")
    out = {"id": re.sub(r"[^\w-]", "", str(data.get("id") or ""))[:40] or uuid.uuid4().hex[:8], "type": kind,
           "name": str(data.get("name") or data.get("text") or kind).replace("\n", " ")[:60]}
    defaults = {"x": comp["width"] / 2, "y": comp["height"] / 2, "end": comp["seconds"]}
    if kind == "camera":
        defaults["z"] = -round(comp["height"] / 2 / math.tan(math.radians(20)))
    if kind == "light":
        defaults["z"] = -600
    for key, (default, low, high) in fields(kind).items():
        out[key] = number(data.get(key), defaults.get(key, default), low, high)
    out["end"] = max(out["end"], out["start"] + 0.04)
    for key, value in FLAGS.items():
        out[key] = data[key] if isinstance(data.get(key), bool) else value
    if kind in ("camera", "light", "model"):
        out["three"] = True
    out["blend"] = data.get("blend") if data.get("blend") in CHOICES["blend"] else "normal"
    for key in ("motion", "motionOut", "loop"):
        out[key] = data.get(key) if data.get(key) in CHOICES[key] else "none"
    own = {"text": ("anim", "animOut", "by", "align"), "shape": ("kind",), "light": ("light",), "model": ("buildBy",)}.get(kind, ())
    if kind == "shape" and data.get("kind") in SHAPES:
        data = {**data, **SHAPES[data["kind"]]}
    for key in own:
        out[key] = data.get(key) if data.get(key) in CHOICES[key] else CHOICES[key][0]
    for key, value in COLOURS.get(kind, {}).items():
        out[key] = data[key] if isinstance(data.get(key), str) and _HEX.fullmatch(data[key]) else value
    if kind == "text":
        out["text"] = str(data.get("text") if data.get("text") is not None else "Text")[:2000]
        out["font"] = re.sub(r"[^\w \-]", "", str(data.get("font") or "Segoe UI"))[:60]
    if kind in ("image", "video", "audio", "model"):
        out["src"] = str(data.get("src") or "")[:1000]
        if not out["src"]:
            raise ValueError(f"a {kind} layer needs src")
    if kind == "shape" and isinstance(data.get("points"), list):
        out["points"] = [[number(p[0], 0, -8000, 8000), number(p[1], 0, -8000, 8000)]
                         for p in data["points"][:3000] if isinstance(p, (list, tuple)) and len(p) == 2]
        out["closed"] = data.get("closed") is True
    if data.get("parent"):
        out["parent"] = str(data["parent"])[:40]
    if data.get("matte") and kind not in ("audio", "null", "camera", "light", "adjustment"):
        out["matte"] = str(data["matte"])[:40]
        out["matteBy"] = data.get("matteBy") if data.get("matteBy") in CHOICES["matteBy"] else "alpha"
    keys = data.get("keys") if isinstance(data.get("keys"), dict) else {}
    out["keys"] = {k: made for k, v in keys.items() if moves(kind, k) and isinstance(v, list)
                   and (made := clean_keys(v, fields(kind)[k]))}
    out["fx"] = clean_fx(data.get("fx"))
    ae = data.get("ae")
    if isinstance(ae, list):   # effects only the real After Effects can draw
        out["ae"] = [{"match": str(e["match"])[:120], "set": e["set"] if isinstance(e.get("set"), dict) else {}}
                     for e in ae[:12] if isinstance(e, dict) and e.get("match")]
    return out


def empty() -> dict:
    return {"version": 1, "width": 1920, "height": 1080, "fps": 30, "seconds": 8, "background": "#0a0c18", "blur": 0, "layers": []}


def _head(comp: dict, data: dict) -> None:
    comp["width"] = int(number(data.get("width"), comp["width"], 64, 3840)) // 2 * 2
    comp["height"] = int(number(data.get("height"), comp["height"], 64, 3840)) // 2 * 2
    comp["fps"] = int(number(data.get("fps"), comp["fps"], 1, 60))
    comp["seconds"] = number(data.get("seconds"), comp["seconds"], 0.2, 3600)
    comp["blur"] = number(data.get("blur"), comp["blur"], 0, 360)
    if isinstance(data.get("background"), str) and _HEX.fullmatch(data["background"]):
        comp["background"] = data["background"]


def clean(data) -> dict:
    if not isinstance(data, dict) or not isinstance(data.get("layers"), list):
        raise ValueError("not a composition: expected an object with 'layers'")
    comp = empty()
    _head(comp, data)
    seen = set()
    for layer in data["layers"][:MAX_LAYERS]:
        made = clean_layer(layer, comp)
        if made["id"] not in seen:
            seen.add(made["id"])
            comp["layers"].append(made)
    return comp


# ---------- files ----------

@contextlib.contextmanager
def locked(folder: Path):
    """One writer at a time, across threads and programs."""
    path = folder / "omni" / ".lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with _thread_lock:
        for _ in range(400):
            try:
                os.close(os.open(path, os.O_CREAT | os.O_EXCL))
                break
            except (FileExistsError, PermissionError):
                with contextlib.suppress(OSError):
                    if time.time() - path.stat().st_mtime > 15:   # its owner died
                        path.unlink()
                time.sleep(0.025)
        else:
            raise ValueError("the studio file is busy; try again")
        try:
            yield
        finally:
            with contextlib.suppress(OSError):
                path.unlink()


def _read(path: Path, fallback):
    for _ in range(5):
        try:
            return json.loads(path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return fallback
        except PermissionError:   # being replaced right now
            time.sleep(0.02)
    raise ValueError(f"cannot read {path.name}")


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    for turn in range(20):
        try:
            return os.replace(part, path)
        except PermissionError:   # a reader has it open
            if turn == 19:
                raise
            time.sleep(0.02)


def load(folder: Path) -> dict:
    data = _read(folder / COMP, None)
    return clean(data) if data is not None else empty()


def live(folder: Path) -> dict:
    return _read(folder / LIVE, {"seq": 0, "events": []})


def ideas(folder: Path) -> list[dict]:
    return _read(folder / IDEAS, [])


def state(folder: Path) -> dict:
    """What the studio polls. comp and seq are read together, so they always match."""
    if not (folder / COMP).is_file() and not (folder / LIVE).is_file():
        return {"comp": empty(), "exists": False, "seq": 0, "events": [], "ideas": ideas(folder)}
    with locked(folder):
        now = live(folder)
        return {"comp": load(folder), "exists": (folder / COMP).is_file(), "seq": now["seq"], "events": now["events"],
                "ideas": ideas(folder)}


# ---------- actions ----------

def _find(comp: dict, ref) -> dict:
    ref = str(ref or "")
    for layer in comp["layers"]:
        if layer["id"] == ref:
            return layer
    named = [layer for layer in comp["layers"] if layer["name"].lower() == ref.lower()]
    if len(named) == 1:
        return named[0]
    raise ValueError(f"no single layer called '{ref}'" if named else f"no layer '{ref}'")


def _replace(comp: dict, layer: dict, changes: dict) -> dict:
    made = clean_layer({**layer, **changes, "id": layer["id"], "type": layer["type"]}, comp)
    parent, seen = made.get("parent"), {made["id"]}
    while parent:   # following parents must end
        if parent in seen:
            raise ValueError("a layer cannot be its own parent")
        seen.add(parent)
        parent = next((x.get("parent") for x in comp["layers"] if x["id"] == parent), None)
    _matte(comp, made)
    comp["layers"][comp["layers"].index(layer)] = made
    return made


def _matte(comp: dict, layer: dict) -> None:
    """A matte is another layer that can be drawn, and not itself cut by a matte."""
    if layer.get("matte"):
        other = _find(comp, layer["matte"])
        if other["id"] == layer["id"] or other.get("matte") or other["type"] in ("audio", "null", "camera", "light", "adjustment"):
            raise ValueError(f"'{other['name']}' cannot be the matte here: use another text, shape, picture, video, solid or model layer that has no matte of its own")
        if any(x.get("matte") == layer["id"] for x in comp["layers"]):
            raise ValueError(f"'{layer['name']}' is already the matte of another layer, so it cannot have one itself")
        layer["matte"] = other["id"]


FLAT = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".bmp", ".mp4", ".mov", ".webm", ".mkv")


def flat_model(layer: dict) -> bool:
    """A picture or clip used as a 3D object: nothing can be drawn from it."""
    return layer.get("type") == "model" and str(layer.get("src") or "").lower().endswith(FLAT)


def _not_a_model(comp: dict, action: dict) -> None:
    new = action.get("layer") if action.get("op") in ("add", "put") else action.get("set") if action.get("op") == "set" else None
    if not isinstance(new, dict) or not new.get("src"):
        return
    old = next((x for x in comp["layers"] if x["id"] == str(new.get("id") or action.get("id"))), {})
    if flat_model({"type": new.get("type") or old.get("type"), "src": new["src"]}):
        raise ValueError(f"{new['src']} is a picture, not a 3D object, so the layer would stay empty. Make it solid first: studio_model for a flat logo, studio_layers for a picture with several things in it. Or use type image")


def _do(comp: dict, action: dict, folder: Path, agent: str) -> dict:
    """Apply one action; returns what the studio shows for it."""
    op = action.get("op")
    _not_a_model(comp, action)
    if op == "comp":
        _head(comp, action)
        return {}
    if op in ("look", "export"):   # the open studio answers with omni/preview.jpg, or with a film in omni/exports
        return {}
    if op == "say":
        return {"text": str(action.get("text") or "")[:160]}
    if op == "ask":
        idea = add_idea(folder, action.get("question"), agent, action.get("options"))
        return {"text": idea["text"]}
    if op == "effect":
        new_effect(action.get("name"), action.get("label"), action.get("params"), action.get("body"), action.get("passes"), action.get("mix"))
        return {"text": f"Built a new effect: {action.get('label') or action['name']}"[:160]}
    if op in ("add", "put"):
        layer = action.get("layer")
        if not isinstance(layer, dict):
            raise ValueError(f"{op} needs a layer")
        old = next((x for x in comp["layers"] if x["id"] == layer.get("id")), None)
        if old is not None:
            if op == "add":
                raise ValueError(f"layer id '{layer['id']}' is already used")
            return {"layer": _replace(comp, old, {**{k: None for k in ("parent", "ae", "matte")}, **layer})}
        if len(comp["layers"]) >= MAX_LAYERS:
            raise ValueError(f"at most {MAX_LAYERS} layers")
        made = clean_layer(layer, comp)
        _matte(comp, made)
        comp["layers"].insert(int(number(action.get("index"), 0, 0, len(comp["layers"]))), made)
        return {"layer": made}
    layer = _find(comp, action.get("id"))
    if op == "remove":
        comp["layers"].remove(layer)
        for child in comp["layers"]:
            if child.get("parent") == layer["id"]:
                child.pop("parent")
            if child.get("matte") == layer["id"]:
                child.pop("matte"), child.pop("matteBy", None)
        return {"id": layer["id"], "name": layer["name"]}
    if op == "order":
        comp["layers"].remove(layer)
        comp["layers"].insert(int(number(action.get("index"), 0, 0, len(comp["layers"]))), layer)
        return {"layer": layer}
    if op == "set":
        return {"layer": _replace(comp, layer, action.get("set") if isinstance(action.get("set"), dict) else {})}
    if op == "key":
        prop = action.get("prop")
        if not moves(layer["type"], str(prop)):
            raise ValueError(f"'{prop}' cannot be animated on a {layer['type']} layer")
        wrong = next((k[2] for k in action.get("keys") or [] if isinstance(k, list) and len(k) > 2 and k[2] not in (None, "smooth") and not clean_ease(k[2])), None)
        if wrong is not None:
            raise ValueError(f"no ease '{wrong}': use {', '.join(EASE_NAMES)}, or [x1,y1,x2,y2]")
        return {"layer": _replace(comp, layer, {"keys": {**layer["keys"], prop: action.get("keys") or []}}), "prop": prop}
    if op == "fx":
        if action.get("type") not in effects():
            raise ValueError(f"unknown effect '{action.get('type')}'; run: omni.py guide")
        new = effects()[action["type"]].get("mix") or [{"type": action["type"], "v": action.get("v") or {}}]
        rest = [f for f in layer["fx"] if f["type"] not in {n["type"] for n in new}]
        return {"layer": _replace(comp, layer, {"fx": [*rest, *new]}), "effect": action["type"]}
    if op == "unfx":
        return {"layer": _replace(comp, layer, {"fx": [f for f in layer["fx"] if f["type"] != action.get("type")]})}
    raise ValueError(f"unknown action '{op}'")


def _unlike(action: dict, made: dict) -> list[str]:
    """What the studio did not take as it was asked, so an agent hears about it instead of finding a square where it wanted a circle."""
    asked = action.get("layer") if action["op"] in ("add", "put") else action.get("set") if action["op"] == "set" else None
    out = []
    for key, value in (asked if isinstance(asked, dict) else {}).items():
        if key not in made and key not in ("parent", "ae", "points", "closed", "matte", "matteBy"):
            out.append(f"no field '{key}'")
        elif key in CHOICES and made.get(key) != value and value not in SHAPES and value is not None:
            out.append(f"{key} '{value}' does not exist, used '{made.get(key)}'; there is {', '.join(CHOICES[key])}")
    return out


def act(folder: Path, actions, agent: str = "Orion") -> dict:
    """Do the actions in order. One that fails is reported and skipped; the rest still happen."""
    if not isinstance(actions, list) or not actions:
        raise ValueError("actions must be a list")
    if len(actions) > MAX_ACTIONS:
        raise ValueError(f"at most {MAX_ACTIONS} actions at a time")
    agent = re.sub(r"[^\w .\-]", "", str(agent or "Orion"), flags=re.UNICODE).strip()[:24] or "Orion"
    problems, made, notes = [], [], []
    with locked(folder):
        comp, now = load(folder), live(folder)
        for i, action in enumerate(actions):
            try:
                if not isinstance(action, dict):
                    raise ValueError("an action is an object with 'op'")
                shown = _do(comp, action, folder, agent)
            except (ValueError, TypeError, KeyError) as exc:
                problems.append(f"action {i + 1} ({action.get('op') if isinstance(action, dict) else '?'}): {exc}")
                continue
            now["seq"] += 1
            now["events"].append(json.loads(json.dumps({"seq": now["seq"], "at": time.time(), "agent": agent, "op": action["op"], **shown,
                                                        "order": [x["id"] for x in comp["layers"]]})))
            if shown.get("layer"):
                made.append({"id": shown["layer"]["id"], "name": shown["layer"]["name"]})
                notes += [f"{shown['layer']['id']}: {x}" for x in _unlike(action, shown["layer"])]
        now["events"] = now["events"][-MAX_EVENTS:]
        _write(folder / COMP, comp)
        _write(folder / LIVE, now)
    return {"done": len(actions) - len(problems), "problems": problems, "layers": list({m["id"]: m for m in made}.values()), "seq": now["seq"],
            **({"ignored": list(dict.fromkeys(notes))[:20]} if notes else {})}


# ---------- ideas: Orion asks, the user decides ----------

def add_idea(folder: Path, text, by: str = "You", options=None, effect: str = "") -> dict:
    text = " ".join(str(text or "").split())[:400]
    if len(text) < 4:
        raise ValueError("write the idea in a few words")
    options = [str(o)[:60] for o in options if str(o).strip()][:4] if isinstance(options, list) else []
    items = ideas(folder)
    idea = {"id": uuid.uuid4().hex[:8], "text": text, "by": by, "options": options, "status": "open", "answer": "", "at": time.time()}
    if effect:
        idea["effect"] = effect
    _write(folder / IDEAS, [*items, idea][-100:])
    return idea


def answer_idea(folder: Path, ref: str, answer: str, yes: bool) -> dict:
    """Only the studio's own route calls this: it is the user's decision, not an agent's."""
    with locked(folder):
        items = ideas(folder)
        idea = next((i for i in items if i["id"] == ref), None)
        if not idea:
            raise ValueError("that idea is gone")
        idea.update(status="approved" if yes else "declined", answer=str(answer or "")[:400])
        if idea.get("effect"):
            settle_effect(idea["effect"], yes)
        _write(folder / IDEAS, items)
        return idea


# ---------- from the cut editor ----------

def from_timeline(timeline: dict) -> list[dict]:
    """The cut editor's timeline as actions that add the same things as layers, bottom first."""
    import video_studio

    data = video_studio.clean(timeline)
    w, h, tracks = data["width"], data["height"], data["tracks"]
    unit = min(w, h) / 1080
    ends = [0.2]
    add = []
    for clip in tracks["audio"]:
        end = clip["start"] + clip["out"] - clip["in"]
        ends.append(end)
        add.append({"type": "audio", "src": clip["src"], "start": clip["start"], "end": end, "in": clip["in"], "volume": clip["volume"] * 100})
    for clip in tracks["video"]:
        end = clip["start"] + (clip["out"] - clip["in"]) / clip["speed"]
        ends.append(end)
        still = Path(clip["src"]).suffix.lower() in video_studio.KINDS["image"]
        layer = {"type": "image" if still else "video", "src": clip["src"], "start": clip["start"], "end": end}
        if not still:
            layer.update({"in": clip["in"], "speed": clip["speed"], "volume": clip["volume"] * 100})
        if clip["transition"] != "none":
            layer["motion"] = {"slide-left": "slide-left", "slide-right": "slide-right", "slide-up": "rise", "zoom": "zoom"}.get(clip["transition"], "fade")
        if clip["look"] != "none":
            layer["fx"] = [{"type": "cinematic"} if clip["look"] == "cinematic" else {"type": "color", "v": {"saturation": 0 if clip["look"] == "mono" else 1.2}}]
        add.append(layer)
    for clip in tracks["elements"]:
        ends.append(clip["start"] + clip["duration"])
        add.append({"type": "image", "src": clip["src"], "start": clip["start"], "end": ends[-1], "width": clip["width"] * w,
                    "x": clip["x"] * w, "y": clip["y"] * h, "motion": clip["anim"] if clip["anim"] in MOTIONS else "none",
                    "loop": "float" if clip["anim"] == "float" else "none"})
    for clip in tracks["titles"]:
        ends.append(clip["start"] + clip["duration"])
        add.append({"type": "text", "text": clip["text"], "start": clip["start"], "end": ends[-1], "size": clip["size"] * unit,
                    "x": clip["x"] * w, "y": clip["y"] * h, "color": clip["color"],
                    "anim": clip["anim"] if clip["anim"] in TEXT_ANIMS else "fade" if clip["anim"] != "none" else "none"})
    for layer in add:
        layer.setdefault("name", Path(layer["src"]).stem if layer.get("src") else layer["text"][:40])
    return [{"op": "comp", "width": w, "height": h, "fps": data["fps"], "seconds": max(ends)}, *({"op": "add", "layer": x} for x in add)]


def guide() -> str:
    shelves: dict[str, list[str]] = {}
    for name, fx in effects().items():
        shelves.setdefault(fx["shelf"], []).append(name + "(" + ", ".join(fx["params"]) + ")")
    own = "\n".join(f"- {kind}: {', '.join([*OWN[kind], *COLOURS.get(kind, {})]) or 'no extra fields'}" for kind in TYPES)
    return f"""Omni Studio composition: layers[0] is on top. x,y are pixels of the layer's centre (for text too: align only lines up its rows, so text 800 wide at x 110 is cut off), z is depth (away is positive), times are seconds, scale/opacity are 0-100.
Every layer: name, start, end, x, y, z, rx, ry, rz, scale, opacity, visible, three (true = real 3D, seen by the camera), shadow, blend, parent, motion, motionOut, loop.
Layer types and their own fields:
{own}
Text also takes text, font, align, anim, animOut, by (letter/word/line). Shape takes kind and points [[x,y],...] for a path. image/video/audio/model need src.
Actions: {{"op":"comp","width","height","fps","seconds","background","blur"}}, {{"op":"add","layer":{{...}},"index":0}}, {{"op":"set","id","set":{{...}}}},
 {{"op":"key","id","prop":"x","keys":[[seconds,value,ease],...]}}, {{"op":"fx","id","type":"glow","v":{{"amount":1.5}}}}, {{"op":"unfx","id","type"}},
 {{"op":"order","id","index"}}, {{"op":"remove","id"}}, {{"op":"say","text"}}, {{"op":"ask","question","options":[...]}},
 {{"op":"effect","name","label","mix":[{{"type":"glow","v":{{"amount":1.5}}}},...]}} (a new effect made of existing ones: works everywhere, prefer it),
 {{"op":"effect","name","label","params":{{"amount":[1,0,4],"tone":"#ffaa00"}},"body":"vec4 fx(vec2 uv){{...}}"}} (a new effect in GLSL: needs a graphics card; studio_look tells you if it cannot be drawn. Using the same name again improves it).
Ease (third item of a key, optional) is how it moves from that key to the next: {', '.join(EASE_NAMES)}, or [x1,y1,x2,y2] as in CSS cubic-bezier. Things arriving: out or snap. Things leaving: in. Moving across: inout or whip. Playful: back, spring, bounce. Cuts and counters: hold. Only steady camera drifts and turning are linear.
Matte: "matte": id of another layer makes this layer show only where that one is (picture inside text, a wipe drawn by a shape). matteBy: alpha, alpha-out (everywhere except there), luma (where it is bright), luma-out. The matte itself is not drawn.
Time remapping: keys on a video's "in" are the second of the clip seen at that moment, so [[0,0],[1,0.5],[2,4]] is slow, then fast. Equal values freeze it, falling values play it backwards. Such a clip is exported without its own sound.
Motion blur: {{"op":"comp","blur":180}} blurs what moves in the exported film, as a camera does (180 = film look, 0 = off). The live preview stays sharp.
A model made with studio_blender output "live" is a real 3D object: turn it with rx, ry, rz, take it apart with explode (0 whole, 100 apart), open its lid or door with open, and make it appear with build 0 to 100 (buildBy pixels, scan or dissolve). All of these take keys.
id is a layer id or its exact name. Give layers ids so you can refer to them later.
anim: {', '.join(TEXT_ANIMS)}
motion/motionOut: {', '.join(MOTIONS)}   loop: {', '.join(LOOPS)}
blend: {', '.join(CHOICES['blend'])}
Effects:
""" + "\n".join(f"- {shelf}: {', '.join(names)}" for shelf, names in shelves.items())


def main(argv: list[str]) -> int:
    agent = "Orion"
    if "--as" in argv[:-1]:
        at = argv.index("--as")
        agent = argv[at + 1]
        argv = argv[:at] + argv[at + 2:]
    folder = Path.cwd()
    try:
        match argv:
            case ["show"]:
                out = load(folder)
            case ["guide"]:
                print(guide())
                return 0
            case ["act", file]:
                data = json.loads(sys.stdin.read() if file == "-" else Path(file).read_text(encoding="utf-8-sig"))
                out = act(folder, data.get("actions") if isinstance(data, dict) else data, agent)
            case ["look"]:
                import omni_tools

                print(omni_tools.look(folder, agent)[0])
                return 0
            case ["model", picture, *mode]:
                import omni_model

                made = omni_model.build(folder, folder / picture, mode[0] if mode else "extrude")
                out = {**act(folder, [{"op": "add", "layer": {"type": "model", "src": made["src"], "name": Path(picture).stem}}], agent), **made}
            case _:
                print(__doc__)
                return 2
    except (ValueError, OSError) as exc:
        print(f"error: {exc}")
        return 1
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main(sys.argv[1:]))
