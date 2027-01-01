"""Omni Studio's Blender core: turns a picture into a real 3D mesh, or brings in a 3D file."""
from __future__ import annotations

import json
import math
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path

import capabilities
import media_tools
import omni
import video_studio

SCRIPT = Path(__file__).resolve().parent / "blender" / "omni_mesh.py"
FILES = {".glb", ".gltf", ".obj", ".stl", ".fbx"}
_QUIET = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _reason(said: list[str]) -> str:
    """The line that says what went wrong: Blender's own last words, "Error: script failed", never do."""
    told = [x for x in said if re.match(r"\w*(Error|Exception)\b", x) and "script failed" not in x]
    return told[-1] if told else said[-1] if said else "no output"


def blender() -> str:
    said = capabilities.need("blender")
    if not said.startswith("Found"):
        raise ValueError("Blender is not installed. Ask Orion to install it, then try again.")
    return said.split(": ", 1)[1]


def build(folder: Path, source: Path, mode: str = "extrude", depth: float = 0.14) -> dict:
    """{src, blend, triangles}: src is the mesh the studio shows, blend is the same model as a Blender file."""
    source = Path(source).resolve()
    kind = source.suffix.lower()
    if kind in FILES:
        mode = "import"
    elif kind not in video_studio.KINDS["image"] or mode not in ("extrude", "relief"):
        raise ValueError("give a picture (extrude or relief) or a glb, gltf, obj, stl or fbx file")
    if not source.is_file():
        raise ValueError(f"file not found: {source.name}")
    name = (re.sub(r"[^\w-]+", "-", source.stem)[:40].strip("-") or "model") + "-" + uuid.uuid4().hex[:4]
    out = folder / "omni" / "models" / f"{name}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    blend = out.with_suffix(".blend")
    depth = min(1.0, max(0.01, float(depth)))
    with tempfile.TemporaryDirectory(prefix="orion-mesh-") as work:
        job = Path(work) / "job.json"
        job.write_text(json.dumps({"src": source.as_posix(), "out": out.as_posix(), "name": name, "mode": mode,
                                   "depth": depth, "bevel": min(0.012, depth / 4), "blend": str(blend)}), encoding="utf-8")
        done = subprocess.run([blender(), "--background", "--factory-startup", "--disable-autoexec", "--python-exit-code", "3",
                               "--python", str(SCRIPT), "--", str(job)], capture_output=True, timeout=300, creationflags=_QUIET)
    if done.returncode or not out.is_file():
        lines = (done.stdout + done.stderr).decode("utf-8", "replace").strip().splitlines()
        raise ValueError(f"Blender could not build it: {_reason(lines)[:300]}")
    return {"src": out.relative_to(folder).as_posix(), "blend": blend.relative_to(folder).as_posix() if blend.is_file() else "",
            "triangles": json.loads(out.read_text(encoding="utf-8"))["triangles"], "mode": mode}


# ---------- whole scenes ----------
SCENE = Path(__file__).resolve().parent / "blender" / "omni_scene.py"
OUTPUTS = ("film", "still", "live")


def _font(folder: Path, name) -> str:
    fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    if not name:
        return str(fonts / "segoeuib.ttf") if (fonts / "segoeuib.ttf").is_file() else ""
    path = (folder / str(name)).resolve()
    if path.is_relative_to(folder.resolve()) and path.is_file():
        return str(path)
    wanted = re.sub(r"[^a-z0-9]", "", str(name).lower())
    for file in sorted(fonts.glob("*.[to]tf")) if fonts.is_dir() else []:
        if re.sub(r"[^a-z0-9]", "", file.stem.lower()) == wanted:
            return str(file)
    return _font(folder, None)


KNOWN = ("cube sphere ico cylinder cone torus plane floor text logo picture form file panel group cyc heart helix dna curve scatter pour liquid steam bowl cup plate vase lathe").split()
SAME = {"box": "cube", "ball": "sphere", "icosphere": "ico", "tube": "cylinder", "ring": "torus", "ground": "floor", "smoke": "steam", "mist": "steam", "empty": "group", "glb": "file", "gltf": "file", "image": "picture", "mug": "cup", "glass": "cup", "dish": "plate", "fluid": "liquid"}
LIQUIDS = ("water milk cream coffee espresso tea juice wine beer oil honey syrup caramel chocolate paint lava sauce ink").split()


def _camera(asked: dict) -> dict:
    """The camera as the scene wants it. Models also write it as an object, or put a whole move under "at"."""
    cam = dict(asked["camera"]) if isinstance(asked.get("camera"), dict) else {}
    for o in asked.get("objects") or []:
        if isinstance(o, dict) and str(o.get("type")).lower() == "camera":
            cam.update({k: v for k, v in o.items() if k not in ("id", "type")})
    for k in ("at", "look", "lens"):
        v = cam.get(k)
        if isinstance(v, list) and v and isinstance(v[0], list) and len(v[0]) == 2:   # [[seconds, value], ...]
            cam["keys"], cam[k] = {**(cam.get("keys") or {}), k: v}, v[0][1]
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    place = lambda v: isinstance(v, list) and len(v) == 3 and all(map(number, v))
    for k, v in list(cam["keys"].items() if isinstance(cam.get("keys"), dict) else ()):   # a fixed value written among the moves: it stays fixed
        good = number if k == "lens" else place
        moves = [m for m in v if isinstance(m, list) and len(m) == 2 and number(m[0]) and good(m[1])] if isinstance(v, list) and not place(v) else []
        if moves:
            cam["keys"] = {**cam["keys"], k: moves}
            continue
        cam["keys"] = {n: m for n, m in cam["keys"].items() if n != k}
        still = v if good(v) else next((m for m in v if good(m)), None) if isinstance(v, list) else None
        if still is not None and k in ("at", "look", "lens"):
            cam[k] = still
    return cam


