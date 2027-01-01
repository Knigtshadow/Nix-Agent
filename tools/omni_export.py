"""Omni Studio out: frames drawn by the studio become an MP4 with sound, or the layers become an After Effects project."""
from __future__ import annotations

import base64
import re
import shutil
import time
from pathlib import Path

import media_tools
import omni
import video_render

WORK = omni.ROOT / ".cache" / "tmp"
_JOB = re.compile(r"[a-z0-9]{8,32}")


def _place(job: str) -> Path:
    if not _JOB.fullmatch(str(job or "")):
        raise ValueError("bad export id")
    return WORK / f"omni-{job}"


def frames(job: str, first, images) -> dict:
    """Keep a batch of JPEG frames until the export is finished."""
    if not isinstance(first, int) or not isinstance(images, list) or not 0 <= first <= 36000 or len(images) > 60:
        raise ValueError("bad frames")
    folder = _place(job)
    folder.mkdir(parents=True, exist_ok=True)
    for i, image in enumerate(images):
        data = base64.b64decode(str(image).split(",", 1)[-1])
        if data[:2] != b"\xff\xd8":
            raise ValueError("frames must be JPEG")
        (folder / f"{first + i:06d}.jpg").write_bytes(data)
    return {"ok": True}


def cancel(job: str) -> dict:
    shutil.rmtree(_place(job), ignore_errors=True)
    return {"ok": True}


def _level(layer: dict) -> str:
    """Volume over time as an FFmpeg expression (keyframes are joined by straight lines)."""
    keys = layer["keys"].get("volume")
    if not keys:
        return f"{layer['volume'] / 100:.3f}"
    out = f"{keys[-1][1] / 100:.3f}"
    for (a, va, *ease), (b, vb, *_) in reversed(list(zip(keys, keys[1:]))):
        vb = va if ease == ["hold"] else vb
        out = f"if(lt(t,{b - layer['start']:.3f}),{va / 100:.3f}+{(vb - va) / 100:.4f}*(t-{a - layer['start']:.3f})/{max(b - a, .001):.3f},{out})"
    return f"if(lt(t,{keys[0][0] - layer['start']:.3f}),{keys[0][1] / 100:.3f},{out})"


def finish(folder: Path, comp, job: str, resolve) -> dict:
    comp = omni.clean(comp)
    work = _place(job)
    count = len(list(work.glob("*.jpg"))) if work.is_dir() else 0
    if not count:
        raise ValueError("no frames were drawn")
    try:
        args = ["-v", "error", "-y", "-framerate", str(comp["fps"]), "-i", str(work / "%06d.jpg")]
        graph, sounds = [], []
        for layer in comp["layers"]:
            if layer["type"] not in ("audio", "video") or not layer["visible"] or layer["keys"].get("in"):   # a clip with its own time has no usable sound
                continue
            src = resolve(layer["src"])
            if not video_render._has_sound(src):
                continue
            speed, length = layer.get("speed", 1), layer["end"] - layer["start"]
            number = len(sounds) + 1
            args += ["-ss", f"{layer['in']:.3f}", "-t", f"{length * speed:.3f}", "-i", str(src)]
            chain = [video_render._tempo(speed), f"volume='{_level(layer)}':eval=frame"]
            if layer.get("fadeIn"):
                chain.append(f"afade=t=in:d={layer['fadeIn']:.3f}")
            if layer.get("fadeOut"):
                chain.append(f"afade=t=out:st={max(0, length - layer['fadeOut']):.3f}:d={layer['fadeOut']:.3f}")
            chain.append(f"aresample=48000,adelay={int(layer['start'] * 1000)}:all=1")
            graph.append(f"[{number}:a]{','.join(chain)}[a{number}]")
            sounds.append(f"[a{number}]")
        if sounds:
            graph.append(f"{''.join(sounds)}amix=inputs={len(sounds)}:normalize=0:dropout_transition=0,alimiter=limit=0.95,apad[aout]")
            args += ["-filter_complex", ";".join(graph), "-map", "0:v", "-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
        name = f"omni/exports/omni-{time.strftime('%Y-%m-%d-%H-%M-%S')}.mp4"
        out = folder / name
        out.parent.mkdir(parents=True, exist_ok=True)
        media_tools.run("ffmpeg", *args, "-t", f"{count / comp['fps']:.3f}", "-c:v", "libx264", "-preset", "medium", "-crf", "17",
                        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out), timeout=3600)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return {"path": name, "name": out.name, "frames": count, "sounds": len(sounds)}


def snapshot(folder: Path, image: str, problems=None) -> dict:
    """The studio's contact sheet, so an agent can look at what it made."""
    data = base64.b64decode(str(image).split(",", 1)[-1])
    if data[:2] != b"\xff\xd8" or len(data) > 4_000_000:
        raise ValueError("bad preview")
    path = folder / "omni" / "preview.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    omni._write(path.with_suffix(".json"), problems if isinstance(problems, dict) else {})
    path.write_bytes(data)
    return {"ok": True}


def _at(layer: dict, prop: str, t: float) -> float:
    keys = layer["keys"].get(prop)
    return omni.along(keys, t) if keys else layer[prop]


