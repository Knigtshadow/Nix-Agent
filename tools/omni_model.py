"""Omni Studio's Blender core: turns a picture into a real 3D mesh, or brings in a 3D file."""
from __future__ import annotations

import json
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
        why = next((x for x in reversed(lines) if re.match(r"\w*(Error|Exception)\b", x)), lines[-1] if lines else "no output")
        raise ValueError(f"Blender could not build it: {why[:300]}")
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


def merged(folder: Path, args: dict) -> dict:
    """The scene to build. A name that exists is changed: objects are matched by id, everything else is replaced."""
    asked = args.get("scene") if isinstance(args.get("scene"), dict) else args
    name = re.sub(r"[^\w-]+", "-", str(asked.get("name") or "scene"))[:40].strip("-").lower() or "scene"
    kept = folder / "omni" / "renders" / name / "scene.json"
    old = json.loads(kept.read_text(encoding="utf-8")) if kept.is_file() else {"objects": []}
    objects = [o for o in asked.get("objects") or [] if isinstance(o, dict)]
    gone = {str(x) for x in asked.get("remove") or []}
    items = [o for o in old["objects"] if o.get("id") not in gone]
    for i, o in enumerate(objects):
        o = {**o, "id": re.sub(r"[^\w -]+", "", str(o.get("id") or f"{o.get('type') or 'object'}-{i + 1}"))[:40]}
        same = next((x for x in items if x["id"] == o["id"]), None)
        if same:
            same.update(o)
        else:
            items.append(o)
    if not items:
        raise ValueError("a scene needs objects")
    if len(items) > 160:
        raise ValueError("at most 160 objects; use copies or scatter for many of the same")
    comp = omni.load(folder)
    spec = {**old, **{k: v for k, v in asked.items() if k not in ("objects", "remove", "agent", "scene")}, "name": name, "objects": items}
    n = omni.number
    spec["title"] = str(spec.get("title") or name.replace("-", " "))[:60]
    spec["output"] = spec.get("output") if spec.get("output") in OUTPUTS else "film"
    spec["seconds"] = n(spec.get("seconds"), min(comp["seconds"], 6), .2, 30)
    spec["fps"] = int(n(spec.get("fps"), min(comp["fps"], 30), 1, 60))
    spec["start"] = n(spec.get("start"), 0, 0, 600)
    scale = min(1, 1920 / max(comp["width"], comp["height"])) * (.5 if spec.get("quality") == "draft" else 1)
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
    for o in job["objects"]:
        if o.get("type") in ("picture", "logo", "file"):
            o["src"] = _inside(folder, o.get("src"))
            if Path(o["src"]).suffix.lower() not in (FILES if o["type"] == "file" else video_studio.KINDS["image"]):
                raise ValueError(f"{o['type']} cannot use {Path(o['src']).name}")
        if o.get("type") == "text":
            o["font"] = _font(folder, o.get("font"))
        for key in ("material", "material2"):
            if isinstance(o.get(key), dict) and o[key].get("picture"):
                o[key]["picture"] = _inside(folder, o[key]["picture"])
    job.update(out=out.as_posix(), file=f"{name}-{run}", work=work.as_posix(), blend=str(blend))
    (work / "job.json").write_text(json.dumps(job), encoding="utf-8")
    total, last, tail = max(1, round(spec["seconds"] * spec["fps"])), 0.0, []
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
                    step(int(number), Path(path).relative_to(folder).as_posix(), f"Rendering frame {number} of {total}")
            elif line:
                tail = [*tail, line][-60:]
    finally:
        if proc.poll() is None and (cancelled and cancelled() or time.time() - quiet > 600):
            proc.kill()
        proc.wait(timeout=60)
    if proc.returncode or spec["output"] != "film" and not out.is_file():
        why = next((x for x in reversed(tail) if re.match(r"\w*(Error|Exception)\b", x)), tail[-1] if tail else "no output")
        raise ValueError(f"Blender could not build it: {why[:400]}")
    kind = {"live": "model", "still": "image", "film": "video"}[spec["output"]]
    if spec["output"] == "film":
        step(total, "", "Joining the frames")
        out = out.with_suffix(".mp4" if spec.get("background") else ".webm")
        codec = ["-c:v", "libx264", "-crf", "15", "-pix_fmt", "yuv420p", "-movflags", "+faststart"] if spec.get("background") else [
            "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-crf", "20", "-b:v", "0", "-row-mt", "1", "-cpu-used", "4", "-auto-alt-ref", "0"]
        media_tools.run("ffmpeg", "-v", "error", "-y", "-framerate", str(spec["fps"]), "-start_number", "1", "-i", str(work / "f-%04d.png"), *codec,
                        "-g", str(max(1, spec["fps"] // 2)), str(out), timeout=1800)
    return {"src": out.relative_to(folder).as_posix(), "type": kind, "blend": blend.relative_to(folder).as_posix(), "work": work}


def tidy(work: Path) -> None:
    """The passing pictures of one run are only for watching; an open studio may still be showing the last one for a moment."""
    clock = threading.Timer(90, shutil.rmtree, (work,), {"ignore_errors": True})
    clock.daemon = True
    clock.start()


SCENES = """studio_blender scene: {"name","title","output":"film"|"still"|"live","seconds","fps","start","quality":"draft"|"good"|"best","background":"#rrggbb" (leave out for a transparent layer),
 "palette":["#..."],"lights":"studio"|"neon"|"soft"|"dramatic" or [{"type":"area","at":[x,y,z],"power":800,"color","size","keys":{"at","power"}}],"motion_blur":true,
 "camera":{"at","look","lens","orbit":degrees,"blur_background":fstop,"keys":{"at":[[seconds,[x,y,z]]],"look","lens"}} (leave out "at" to frame everything), "objects":[...], "remove":[ids]}
Blender's axes: x right, y away, z up; the camera looks along +y; about 4 units fill the frame.
object: {"id","type","at","turn":[degrees],"scale","material","keys":{"at","turn","scale","glow","grow"},"ease":"linear"|"bounce"|"back"|"elastic","spin":[deg/s x,y,z],"parent":id,"bevel","smooth","twist":deg,"wire":thickness,"lumpy":0.2,"cut":id,"copies":{"count","offset","turn"} or {"count","ring":radius}}
types: cube sphere ico cylinder cone torus plane floor; text(text,font,size,depth,bevel,spacing); logo(src,depth: a picture's outline made solid); picture(src); file(src: glb gltf obj stl fbx);
 panel(size:[w,h],corner,depth,edge: soft edge,facing:"front"|"top"|"side","holes":[{"at":[x,y],"size":[w,h],"corner"}],"taper":[x,y] or "outline":[[x,y],...]: the building block for housings, lids, screens, trays, cards and shields);
 group (nothing itself; other objects name it as "parent" and move together: a lid's group sits on its hinge line); cyc (a seamless studio backdrop); heart; copies {"grid":[x,y,z],"offset":[x,y,z]} for wells, vents and keys;
 helix(radius,height,turns,thickness); dna(radius,height,turns,thickness,rungs,material,material2); curve(points,thickness,closed); scatter(shape,count,area,size:[min,max],drift)
material: "#rrggbb" or {"kind":"plastic"|"metal"|"gold"|"glass"|"glow"|"matte"|"holo"|"skin"|"brushed"(lines:"x"|"y"|"z")|"frosted"|"screen"|"paint","color","color2","rough","metal","glow","opacity","picture"}
reveal, on the scene or one object: {"type":"voxels"|"blocks"|"scan"|"dissolve","from":seconds,"to":seconds,"axis":"x"|"y"|"z"|"-z"|"out","size","count","color","glow","out":true to leave}. voxels: cubes fly in, lock, and the real surface appears.
explode, on the scene: {"keys":[[0,1],[0.4,0.9],[1.2,0]],"stagger":0.04,"last_first":true} with "explode":[x,y,z] on each part: which way and how far it goes when apart (1). Parts come together one after another.
light_up, on an object: {"from","to","axis","color","color2","glow"}: a wave of light through wells, keys or a screen. "ambient":"#hex","ambient_power":0.6 fills the shadows. "only":[seconds] renders just those frames, to judge before the full film.
For a "live" object give a lid's or door's group "opens":[degrees x,y,z] and each part its "explode": the studio layer then has open, explode and build (cubes, scan or noise) as sliders with keys.
film and still become a picture layer; live becomes a real 3D layer you light and move in the studio. The same name again changes that scene: send only the objects that differ.
Leave camera.at out and the camera frames everything for the shape of the video; set it only for a close-up you want. Glass without a background is see-through, so the video shows behind it. Sending the same name again after the video changed shape rebuilds the scene in the new shape.
"""