def _in_picture(eye, look, lens: float, frame, points) -> float:
    """How much of some points the camera sees, 0 to 1."""
    ahead = [b - a for a, b in zip(eye, look)]
    long = math.hypot(*ahead) or 1e-6
    ahead = [v / long for v in ahead]
    flat = math.hypot(ahead[0], ahead[1]) or 1e-6
    side = [ahead[1] / flat, -ahead[0] / flat, 0.0]
    up = [side[1] * ahead[2] - side[2] * ahead[1], side[2] * ahead[0] - side[0] * ahead[2], side[0] * ahead[1] - side[1] * ahead[0]]
    w, h = frame
    tall = 12 / lens if h > w else 18 / lens * h / w
    seen = 0
    for p in points:
        way = [b - a for a, b in zip(eye, p)]
        deep = sum(a * b for a, b in zip(way, ahead))
        seen += deep > .01 and abs(sum(a * b for a, b in zip(way, up))) <= deep * tall and abs(sum(a * b for a, b in zip(way, side))) <= deep * tall * w / h
    return seen / len(points)


def merged(folder: Path, args: dict) -> dict:
    """The scene to build. A name that exists is changed: objects are matched by id, everything else is replaced."""
    asked = args.get("scene") if isinstance(args.get("scene"), dict) else args
    name = re.sub(r"[^\w-]+", "-", str(asked.get("name") or "scene"))[:40].strip("-").lower() or "scene"
    kept = folder / "omni" / "renders" / name / "scene.json"
    old = json.loads(kept.read_text(encoding="utf-8")) if kept.is_file() else {"objects": []}
    if camera := _camera(asked):
        asked = {**asked, "camera": camera}
    objects = [o for o in asked.get("objects") or [] if isinstance(o, dict) and str(o.get("type")).lower() != "camera"]
    gone = {str(x) for x in asked.get("remove") or []}
    items = [o for o in old["objects"] if o.get("id") not in gone and o.get("type") in KNOWN]   # what could never be built must not break every later try
    before = {o["id"] for o in items}
    for i, o in enumerate(objects):
        o = {**o, "id": re.sub(r"[^\w -]+", "", str(o.get("id") or f"{o.get('type') or 'object'}-{i + 1}"))[:40]}
        same = next((x for x in items if x["id"] == o["id"]), None)
        if same:
            same.update(o)
        else:
            items.append(o)
    for o in items:
        said, shape = str(o.get("type")).lower(), str(o.get("shape") or "").lower()
        if said in LIQUIDS or said == "pour" and shape in (*LIQUIDS, "liquid", "fluid"):   # "milk" is a liquid of that kind, however it is asked for
            o.update(type="liquid", liquid=o.get("liquid") or (said if said in LIQUIDS else shape if shape in LIQUIDS else "water"))
            o.pop("shape", None)
        o["type"] = SAME.get(str(o.get("type")).lower(), o.get("type"))
        if o["type"] not in KNOWN:   # said before anything is saved or rendered
            raise ValueError(f"object {o['id']}: there is no type \"{o['type']}\". Types: {' '.join(KNOWN)}. Lights go in \"lights\", the camera in \"camera\".")
    if not items:
        raise ValueError("a scene needs objects")
    if len(items) > 160:
        raise ValueError("at most 160 objects; use copies or scatter for many of the same")
    comp = omni.load(folder)
    spec = {**old, **{k: v for k, v in asked.items() if k not in ("objects", "remove", "agent", "scene")}, "name": name, "objects": items}
    n = omni.number
    if not isinstance(asked.get("only"), list) or not asked["only"]:   # a look at a few moments must not cut the next full render short
        spec.pop("only", None)
    spec.pop("kept_objects", None)
    if objects and len(objects) > 1 and (left := sorted(before - {re.sub(r"[^\w -]+", "", str(o.get("id") or ""))[:40] for o in objects})):
        spec["kept_objects"] = left
    spec["title"] = str(spec.get("title") or name.replace("-", " "))[:60]
    spec["output"] = spec.get("output") if spec.get("output") in OUTPUTS else "film"
    spec["seconds"] = n(spec.get("seconds"), min(comp["seconds"], 6), .2, 30)
    spec["fps"] = int(n(spec.get("fps"), min(comp["fps"], 30), 1, 60))
    spec["start"] = n(spec.get("start"), 0, 0, 600)
    most = 3840 if spec.get("full_size") is True and spec.get("quality") != "draft" else 1920   # 4K is slow, so it is asked for
    scale = min(1, most / max(comp["width"], comp["height"])) * (.5 if spec.get("quality") == "draft" else 1)
    spec["size"] = [int(comp["width"] * scale) // 2 * 2, int(comp["height"] * scale) // 2 * 2]
    if spec["output"] == "film" and spec["seconds"] * spec["fps"] > 900:
        raise ValueError("a film can have at most 900 frames; use fewer seconds or a lower fps")
    if spec.get("background") and not omni._HEX.fullmatch(str(spec["background"])):
        raise ValueError("background must be #rrggbb")
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text(json.dumps(spec, indent=1, ensure_ascii=False), encoding="utf-8")
    return spec


def _inside(folder: Path, src) -> str:
    path = (folder / str(src or "")).resolve()
    if not path.is_relative_to(folder.resolve()) or not path.is_file():
        raise ValueError(f"not a file in this project: {src}")
    return str(path)


def _maps(folder: Path, src) -> dict:
    """The surface maps that picture_layers wrote beside a layer."""
    path = Path(_inside(folder, src))
    if path.suffix.lower() != ".png" or not path.with_name(f"{path.stem}-height.png").is_file():
        raise ValueError(f"{path.name} is not a layer yet: take the picture apart with studio_layers first, then use the objects it returns")
    return {kind: Path(_inside(folder, path.with_name(f"{path.stem}-{kind}.png"))).as_posix() for kind in ("color", "height", "normal", "rough")}


VESSELS = {"bowl": (.5, .17), "cup": (.44, .33), "plate": (.5, .03), "vase": (.2, .19), "lathe": (.4, .15)}   # one unit wide: the opening's radius, what it holds
POURED = {"bean": {"kind": "lacquer", "color": "#3b1d0e"}, "coin": {"kind": "satin_gold"}, "pebble": {"kind": "concrete"}, "cube": {"kind": "wood"}}


_TABLE = re.compile(r"\b(?:table|desk|counter|tabletop|surface|ground|floor)", re.I)
_SPOUT = re.compile(r"spout|nozzle|\btap\b|faucet|pourer|stream", re.I)


def sensible(job: dict) -> list[str]:
    """What a stage hand puts right before the camera runs: the settings any model forgets when things fall. Changes the job, returns what it did.
    An object with "exact":true is left as it is."""
    num = lambda v, usual: float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else usual
    spot = lambda o: [num(v, 0.0) for v in o["at"][:3]] if isinstance(o.get("at"), list) and len(o["at"]) >= 3 else None
    wide = lambda o: max((abs(num(v, 1.0)) for v in o["scale"]), default=1.0) if isinstance(o.get("scale"), list) else abs(num(o.get("scale"), 1.0))
    things, did = [o for o in job.get("objects") or [] if isinstance(o, dict)], []
    kind = lambda o: str((o.get("physics") or {}).get("type") or "fall") if isinstance(o.get("physics"), dict) else str(o.get("physics") or "")
    wet = [o for o in things if o.get("type") == "liquid"]
    if wet and not any(o.get("type") in VESSELS for o in things) and not any(w.get("into") or w.get("exact") for w in wet):
        things.append({"id": "glass", "type": "cup", "at": [0, 0, (spot(next((o for o in things if o.get("type") == "floor"), {})) or [0, 0, 0])[2]], "scale": 2, "material": {"kind": "glass"}})
        job["objects"].append(things[-1])
        did.append(f"a glass is there to hold the {wet[0].get('liquid') or 'water'}")
    cups = [o for o in things if o.get("type") in VESSELS]
    for o in things:   # a table is what the glass stands on, not a board standing behind it
        if wet and len(cups) == 1 and o.get("type") in ("panel", "plane", "cube") and not o.get("exact") and not o.get("keys") and _TABLE.search(f"{o.get('id')} {o.get('name') or ''}") and not any(x.get("type") == "floor" for x in things):
            keep = {k: o[k] for k in ("id", "name", "material") if k in o}
            o.clear()
            o.update(keep, type="floor", at=[0, 0, (spot(cups[0]) or [0, 0, 0])[2]])
            did.append(f"{o['id']} is now a surface under the {cups[0]['type']}, not an upright board")
    for o in [o for o in things if wet and not o.get("exact") and o.get("type") not in ("liquid", "pour", "cup", "floor", "group", "text") and _SPOUT.search(str(o.get("id")))]:
        if not any(w.get("at") for w in wet):
            things.remove(o)
            job["objects"].remove(o)
            did.append(f"{o.get('id')} is left out: the stream comes from above the picture by itself")
    for o in wet:
        if o.get("pour") is False and not o.get("exact") and re.search(r"\bpour|\bfill(?:s|ing)\b|صب|يملا|تملا", f"{job.get('title')} {job.get('name')}", re.I) and not any(kind(x) in ("fall", "falls", "active", "dynamic") for x in things):
            o.pop("pour"), o.pop("full", None)
            o.setdefault("fill", .9)
            did.append(f"{o.get('id') or 'the liquid'} now really pours and fills the glass: \"pour\":false showed one that is full from the start")
        if o.get("pour") is not False and "to" not in o and not o.get("exact") and job.get("output") == "film":
            o["to"] = round(num(o.get("from"), 0) + .7 * max(1.0, num(job.get("seconds"), 4) - num(o.get("from"), 0)), 2)
    if wet and job.get("lights") in (None, "", "soft"):   # one large weak light leaves white milk grey
        job["lights"] = "softbox"
        did.append("the light is the softbox set, so the liquid looks clean and not grey")
    if len(wet) > 1:
        did.append("NOTE two liquids do not mix with each other: show the second one as \"full\" from the start, or in its own shot")
    pours = [o for o in things if o.get("type") in ("pour", "liquid")]
    floors, moving = [o for o in things if o.get("type") == "floor"], bool(pours or any(kind(o) in ("fall", "falls", "active", "dynamic", "cloth") for o in things))
    stands = [o for o in things if o.get("type") in VESSELS and not o.get("parent") and not o.get("exact")]
    if pours and len(stands) == 1 and not floors and job.get("background") and not any(o.get("type") == "cyc" for o in things):
        floors = [{"id": "floor", "type": "floor", "at": [0, 0, (spot(stands[0]) or [0, 0, 0])[2]]}]
        job["objects"].append(floors[0])
        did.append(f"a floor in the background's colour is under the {stands[0]['type']}")
    ground = (spot(floors[0]) or [0, 0, 0])[2] if floors else None
    back = str(job.get("background") or "")
    if re.fullmatch(r"#[0-9a-fA-F]{6}", back):
        for o in floors:
            if not o.get("material"):   # a grey floor under a dark wall looks like an unfinished scene
                o["material"] = {"color": "#" + "".join(f"{round(c + (255 - c) * .06):02x}" for c in bytes.fromhex(back[1:])), "rough": .35}
    vessels = [o for o in things if o.get("type") in VESSELS and not o.get("parent")]
    for o in vessels:
        at = spot(o) or [0.0, 0.0, 0.0]
        if o.get("exact"):
            continue
        if moving and "physics" not in o:
            o["physics"] = "solid"
        line = o.get("profile")
        if o["type"] != "lathe" and isinstance(line, list) and len(line) > 1 and all(isinstance(p, list) and p and isinstance(p[0], (int, float)) for p in line) and line[-1][0] < .5 * max(p[0] for p in line):
            del o["profile"]
            did.append(f"{o.get('id') or o['type']}: the usual {o['type']} shape is used, because the given profile closed over the top")
        under = any(x is not o and x.get("type") not in ("floor", "cyc", "steam", "pour", "liquid", "scatter", "text", "group") and (p := spot(x) or [0, 0, 0])[2] < at[2] and math.dist(p[:2], at[:2]) < wide(x) + wide(o) / 2 for x in things)
        if moving and ground is not None and 0 < at[2] - ground <= 1 and not under and not o.get("keys") and not o.get("turn"):
            for x in things:   # what hangs over it comes down with it
                if x.get("type") == "steam" and (p := spot(x)) and math.dist(p[:2], at[:2]) < wide(o):
                    x["at"] = [p[0], p[1], p[2] - (at[2] - ground)]
            did.append(f"{o.get('id') or o['type']} stands on the floor (it was {at[2] - ground:g} above it)")
            o["at"] = [at[0], at[1], ground]
    for o in wet:
        cup = next((v for v in vessels if v.get("id") == o.get("into")), vessels[0] if vessels else None)
        if cup is None or o.get("exact") or not (p := spot(o)):
            continue
        home, rim = spot(cup) or [0.0, 0.0, 0.0], VESSELS[cup["type"]][0] * wide(cup)
        if math.dist(p[:2], home[:2]) > .7 * rim:
            o["at"] = [home[0], home[1], p[2]]
            did.append(f"{o.get('id') or 'the liquid'} now runs into the middle of the {cup['type']}")
    for o in pours:
        if o["type"] == "liquid":
            continue
        if not o.get("material") and not o.get("of"):
            o["material"] = dict(POURED.get(str(o.get("shape") or "bean"), {"color": "#c9ced6"}))
        if len(vessels) != 1 or o.get("exact"):
            continue
        bowl, name = vessels[0], str(o.get("id") or "the pour")
        at, home, size = spot(o) or [0.0, 0.0, 4.0], spot(bowl) or [0.0, 0.0, 0.0], wide(bowl)
        rim, holds = VESSELS[bowl["type"]][0] * size, VESSELS[bowl["type"]][1] * size ** 3
        area = o["area"] if isinstance(o.get("area"), list) and o["area"] else [o.get("area")]
        opening = max(num(v, .6) for v in area)
        if math.dist(at[:2], home[:2]) > max(.05, rim - opening / 2) or "at" not in o:
            did.append(f"{name} now falls into the middle of the {bowl['type']}")
            o["at"] = [home[0], home[1], at[2] if at[2] > home[2] + size * .6 else home[2] + size * .6 + 2]
        if opening > rim * 1.3:
            did.append(f"{name}: the stream is now {rim * 1.1:.2g} wide, so it fits the {bowl['type']}")
            o["area"] = round(rim * 1.1, 3)
        count, given = max(1.0, num(o.get("count"), 80)), o.get("size")
        low, high = (num(given[0], .2), num(given[1], .22)) if isinstance(given, list) and len(given) == 2 else (num(given, .22),) * 2
        now = count * .3 * ((low + high) / 2) ** 3 / max(holds, 1e-6)   # how full it gets
        if count >= 40 and now < .12 and high > 0:
            more = min((.35 / now) ** (1 / 3), .17 * size / high)
            if more > 1.1:
                o["size"] = [round(low * more, 3), round(high * more, 3)]
                did.append(f"{name}: the {count:g} pieces are now {o['size'][0]} to {o['size'][1]} in size, so they fill the {bowl['type']}")
    cam = job["camera"] if isinstance(job.get("camera"), dict) else {}
    if pours and len(vessels) == 1 and not cam.get("exact") and not (cam.get("keys") or {}).get("at"):
        bowl = vessels[0]
        home, size, eye = spot(bowl) or [0.0, 0.0, 0.0], wide(bowl), spot(cam)
        rim = home[2] + {"bowl": .38, "cup": .8, "plate": .09, "vase": 1.0}.get(bowl["type"], .4) * size
        if eye is None:   # framed on the vessel, which fills over half of an upright frame
            w, h = job.get("size") or (1080, 1920)
            tall = h > w and bowl["type"] in ("cup", "vase")   # its foot must be in the picture too
            far = size / (.6 if tall else .83 if h > w else .32) / (2 * (12 if h > w else 18) / max(8.0, num(cam.get("lens"), 50)) * (w / h if h > w else 1))   # an upright frame uses the sensor's 24 mm
            job["camera"] = {**cam, "at": [home[0], round(home[1] - far * .88, 2), round(rim + far * (.38 if tall else .47), 2)], "look": cam.get("look") or [home[0], home[1], round(rim + (.1 if tall else .25) * size, 2)]}
            did.append(f"the camera looks down into the {bowl['type']}, so what is in it is seen")
        elif (flat := math.dist(eye[:2], home[:2])) > .5 * size and eye[2] - rim < .25 * flat:   # level with the rim: what lands inside is hidden
            made_of = bowl.get("material")
            clear = str(made_of.get("kind") if isinstance(made_of, dict) else made_of) in ("glass", "frosted", "crystal")
            steep = .75 if bowl["type"] == "cup" and not clear and any(o["type"] == "liquid" for o in pours) else .45   # a liquid rising in a deep cup that is not glass is seen only from higher up
            job["camera"] = {**cam, "at": [eye[0], eye[1], round(rim + steep * flat, 2)]}
            did.append(f"the camera is higher, so it sees into the {bowl['type']}")
    cam = job["camera"] if isinstance(job.get("camera"), dict) else {}
    if pours and len(vessels) == 1 and not cam.get("exact"):   # the glass is the film: it has to be in the picture all the time
        bowl, moves = vessels[0], cam.get("keys") if isinstance(cam.get("keys"), dict) else {}
        home, size, frame = spot(bowl) or [0.0, 0.0, 0.0], wide(bowl), job.get("size") or (1080, 1920)
        high, out = {"bowl": .38, "cup": .8, "plate": .09, "vase": 1.0}.get(bowl["type"], .4) * size, VESSELS[bowl["type"]][0] * size
        edge = [[home[0] + out * math.cos(a), home[1] + out * math.sin(a), home[2] + z] for z in (0.0, high) for a in (i * math.pi / 4 for i in range(8))]
        eyes = [list(m[1]) for m in moves.get("at") or []] or [spot(cam)]
        looks_at = [list(m[1]) for m in moves.get("look") or []] or [cam["look"] if isinstance(cam.get("look"), list) else [home[0], home[1], home[2] + high / 2]]
        lens = max([num(m[1], 50) for m in moves.get("lens") or []] or [num(cam.get("lens"), 50)])
        core = [[home[0], home[1], home[2] + high * part] for part in (0, .5, 1)]   # a tight close-up is a choice; losing the foot, the middle or the opening is not
        if all(eyes) and any(_in_picture(e, l, lens, frame, core) < 1 or _in_picture(e, l, lens, frame, edge) < .4 for e in eyes for l in looks_at):
            middle, new = [home[0], home[1], round(home[2] + high * .75, 2)], []
            for e in eyes:
                away = [a - b for a, b in zip(e, middle)]
                if math.hypot(*away) < .5 * size:
                    away = [0.0, -2.2 * size, .9 * size]
                for _ in range(40):
                    if _in_picture([a + b for a, b in zip(middle, away)], middle, lens, frame, edge) >= 1:
                        break
                    away = [v * 1.08 for v in away]
                new.append([round(a + b * 1.12, 2) for a, b in zip(middle, away)])
            cam = {**cam, "look": middle, "keys": {k: v for k, v in moves.items() if k != "look"}}
            if moves.get("at"):
                cam["keys"]["at"] = [[m[0], e] for m, e in zip(moves["at"], new)]
            else:
                cam["at"] = new[0]
            job["camera"] = cam
            did.append(f"the camera now keeps the whole {bowl['type']} in the picture; it was partly outside")
    for o in things:
        if o.get("type") == "steam" and pours and not o.get("exact") and "from" not in o:
            o["from"] = max(0.0, num(pours[0].get("to"), 1.5) - .3)   # it rises from what has landed
        if o.get("type") == "steam" and len(vessels) == 1 and not o.get("exact"):
            home, size = spot(vessels[0]) or [0.0, 0.0, 0.0], wide(vessels[0])
            p, deep = spot(o), .22 * size
            if p is None or math.dist(p[:2], home[:2]) < size and p[2] > home[2] + .45 * size:
                o["at"] = [home[0], home[1], home[2] + deep]
    return did


def scene(folder: Path, spec: dict, step, cancelled=None) -> dict:
    """Build and render. step(done, picture, words) is called for each thing worth showing. Returns {src, type, blend}."""
    name, run = spec["name"], uuid.uuid4().hex[:4]
    home = folder / "omni" / "renders" / name
    work = home / "previews" / run   # the media list skips folders called previews
    work.mkdir(parents=True, exist_ok=True)
    blend = home / f"{name}.blend"
    out = folder / "omni" / "models" / f"{name}-{run}.json" if spec["output"] == "live" else home / f"{name}-{run}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    job = json.loads(json.dumps(spec))
    put_right = sensible(job)
    if job.get("kept_objects"):
        put_right.append("still in this scene from before: " + ", ".join(job["kept_objects"][:12]) + " (take out with \"remove\":[ids])")
    for o in job["objects"]:
        if o.get("type") in ("picture", "logo", "file"):
            o["src"] = _inside(folder, o.get("src"))
            if Path(o["src"]).suffix.lower() not in (FILES if o["type"] == "file" else video_studio.KINDS["image"]):
                raise ValueError(f"{o['type']} cannot use {Path(o['src']).name}")
        if o.get("type") == "form":
            o["maps"] = _maps(folder, o.get("src"))
        if o.get("type") == "text":
            o["font"] = _font(folder, o.get("font"))
        for key in ("material", "material2"):
            if isinstance(o.get(key), dict) and o[key].get("picture"):
                o[key]["picture"] = _inside(folder, o[key]["picture"])
    job["show_building"] = not any(home.glob(f"{name}-*.*"))   # the parts arriving are shown once, not on every correction
    job.update(out=out.as_posix(), file=f"{name}-{run}", work=work.as_posix(), blend=str(blend))
    (work / "job.json").write_text(json.dumps(job), encoding="utf-8")
    faults: list[str] = []   # measured: what is not in the picture
    total, last, tail, notes, first, pace = max(1, round(spec["seconds"] * spec["fps"])), 0.0, [], ["Already corrected before this render, nothing to do: " + "; ".join(put_right) + '. Give an object "exact":true to keep your own numbers.'] if put_right else [], None, ""
    proc = subprocess.Popen([blender(), "--background", "--factory-startup", "--disable-autoexec", "--python-exit-code", "3", "--python", str(SCENE),
                             "--", str(work / "job.json")], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=_QUIET)
    said: queue.Queue = queue.Queue()

    def read():
        for raw in proc.stdout:
            said.put(raw.decode("utf-8", "replace").strip())
        said.put(None)

    threading.Thread(target=read, daemon=True).start()
    quiet = time.time()
    try:
        while True:
            if cancelled and cancelled():
                raise ValueError("stopped")
            try:
                line = said.get(timeout=.3)
            except queue.Empty:
                if time.time() - quiet > 600:
                    raise ValueError("Blender gave no sign of life for ten minutes") from None
                continue
            if line is None:
                break
            quiet = time.time()
            if line.startswith("ORION step "):
                picture, _, words = line[11:].partition(".png ")
                step(0, Path(picture + ".png").relative_to(folder).as_posix(), words)
            elif line.startswith("ORION frame "):
                number, _, path = line[12:].partition(" ")
                if time.time() - last > 1.5 and Path(path).is_file():   # the newest frame, in the studio, while the rest render
                    last = time.time()
                    first = first or (int(number), last)
                    left = (last - first[1]) / max(1, int(number) - first[0]) * (total - int(number))
                    step(int(number), Path(path).relative_to(folder).as_posix(), f"Rendering frame {number} of {total}" + (f", about {_long(left)} left" if int(number) - first[0] >= 3 else ""))
            elif line.startswith("ORION speed "):
                pace = f"{float(line[12:]):.1f}s a frame here, so all {total} frames of this scene take about {_long(float(line[12:]) * total)} at this quality and size."
            elif line.startswith("ORION fault "):
                faults.append(line[12:][:200])
            elif line.startswith("ORION note "):
                notes.append(line[11:][:300])
            elif line:
                tail = [*tail, line][-60:]
    finally:
        if proc.poll() is None and (cancelled and cancelled() or time.time() - quiet > 600):
            proc.kill()
        proc.wait(timeout=60)
    if not proc.returncode and spec.get("only") and spec["output"] != "live":
        seen = sorted(work.glob("at-*.png"))
        if seen:
            sheet = home / f"{name}-{run}-look.png"
            _side_by_side(seen, sheet)
            return {"src": sheet.relative_to(folder).as_posix(), "type": "image", "blend": blend.relative_to(folder).as_posix(), "work": work, "faults": faults,
                    "notes": [*(f"FAULT, measured: {f}" for f in faults), f"This is a look at {len(seen)} moment(s), {', '.join(p.stem[3:].lstrip('0') or '0' for p in seen)} s, side by side. Judge it, correct it, then send the same name without \"only\" for the whole film.", *([pace] if pace else []), *notes[:3]]}
    if proc.returncode and not spec.get("calm") and any("mantaflow" in t for t in tail):   # the fluid solver can blow up and take Blender with it
        step(0, "", "The liquid was too wild for the solver: once more with smaller steps")
        return scene(folder, {**spec, "calm": True}, step, cancelled)
    if proc.returncode or spec["output"] != "film" and not out.is_file():
        raise ValueError(f"Blender could not build it: {_reason(tail)[:400]}")
    kind = {"live": "model", "still": "image", "film": "video"}[spec["output"]]
    if spec["output"] == "film":
        step(total, "", "Joining the frames")
        out = out.with_suffix(".mp4" if spec.get("background") else ".webm")
        codec = ["-c:v", "libx264", "-crf", "15", "-pix_fmt", "yuv420p", "-movflags", "+faststart"] if spec.get("background") else [
            "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-crf", "20", "-b:v", "0", "-row-mt", "1", "-cpu-used", "4", "-auto-alt-ref", "0"]
        media_tools.run("ffmpeg", "-v", "error", "-y", "-framerate", str(spec["fps"]), "-start_number", "1", "-i", str(work / "f-%04d.png"), *codec,
                        "-g", str(max(1, spec["fps"] // 2)), str(out), timeout=1800)
    return {"src": out.relative_to(folder).as_posix(), "type": kind, "blend": blend.relative_to(folder).as_posix(), "work": work, "notes": [*(f"FAULT, measured: {f}" for f in faults), *notes][:6], "faults": faults}


def _long(seconds: float) -> str:
    return f"{seconds:.0f} s" if seconds < 90 else f"{seconds / 60:.0f} min" if seconds < 5400 else f"{seconds / 3600:.1f} hours"


def _side_by_side(pictures: list[Path], out: Path) -> None:
    import cv2
    import numpy as np

    shots = [cv2.imdecode(np.frombuffer(p.read_bytes(), np.uint8), cv2.IMREAD_UNCHANGED) for p in pictures[:8]]
    share = min(1.0, 1080 / max(shots[0].shape[:2]))
    shots = [cv2.resize(s, None, fx=share, fy=share, interpolation=cv2.INTER_AREA) for s in shots]
    gap = np.zeros((shots[0].shape[0], 12, shots[0].shape[2]), np.uint8)
    row = [x for s in shots for x in (s, gap)][:-1]
    out.write_bytes(cv2.imencode(".png", np.hstack(row))[1].tobytes())


def tidy(work: Path) -> None:
    """The passing pictures of one run are only for watching; an open studio may still be showing the last one for a moment."""
    clock = threading.Timer(90, shutil.rmtree, (work,), {"ignore_errors": True})
    clock.daemon = True
    clock.start()


SCENES = """studio_blender scene: {"name","title","output":"film"|"still"|"live","seconds","fps","start","quality":"draft"|"good"|"best"|"studio","full_size":true (4K, for the last render only),"background":"#rrggbb" (leave out for a transparent layer),
 "palette":["#..."],"lights":"softbox"|"rim"|"hero"|"gallery"|"golden_hour"|"studio"|"neon"|"soft"|"dramatic" or [{"type":"area","at":[x,y,z],"power":800,"color","size" (or [w,h]: a strip light),"keys":{"at","power"}}],"motion_blur":true,
 "camera":{"at","look","lens","orbit":degrees,"blur_background":fstop,"keys":{"at":[[seconds,[x,y,z]]],"look","lens"}} (leave out "at" to frame everything; the camera is never an object), "objects":[...], "remove":[ids]}
Blender's axes: x right, y away, z up; the camera looks along +y; about 4 units fill the frame.
object: {"id","type","at","turn":[degrees],"scale","material","keys":{"at","turn","scale","glow","grow"},"ease":"linear"|"bounce"|"back"|"elastic","spin":[deg/s x,y,z],"parent":id,"bevel","smooth","twist":deg,"wire":thickness,"lumpy":0.2,"cut":id,"copies":{"count","offset","turn"} or {"count","ring":radius}}
PHYSICS (real bodies that hit, pile up and settle; never fake a fall, a pour or a cloth with keys): object "physics":"fall" | "solid" (holds the others: bowl, shelf; a floor is solid by itself) | {"type":"fall","from":seconds it is held,"push":[x,y,z] start speed,"weight","bounce":0-1,"grip":0-1} | {"type":"cloth","pin":"top"|"left"|"corners"|"none","cloth":"silk"|"leather"|"rubber"}. Weight, grip and bounce come from the material. "copies" fall one by one.
 {"id","type":"pour","shape":"bean"|"coin"|"cube"|"sphere"|"pebble" or "of":id of any object,"count":1-400,"size":[min,max],"at":[x,y,z] the spout,"area":width,"from","to"}: a stream that lands on whatever is solid. Scene "physics":{"gravity":1,"slow":2 (slow motion),"wind":[x,y,z] (6 a breeze, 15 strong),"head_start":seconds it has already run}.
 LIQUIDS are really simulated: {"id","type":"liquid","liquid":"water"|"milk"|"cream"|"coffee"|"tea"|"juice"|"wine"|"beer"|"oil"|"honey"|"syrup"|"caramel"|"chocolate"|"paint"|"lava","into":id of the cup or bowl,"from","to": seconds it pours,"fill":0-1 how full it gets,"width":the stream,"color"} (leave "at" out: the spout is then over the cup and above the picture). Already standing in it: "full":0.6,"pour":false. What has "physics":"fall" above it drops in with a splash ("splash":0-2), then sinks or floats.
  It takes 20-90 s once; colour, light and camera changes afterwards reuse it. Glass cups need "material":{"kind":"glass"}. Two liquids do not mix.
 bowl, cup, plate, vase, or lathe with "profile":[[radius,height],...]: real hollow vessels, 1 wide, standing on "at". steam: {"type":"steam","at","size":[width,height],"density":1,"rise":0.7,"from":seconds it starts} for hot food, drinks and mist.
types: cube sphere ico cylinder cone torus plane floor; text(text,font,size,depth,bevel,spacing); logo(src,depth: a picture's outline made solid); picture(src: a flat card, only for screens and labels); form(src,depth: one layer from studio_layers, rebuilt as a solid 3D form that keeps the picture's colours; keys "flap" for wings and leaves, "sway" for tails, hair and flames, each [[seconds,-2..2]]); file(src: glb gltf obj stl fbx);
 panel(size:[w,h],corner,depth,edge: soft edge,facing:"front"|"top"|"side","holes":[{"at":[x,y],"size":[w,h],"corner"}],"taper":[x,y] or "outline":[[x,y],...]: the building block for housings, lids, screens, trays, cards and shields);
 group (nothing itself; other objects name it as "parent" and move together: a lid's group sits on its hinge line); cyc (a seamless studio backdrop); heart; copies {"grid":[x,y,z],"offset":[x,y,z]} for wells, vents and keys;
 helix(radius,height,turns,thickness); dna(radius,height,turns,thickness,rungs,material,material2); curve(points,thickness,closed); scatter(shape,count,area,size:[min,max],drift)
material: "#rrggbb" or {"kind":"plastic"|"metal"|"gold"|"glass"|"glow"|"matte"|"holo"|"skin"|"brushed"(lines:"x"|"y"|"z")|"frosted"|"screen"|"paint","color","color2","rough","metal","glow","opacity","picture"}
high-end kinds (real coats, thin films, light inside the surface, wear): chrome steel gunmetal titanium satin_gold rose_gold copper bronze anodized hammered liquid_metal; crystal ice smoked_glass obsidian; car_paint lacquer enamel pearl iridescent ceramic;
 clay wax jade silicone rubber; velvet fabric leather; carbon marble concrete wood wet_floor. Extra keys: "wear":0-1, "coat":0-1, "grain" (bigger pattern: 2), and on a form "tint":0-1 with "color" or "recolor":true to drop the picture's colour.
"room":"studio"|"interior"|"city"|"night"|"sunrise"|"sunset"|"courtyard"|"forest" is what polished things reflect (the new light sets bring their own), "room_turn":degrees, "ambient_power". "haze":0-1 shows light beams, "bloom":0-1, "exposure":stops, "filmic":true for a cinema look (softer, paler colours; leave it out to keep brand colours true).
Every quality is ray traced on this PC's graphics card, so a draft already shows the true light, reflections and shadows: draft = half size, quick; good = full HD; studio = finished (true colours, bloom). Always judge with "only":[2-4 seconds] first: it answers with the time the whole film will take. Tell the user that time before a 4K render.
reveal, on the scene or one object: {"type":"voxels"|"blocks"|"scan"|"dissolve","from":seconds,"to":seconds,"axis":"x"|"y"|"z"|"-z"|"out","size","count","color","glow","out":true to leave}. voxels: cubes fly in, lock, and the real surface appears.
explode, on the scene: {"keys":[[0,1],[0.4,0.9],[1.2,0]],"stagger":0.04,"last_first":true} with "explode":[x,y,z] on each part: which way and how far it goes when apart (1). Parts come together one after another.
light_up, on an object: {"from","to","axis","color","color2","glow"}: a wave of light through wells, keys or a screen. "ambient":"#hex","ambient_power":0.6 fills the shadows. "only":[seconds] renders just those frames, to judge before the full film.
For a "live" object give a lid's or door's group "opens":[degrees x,y,z] and each part its "explode": the studio layer then has open, explode and build (cubes, scan or noise) as sliders with keys.
film and still become a picture layer; live becomes a real 3D layer you light and move in the studio. The same name again changes that scene: send only the objects that differ.
Leave camera.at out and the camera frames everything for the shape of the video; set it only for a close-up you want. Glass without a background is see-through, so the video shows behind it. Sending the same name again after the video changed shape rebuilds the scene in the new shape.
"""