def _ae_ease(key: list):
    """The ease that leaves a key, as four Bezier numbers or "hold"; None when After Effects has no single curve for it."""
    ease = key[2] if len(key) > 2 else None
    if ease is None:
        return [1 / 3, 0, 2 / 3, 1]
    if ease in ("spring", "bounce"):
        return None
    return list(omni.EASES[ease]) if isinstance(ease, str) and ease != "hold" else ease


def _ae_keys(layer: dict, props: list[str], single: bool) -> list:
    """Keys as After Effects can take them: [time, value, ease]. What it has no curve for becomes a row of close, straight keys."""
    tracks = {p: layer["keys"][p] for p in props if layer["keys"].get(p)}
    value = lambda t: _at(layer, props[0], t) if single else [_at(layer, p, t) for p in props]
    first = next(iter(tracks.values()))
    together = all([(k[0], k[2:]) for k in keys] == [(k[0], k[2:]) for k in first] for keys in tracks.values())
    times, out = sorted({k[0] for keys in tracks.values() for k in keys}), []
    for a, b in zip(times, times[1:]):
        ease = _ae_ease(next(k for k in first if k[0] == a)) if together else None
        if ease and ease != "hold" and "x" in props and not (0 <= ease[1] <= 1 and 0 <= ease[3] <= 1):
            ease = None   # a position cannot pass its own goal on a path in After Effects
        if ease:
            out.append([a, value(a), ease])
            continue
        steps = max(1, min(400, round((b - a) * 15)))
        out += [[round(a + (b - a) * i / steps, 4), value(a + (b - a) * i / steps), list(omni.EASES["linear"])] for i in range(steps)]
    return [*out, [times[-1], value(times[-1]), [1 / 3, 0, 2 / 3, 1]]]


def _for_ae(path: Path) -> Path:
    """After Effects cannot read webm, so a transparent Blender film is given to it as ProRes 4444."""
    if path.suffix.lower() != ".webm":
        return path
    out = WORK / "omni-ae" / f"{path.stem}-{path.stat().st_mtime_ns}.mov"
    if not out.is_file():
        out.parent.mkdir(parents=True, exist_ok=True)
        media_tools.run("ffmpeg", "-v", "error", "-y", "-c:v", "libvpx-vp9", "-i", str(path), "-c:v", "prores_ks", "-profile:v", "4444",
                        "-pix_fmt", "yuva444p10le", str(out), timeout=1800)
    return out


def to_after_effects(comp: dict, resolve) -> tuple[dict, list[str]]:
    """The composition as a scene for tools/ae/build.jsx, and what does not carry over."""
    comp = omni.clean(comp)
    known, lost, layers = omni.effects(), set(), []
    for layer in reversed(comp["layers"]):   # After Effects' builder adds from the bottom up
        kind = layer["type"]
        if not layer["visible"]:
            continue
        if kind == "model":
            lost.add(f"3D model “{layer['name']}”")
            continue
        out = {"id": layer["id"], "type": kind, "name": layer["name"], "start": layer["start"], "end": layer["end"], "blend": layer["blend"],
               "three": layer["three"], "opacity": layer["opacity"], "effects": []}
        if layer.get("matte"):
            out |= {"matte": layer["matte"], "matteBy": layer["matteBy"]}
        if comp["blur"]:
            out["motionBlur"] = True
        flat = {} if layer["three"] else {"z"}
        for group, props in (("position", ("x", "y", "z")), ("spin", ("rx", "ry", "rz"))):
            use = [p for p in props if p not in flat]
            out[group] = [_at(layer, p, 0) for p in use]
            if any(layer["keys"].get(p) for p in use):
                out.setdefault("keys", {})[group] = _ae_keys(layer, use, False)
        for prop in ("scale", "opacity"):
            out[prop] = layer[prop]
            if layer["keys"].get(prop):
                out.setdefault("keys", {})[prop] = _ae_keys(layer, [prop], True)
        for key in ("text", "size", "color", "font", "align", "kind", "width", "height", "radius", "sides", "stroke", "strokeWidth",
                    "points", "closed", "light", "intensity", "in", "speed", "volume"):
            if key in layer:
                out[key] = layer[key]
        if kind == "text":   # After Effects wants the PostScript name
            out["font"] = layer["font"].replace(" ", "") + ("-Bold" if layer["weight"] >= 600 else "")
        if kind in ("image", "video", "audio"):
            out["src"] = str(_for_ae(resolve(layer["src"])))
        if kind == "video" and layer["keys"].get("in"):
            lost.add(f"time remapping of “{layer['name']}”")
        if kind == "camera":
            out["lens"] = comp["height"] / 2 / 0.36397 * layer["zoom"] / 100
        for fx in layer["fx"]:
            match = known.get(fx["type"], {}).get("ae")
            if match and fx["on"]:
                out["effects"].append({"match": match})   # its settings differ, so After Effects' own defaults are used
            elif fx["on"]:
                lost.add(f"the {known.get(fx['type'], {}).get('label', fx['type'])} effect")
        out["effects"] += layer.get("ae", [])
        lost |= {label for key, label in (("anim", "text animation"), ("motion", "entrances"), ("motionOut", "exits"), ("loop", "loops"),
                                          ("parent", "parent links")) if layer.get(key, "none") not in ("none", "")}
        layers.append(out)
    return {"width": comp["width"], "height": comp["height"], "fps": comp["fps"], "seconds": comp["seconds"],
            "background": comp["background"], "blur": comp["blur"], "layers": layers}, sorted(lost)
