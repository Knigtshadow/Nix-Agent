"""One strict list of what is wrong with a motion graphics video, from the finished MP4 or from its Omni layers.

    python tools/motion_check.py video.mp4           size, opening, empty frames, stillness, flashing, sound
    python tools/motion_check.py omni/comp.json      text size, position, cover, contrast, reading time, sound, stillness

Each problem is {"at": seconds, "level": "reject" | "warn", "code", "text": what is wrong and the fix, "layer"?}.
"""
from __future__ import annotations

import functools
import json
import math
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from PIL import ImageFont

import media_tools
import omni

STILL = 3.0          # seconds without movement

# ---------- finished video ----------
_SHORT = 270         # frames are shrunk to this shorter side
_STEP = 0.25         # seconds between the frames looked at
_TILE = 9            # 30 tiles across the shorter side
_DETAIL = 45         # brightness step (of 255) inside a tile that a viewer reads as an edge
_SPECK = 8           # groups of fewer tiles than this are loose particles
# Share of the frame inside the boxes of real detail. Measured on three weak reels and seven good templates: the
# median was 10-21% for the weak ones and 38-91% for the good ones, so 25% sits between them. The weak reels were below it for
# 78-100% of their length and the templates for 0-10%, so half the length sits far from both.
EMPTY, EMPTY_TIME = 0.25, 0.5
NO_SUBJECT = 0.015
LOUDNESS = -14.0


def _problem(at, level, code, text, layer=None) -> dict:
    out = {"at": round(max(0.0, float(at)), 2), "level": level, "code": code, "text": text}
    return {**out, "layer": layer} if layer else out


def _frames(video: Path) -> tuple[list[tuple[float, np.ndarray]], float, float, tuple[int, int]]:
    """(time, small frame) every _STEP seconds from the very first frame, then length, fps and frame size."""
    capture = cv2.VideoCapture(str(video))
    try:
        fps = capture.get(cv2.CAP_PROP_FPS)
        if not capture.isOpened() or not 0 < fps < 1000:
            raise ValueError("cannot read this video")
        frames, index, size = [], 0, (0, 0)
        while capture.grab():   # only the frames that are kept get converted and shrunk
            if index / fps >= len(frames) * _STEP - 1e-6:
                ok, frame = capture.retrieve()
                if not ok:
                    break
                h, w = frame.shape[:2]
                size, k = (w, h), _SHORT / min(w, h)
                frames.append((index / fps, cv2.resize(frame, (round(w * k), round(h * k)), interpolation=cv2.INTER_AREA)))
            index += 1
        if not frames:
            raise ValueError("this video has no frames")
        return frames, index / fps, fps, size
    finally:
        capture.release()


def cover(frame: np.ndarray) -> float:
    """Share of a small frame inside the boxes around real detail.

    A tile counts when brightness jumps inside it, so gradients, dim panels, grain and glows do not count. Touching
    tiles form a group, specks are dropped, and each group fills its box, so a flat card or a word counts whole.
    """
    soft, block = cv2.GaussianBlur(frame, (3, 3), 0), np.ones((_TILE, _TILE), np.uint8)
    spread = cv2.subtract(cv2.dilate(soft, block), cv2.erode(soft, block)).max(axis=2)
    tiles = (spread[_TILE // 2::_TILE, _TILE // 2::_TILE] > _DETAIL).astype(np.uint8)
    count, groups = cv2.connectedComponents(cv2.dilate(tiles, np.ones((3, 3), np.uint8)), connectivity=8)
    filled = np.zeros_like(tiles)
    for group in range(1, count):
        ys, xs = np.nonzero((groups == group) & (tiles > 0))
        if len(ys) >= _SPECK:
            filled[ys.min():ys.max() + 1, xs.min():xs.max() + 1] = 1
    return float(filled.mean())


def _runs(marks: list[bool], times: list[float], end: float) -> list[tuple[float, float]]:
    runs, since = [], None
    for time, mark in [*zip(times, marks), (end, False)]:
        if mark and since is None:
            since = time
        elif not mark and since is not None:
            runs.append((since, time))
            since = None
    return runs


def _changed(a: np.ndarray, b: np.ndarray) -> bool:
    """A visible change somewhere: more than 1 pixel in 2000 differs, after blurring grain away."""
    return float((cv2.absdiff(a, b).max(axis=2) > 12).mean()) > 0.0005


def _still(frames, length: float) -> list[tuple[float, float]]:
    """Stretches of STILL seconds or more that look like their first frame, so a slow zoom counts as movement."""
    soft = [(time, cv2.GaussianBlur(frame, (5, 5), 0)) for time, frame in frames]
    runs, (since, anchor) = [], soft[0]
    for time, frame in [*soft[1:], (length, None)]:
        if frame is None or _changed(anchor, frame):
            if time - since >= STILL:
                runs.append((since, time))
            since, anchor = time, frame
    return runs


def _picture_problems(frames, length: float) -> list[dict]:
    found, times = [], [time for time, _ in frames]
    first, covers = frames[0][1], [cover(frame) for _, frame in frames]
    if np.ptp(cv2.GaussianBlur(first, (5, 5), 0).reshape(-1, 3), axis=0).max() < 20:
        found.append(_problem(0, "reject", "blank_opening", "The first frame is blank. Start with the subject already on screen."))
    elif max(c for t, c in zip(times, covers) if t <= 0.5) < NO_SUBJECT:
        found.append(_problem(0, "reject", "late_subject", "Nothing to look at appears in the first 0.5 s. Bring the subject in at once."))
    marks = [c < EMPTY for c in covers]
    mostly, runs = sum(marks) / len(marks) > EMPTY_TIME, _runs(marks, times, length)
    longest = max(runs, key=lambda r: r[1] - r[0], default=None)
    for since, until in runs:
        # a bare moment is a choice; a video that is bare most of the time is weak
        if until - since >= (1 if mostly else 2) or mostly and (since, until) == longest:
            share = np.median([c for t, c in zip(times, covers) if since <= t < until])
            found.append(_problem(since, "reject" if mostly else "warn", "empty_frame",
                                  f"From {since:.1f}s to {until:.1f}s the picture looks empty: content fills about {share:.0%} of the "
                                  "frame. Make the main thing much larger, or add a picture, object or panel that fills the space."))
    for since, until in _still(frames, length):
        ending = since > 0 and until >= length - 0.01   # a closing card may be held so it can be read
        found.append(_problem(since, "warn" if ending else "reject", "still",
                              f"Nothing moves from {since:.1f}s to {until:.1f}s. " +
                              ("Shorten the end card or keep something moving in it." if ending else "Add movement or cut sooner.")))
    return found


def _sound_problems(video: Path) -> list[dict]:
    missing = [_problem(0, "reject", "no_sound", "There is no sound. Add music, a voice or sound effects.")]
    exe = media_tools.find("ffmpeg")
    if not exe:
        return [_problem(0, "warn", "sound_unchecked", "The sound was not checked because FFmpeg is not installed.")]
    done = subprocess.run([exe, "-hide_banner", "-nostats", "-i", str(video), "-map", "0:a:0?", "-t", "600", "-af", "ebur128",
                           "-ac", "2", "-f", "f32le", "-"], capture_output=True, timeout=300,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    log = done.stderr.decode("utf-8", "replace")
    if " Audio: " not in log:
        return missing
    if done.returncode:
        return [_problem(0, "reject", "bad_sound", "The sound cannot be decoded. Export the video again.")]
    level = re.findall(r"I:\s+(-?[\d.]+|-inf|nan) LUFS", log)
    loud = float(level[-1]) if level else -70.0
    wave = np.abs(np.frombuffer(done.stdout, "<f4").reshape(-1, 2))
    peak = float(wave.max()) if len(wave) else 0.0
    if peak < 0.003:   # -50 dB: nobody hears it
        return missing
    found = []
    # Three full-scale samples in a row is a flattened peak. The good templates have none, though two of them have single
    # peaks above 0 dB, so a high peak alone is not reported.
    hot = wave >= 0.999
    flat = hot[2:] & hot[1:-1] & hot[:-2]
    share = float(flat.mean()) if len(flat) else 0.0
    if share > 1e-5:
        found.append(_problem(np.argmax(flat.any(axis=1)) / 48000, "reject" if share > 5e-4 else "warn", "clipping",
                              "The sound clips (it is distorted at full volume). Lower the mix and leave 1 dB of room."))
    # a clip shorter than 0.4 s has no loudness reading and reports the floor
    if len(wave) >= 48000 and math.isfinite(loud) and abs(loud - LOUDNESS) > 2:
        way = "quiet" if loud < LOUDNESS else "loud"
        found.append(_problem(0, "reject" if abs(loud - LOUDNESS) > 6 else "warn", f"too_{way}",
                              f"The sound is too {way}: {loud:.1f} LUFS. Set the loudness to about -14 LUFS."))
    return found


def _flashes(frames, fps: float) -> list[dict]:
    """More than three flashes in any second can set off a seizure (WCAG 2.3.1). `frames` are small grey frames, every one
    of the video. A change counts when a quarter of the picture moves 10% in brightness the same way, and the darker side
    is below 80%. Red flashes are not measured."""
    turns, held, way, last = [], None, None, 0
    for index, grey in enumerate(frames):
        light = ((grey.astype(np.float32) / 255 + 0.055) / 1.055) ** 2.4
        if held is None:
            held, way = light, np.zeros(light.shape, np.int8)
            continue
        step = light - held
        dark = np.minimum(light, held) < 0.8
        up, down = (step >= 0.1) & dark & (way != 1), (step <= -0.1) & dark & (way != -1)
        # the held value follows a run to its far end, so a slow swing back is measured from the peak
        held = np.where(up | down | (way == 1) & (step > 0) | (way == -1) & (step < 0), light, held)
        way[up], way[down] = 1, -1
        now = 1 if up.mean() >= 0.25 else -1 if down.mean() >= 0.25 else 0
        if now and now != last:
            turns.append(index / fps)
            last = now
    for first, seventh in zip(turns, turns[6:]):   # three flashes are six changes
        if seventh - first < 1:
            return [_problem(first, "reject", "flashing", f"The picture flashes more than 3 times a second from {first:.1f}s. This can "
                             "cause seizures. Flash at most 3 times a second, over a smaller area, or with less contrast.")]
    return []


def _flash_problems(video: Path, fps: float, size) -> list[dict]:
    exe = media_tools.find("ffmpeg")
    if not exe or not all(size):
        return []
    width, height = (64, max(2, round(64 * size[1] / size[0])))
    done = subprocess.run([exe, "-v", "error", "-i", str(video), "-map", "0:v:0", "-t", "600", "-vf", f"scale={width}:{height}",
                           "-fps_mode", "passthrough", "-pix_fmt", "gray", "-f", "rawvideo", "-"], capture_output=True, timeout=300,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    data = np.frombuffer(done.stdout, np.uint8)
    count = len(data) // (width * height)
    return _flashes(data[:count * width * height].reshape(count, height, width), fps)


def _format_problems(expect: dict, size, length: float, fps: float) -> list[dict]:
    found = []
    want = expect.get("size") or (expect.get("width"), expect.get("height"))
    if any(w and w != s for w, s in zip(want, size)):
        found.append(_problem(0, "reject", "wrong_size", f"The video is {size[0]}x{size[1]}. Export it at {want[0] or size[0]}x{want[1] or size[1]}."))
    seconds = expect.get("seconds")
    if seconds:
        low, high = seconds if isinstance(seconds, (list, tuple)) else (seconds, seconds)
        slack = 0 if low != high else max(0.5, low * 0.05)
        if not low - slack <= length <= high + slack:
            asked = f"{low:g}s" if low == high else f"{low:g}-{high:g}s"
            found.append(_problem(0, "reject", "wrong_length", f"The video is {length:.1f}s long. The brief asks for {asked}."))
    if expect.get("fps") and abs(fps - expect["fps"]) > 0.1:
        found.append(_problem(0, "reject", "wrong_fps", f"The video runs at {fps:.2f} frames a second. Export it at {expect['fps']:g}."))
    return found


def check_video(path, expect: dict | None = None) -> list[dict]:
    """Problems in any finished video. `expect` may hold width and height (or size), seconds (a number or [low, high]),
    fps, and "sound": False when the user asked for silence."""
    video, expect = Path(path), expect or {}
    if not video.is_file():
        return [_problem(0, "reject", "unreadable", f"There is no video at {video}.")]
    with ThreadPoolExecutor(1) as pool:
        sound = None if expect.get("sound") is False else pool.submit(_sound_problems, video)
        try:
            frames, length, fps, size = _frames(video)
        except (ValueError, cv2.error) as exc:
            return [_problem(0, "reject", "unreadable", f"The video cannot be read: {exc}. Export it again.")]
        found = (_format_problems(expect, size, length, fps) + _picture_problems(frames, length) + _flash_problems(video, fps, size)
                 + (sound.result() if sound else []))
    return sorted(found, key=lambda p: p["at"])


# ---------- Omni layers: the same positions omni-engine.js draws ----------
_SMALL, _LABEL, _HEADLINE = 40, 28, 56   # px on a frame whose shorter side is 1080
_WORDS = 3                               # words a second
_ENTER = 0.7                             # longest layer entrance in omni-engine.js
_TOP, _BOTTOM, _SIDE, _SIDE_FROM = 0.08, 0.84, 0.90, 0.55   # where a vertical app puts its own buttons and captions


def _clamp(v, low=0.0, high=1.0):
    return min(high, max(low, v))


def _out(q):
    return 1 - (1 - _clamp(q)) ** 3


def _back(q):
    q = _clamp(q)
    return 1 + 2.7 * (q - 1) ** 3 + 1.7 * (q - 1) ** 2


_MOTION = {
    "fade": lambda k: {"o": k}, "rise": lambda k: {"o": k, "y": 120 * (1 - _out(k))}, "drop": lambda k: {"o": k, "y": -120 * (1 - _out(k))},
    "slide-left": lambda k: {"o": _clamp(k * 3), "x": 500 * (1 - _out(k))}, "slide-right": lambda k: {"o": _clamp(k * 3), "x": -500 * (1 - _out(k))},
    "pop": lambda k: {"o": _clamp(k * 3), "s": _back(k)}, "zoom": lambda k: {"o": k, "s": 2 - _out(k)},
    "spin": lambda k: {"o": k, "s": _out(k), "rz": -180 * (1 - _out(k))}, "flip": lambda k: {"o": _clamp(k * 3), "ry": 90 * (1 - _back(k))},
}
_LOOP = {
    "float": lambda t: {"y": 12 * math.sin(t * 2.1)}, "swing": lambda t: {"rz": 6 * math.sin(t * 2.4)}, "pulse": lambda t: {"s": 1 + .05 * math.sin(t * 4)},
    "spin": lambda t: {"rz": t * 60}, "orbit": lambda t: {"ry": t * 50}, "shake": lambda t: {"x": 6 * math.sin(t * 37), "y": 5 * math.sin(t * 43)},
}


def _along(keys, t):
    return omni.along(keys, t)


def _at(layer, prop, t):
    keys = layer["keys"].get(prop)
    return _along(keys, t) if keys else layer[prop]


def _shown(layer, t):
    return layer["visible"] and layer["start"] <= t < layer["end"]


def _pose(comp, layer, t, seen=()):
    """The layer's 4x4 matrix and its opacity."""
    v = {"x": _at(layer, "x", t), "y": _at(layer, "y", t), "rx": _at(layer, "rx", t), "ry": _at(layer, "ry", t), "rz": _at(layer, "rz", t),
         "s": _at(layer, "scale", t) / 100, "o": _at(layer, "opacity", t) / 100}
    into, left, long = t - layer["start"], layer["end"] - t, min(_ENTER, (layer["end"] - layer["start"]) / 2)
    moves = [_MOTION[layer["motion"]](_clamp(into / long))] if layer["motion"] != "none" and into < long else []
    moves += [_MOTION[layer["motionOut"]](_clamp(left / long))] if layer["motionOut"] != "none" and left < long else []
    moves += [_LOOP[layer["loop"]](into)] if layer["loop"] != "none" else []
    for move in moves:
        for key, value in move.items():
            v[key] = v[key] * value if key in "so" else v[key] + value
    parent = next((p for p in comp["layers"] if p["id"] == layer["parent"]), None) if layer.get("parent") and layer["id"] not in seen else None
    (sx, cx), (sy, cy), (sz, cz) = ((math.sin(a), math.cos(a)) for a in map(math.radians, (-v["rx"], v["ry"], -v["rz"])))
    turn = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]]) @ np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]]) @ np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    matrix = np.eye(4)
    matrix[:3, :3] = turn * (v["s"] or 1e-4)
    matrix[:3, 3] = (v["x"], -v["y"], -_at(layer, "z", t)) if parent else (v["x"] - comp["width"] / 2, comp["height"] / 2 - v["y"], -_at(layer, "z", t))
    if parent:
        matrix = _pose(comp, parent, t, (*seen, layer["id"]))[0] @ matrix
    return matrix, _clamp(v["o"])


def _project(comp, layer, points, t):
    """Points of the layer's own plane as frame pixels, or None when some are behind the camera."""
    far, zoom, view = comp["height"] / 2 / math.tan(math.radians(20)), 1.0, np.eye(4)
    view[2, 3] = -far
    eye = next((c for c in comp["layers"] if c["type"] == "camera" and _shown(c, t)), None) if layer["three"] else None
    if eye:
        placed = _pose(comp, eye, t)[0]
        placed[:3, :3] /= max(np.linalg.norm(placed[:3, 0]), 1e-9)
        view, zoom = np.linalg.inv(placed), _at(eye, "zoom", t) / 100
    flat = np.array([[x, y, 0, 1] for x, y in points], float).T
    seen = view @ _pose(comp, layer, t)[0] @ flat
    if (seen[2] > -1).any():
        return None
    return np.stack([comp["width"] / 2 + seen[0] * far * zoom / -seen[2], comp["height"] / 2 - seen[1] * far * zoom / -seen[2]], axis=1)


@functools.lru_cache(maxsize=1)
def _installed() -> dict[str, str]:
    """Font name -> file, from Windows' own list or the usual folders."""
    found = {}
    if os.name == "nt":
        import winreg
        for root, folder in ((winreg.HKEY_LOCAL_MACHINE, Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"), (winreg.HKEY_CURRENT_USER, Path())):
            try:
                with winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts") as key:
                    for i in range(winreg.QueryInfoKey(key)[1]):
                        name, file, _ = winreg.EnumValue(key, i)
                        found[re.sub(r"\s*\(.*\)$", "", name).lower()] = str(folder / str(file))
            except OSError:
                pass
    else:
        for folder in ("/usr/share/fonts", "/Library/Fonts", "/System/Library/Fonts", str(Path.home() / ".fonts")):
            for file in Path(folder).rglob("*.[to]tf"):
                found[file.stem.replace("-", " ").lower()] = str(file)
    return found


@functools.lru_cache(maxsize=256)
def _face(family: str, weight: int):
    names, styles = _installed(), {300: "light", 500: "medium", 600: "semibold", 700: "bold", 800: "extrabold", 900: "black"}
    near = [styles[w] for w in sorted(styles, key=lambda w: abs(w - weight))] if weight != 400 else []
    for name in (family.lower(), "segoe ui", "dejavu sans", "arial"):
        for full in [f"{name}-{int(weight)}", *(f"{name} {style}" for style in near[:3]), name, f"{name} regular"]:
            if full in names:
                try:
                    return ImageFont.truetype(names[full], 100)
                except OSError:
                    pass
    return ImageFont.load_default(100)


def _text_box(layer, t) -> tuple[float, float]:
    """Width and height of the words before scale. An ESTIMATE: Pillow measures them with the nearest installed font,
    while the studio measures in the browser, so expect a few percent of difference (more if the font is missing)."""
    face, size, lines = _face(layer["font"], round(layer["weight"])), _at(layer, "size", t), layer["text"].split("\n")
    wide = max(face.getlength(line) * size / 100 + _at(layer, "spacing", t) * max(0, len(line) - 1) for line in lines)
    return max(1.0, wide), size * 1.16 * len(lines)


@functools.lru_cache(maxsize=256)
def _media_size(path: str) -> tuple[int, int] | None:
    capture = cv2.VideoCapture(path)
    try:
        w, h = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)), int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        return (w, h) if w and h else None
    finally:
        capture.release()


def _extent(comp, layer, t, folder) -> tuple[float, float] | None:
    """The layer's width and height before scale, or None when it cannot be known."""
    kind = layer["type"]
    if kind == "text":
        return _text_box(layer, t)
    if kind in ("solid", "adjustment"):
        return comp["width"], comp["height"]
    if kind == "shape":
        return _at(layer, "width", t), _at(layer, "height", t)
    if kind == "model":
        return _at(layer, "size", t), _at(layer, "size", t)
    if kind in ("image", "video"):
        real = _media_size(str(folder / layer["src"])) if folder and (folder / layer["src"]).is_file() else None
        if real:
            k = _at(layer, "width", t) / real[0] if layer["width"] > 0 else min(comp["width"] / real[0], comp["height"] / real[1])
            return real[0] * k, real[1] * k
    return None


def _outline(comp, layer, t, folder):
    """The layer's edge on the frame, in pixels, or None."""
    size = _extent(comp, layer, t, folder)
    if not size:
        return None
    w, h = size[0] / 2, size[1] / 2
    points = [(-w, h), (w, h), (w, -h), (-w, -h)]
    if layer["type"] == "shape" and layer["kind"] == "ellipse":
        points = [(w * math.cos(a), h * math.sin(a)) for a in np.linspace(0, math.tau, 32, endpoint=False)]
    elif layer["type"] == "shape" and layer["kind"] in ("polygon", "star"):
        star = layer["kind"] == "star"
        count = round(layer["sides"]) * (2 if star else 1)
        points = [(w * r * math.cos(a), h * r * math.sin(a)) for i in range(count)
                  for a, r in [(math.pi / 2 - i * math.tau / count, .46 if star and i % 2 else 1)]]
    return _project(comp, layer, points, t)


def _solid_paint(comp, layer, t) -> bool:
    """True when the layer surely hides what is behind it."""
    if layer["type"] not in ("shape", "solid", "video", "image") or layer["blend"] != "normal" or layer["fx"] or layer.get("ae") \
            or layer.get("matte") or any(x.get("matte") == layer["id"] for x in comp["layers"]):
        return False
    if _pose(comp, layer, t)[1] < .98:
        return False
    if layer["type"] == "shape":
        return layer["kind"] != "path" and (_at(layer, "reveal", t) >= 100 or not (layer["strokeWidth"] and layer["stroke"]))
    return layer["type"] in ("solid", "video") or layer["type"] == "image" and bool(re.search(r"\.jpe?g$", layer["src"], re.I))


def _share(box, outline) -> float:
    """How much of the text's box (four corners) lies inside another outline, on a 100-step grid."""
    low = box.min(axis=0)
    k = 100 / np.maximum(box.max(axis=0) - low, 1e-6)

    def draw(shape):
        mask = np.zeros((101, 101), np.uint8)
        cv2.fillPoly(mask, [np.clip((shape - low) * k, -30000, 30000).round().astype(np.int32)], 1)
        return mask
    mine = draw(box)
    return float((mine & draw(outline)).sum() / max(1, mine.sum()))


def _rgb(colour: str) -> np.ndarray:
    return np.array([int(colour[i:i + 2], 16) for i in (1, 3, 5)], float)


def _contrast(a: np.ndarray, b: np.ndarray) -> float:
    """The WCAG contrast ratio, 1 to 21."""
    def light(c):
        c = c / 255
        return float(np.dot(np.where(c <= .03928, c / 12.92, ((c + .055) / 1.055) ** 2.4), (.2126, .7152, .0722)))
    high, low = sorted((light(a), light(b)), reverse=True)
    return (high + .05) / (low + .05)


def _behind(comp, index, box, t, folder) -> list[np.ndarray] | None:
    """The colours right behind a text, or None when they cannot be known (a picture, an effect, a partly covered text)."""
    for layer in comp["layers"][index + 1:]:   # the list runs from the top layer down
        if not _shown(layer, t) or layer["type"] in ("audio", "null", "camera", "light", "text"):
            continue
        if _pose(comp, layer, t)[1] < .02:
            continue
        outline = _outline(comp, layer, t, folder)
        share = _share(box, outline) if outline is not None else 1
        if share < .02:
            continue
        if share < .95 or layer["type"] not in ("solid", "shape") or not _solid_paint(comp, layer, t):
            return None
        if not layer["color2"]:
            return [_rgb(layer["color"])]
        a, b = _rgb(layer["color"]), _rgb(layer["color2"])
        if layer["type"] == "shape" or outline is None:
            return [a, b]
        k = _clamp((box[:, 1].mean() - outline[:, 1].min()) / max(1, np.ptp(outline[:, 1])))
        return [a + (b - a) * k]
    return [_rgb(comp["background"])]


def _name(layer) -> str:
    words = " ".join(layer["text"].split())
    return f"“{words[:30]}{'…' if len(words) > 30 else ''}”"


def _text_problems(comp, index, folder, headline_at) -> list[dict]:
    layer, width, height = comp["layers"][index], comp["width"], comp["height"]
    end = min(layer["end"], comp["seconds"])
    if not layer["visible"] or not layer["text"].strip() or layer["start"] >= end:
        return []
    found, name, seen = [], _name(layer), []
    for t in np.linspace(layer["start"], end, min(60, max(6, round((end - layer["start"]) / .1))), endpoint=False):
        if _pose(comp, layer, t)[1] >= .3:
            box = _outline(comp, layer, t, folder)
            if box is not None:
                seen.append((float(t), box))
    if not seen:
        return []

    def add(at, level, code, text):
        found.append(_problem(at, level, code, f"{name} {text}", layer["id"]))

    def often(marks, shots=seen):   # wrong for at least half of the time it is on screen, so passing through is allowed
        return shots[marks.index(True)][0] if sum(marks) * 2 >= len(marks) else None

    sizes = [_text_px(comp, layer, t, box) for t, box in seen]
    if max(sizes) < _SMALL:
        at = seen[int(np.argmax(sizes))][0]
        # good templates carry 28-30 px labels under a headline, so those only get a warning
        label = max(sizes) >= _LABEL and headline_at(at)
        add(at, "warn" if label else "reject", "small_text", f"is about {max(sizes):.0f} px on a 1080 px frame: too small to read on a phone. Make it {_SMALL} px or more.")

    slack = .02 * min(width, height)   # the width is an estimate
    out = [bool((box < -slack).any() or (box > (width + slack, height + slack)).any()) for _, box in seen]
    at = often(out)
    if at is not None:
        centres = [box.mean(axis=0) for _, box in seen]
        ticker = np.ptp([box[:, 0].min() for _, box in seen]) > .3 * width or all((c < 0).any() or (c > (width, height)).any() for c in centres)
        add(at, "warn" if ticker else "reject", "cut_off", "runs off the frame. Make it smaller, break the line, or move it in.")
    elif height > width:
        def under(box):
            (left, top), (right, bottom) = box.min(axis=0), box.max(axis=0)
            return bool(top < _TOP * height or bottom > _BOTTOM * height or right > _SIDE * width and bottom > _SIDE_FROM * height)
        at = often([under(box) for _, box in seen])
        if at is not None:
            add(at, "reject", "under_buttons", f"sits where a phone app puts its captions and buttons. Keep it between {_TOP:.0%} and {_BOTTOM:.0%} of the "
                f"height, and left of {_SIDE:.0%} of the width in the lower half.")

    hidden, weak, fewer = [], [], seen[::max(1, len(seen) // 15)]   # comparing with every other layer is the slow part
    for t, box in fewer:
        above = [o for o in comp["layers"][:index] if _shown(o, t) and _solid_paint(comp, o, t)]
        shapes = [s for s in (_outline(comp, o, t, folder) for o in above) if s is not None]
        hidden.append(max((_share(box, s) for s in shapes), default=0) >= .25)
        colours = _behind(comp, index, box, t, folder) if layer["blend"] == "normal" and not hidden[-1] else None
        inks = [_rgb(layer[k]) for k in ("color", "stroke") if layer[k]]
        alpha = _pose(comp, layer, t)[1]
        weak.append(max(_contrast(ink * alpha + c * (1 - alpha), c) for ink in inks for c in colours) if colours else 21.0)
    at = often(hidden, fewer)
    if at is not None:
        add(at, "reject", "covered", "is covered by a layer above it. Move it up the layer list or move the other layer away.")
    at = often([w < 3 for w in weak], fewer)
    if at is not None:
        ratio = float(np.median([w for w in weak if w < 3]))
        helped = layer["shadow"] or any(fx["on"] for fx in layer["fx"])   # a shadow or an effect may add an edge that is not measured here
        add(at, "reject" if ratio < 2 and not helped else "warn", "low_contrast", f"is hard to read against its background (contrast {ratio:.1f} to 1). Use 3 to 1 or more: a lighter or darker colour.")

    words, stay = len(layer["text"].split()), end - layer["start"]
    if words > _WORDS * stay + 1e-6:
        # one flashed word is read at a glance
        add(layer["start"], "warn" if words == 1 else "reject", "too_fast",
            f"shows {words} word{'s' * (words > 1)} for {stay:.1f}s. Keep it for {words / _WORDS:.1f}s or more, or use fewer words.")
    return found


def _text_px(comp, layer, t, box) -> float:
    """Font size as drawn, on a frame whose shorter side is 1080."""
    tall = (np.linalg.norm(box[0] - box[3]) + np.linalg.norm(box[1] - box[2])) / 2
    return float(tall / (1.16 * len(layer["text"].split("\n"))) * 1080 / min(comp["width"], comp["height"]))


def _comp_still(comp) -> list[dict]:
    """Stretches where no layer changes. Timed effects, loops, playing video and running text animations are movement."""
    known = omni.effects()
    timed = {name for name, info in known.items() if re.search(r"\btime\b", info["body"])}
    timed |= {name for name, info in known.items() if any(part["type"] in timed for part in info.get("mix", []))}

    def state(t):
        now = []
        for layer in comp["layers"]:
            if not _shown(layer, t) or layer["type"] in ("audio", "null", "camera"):
                continue
            opacity = _pose(comp, layer, t)[1]
            if opacity < .02:
                continue
            place = _project(comp, layer, [(-50, 50), (50, 50), (50, -50)], t)
            marks = [layer["id"], round(opacity, 2), None if place is None else tuple(place.round().ravel())]
            marks += [round(_along(keys, t), 1) for prop, keys in layer["keys"].items() if prop not in omni.SPACE]
            marks += [round(_along(v, t), 2) for fx in layer["fx"] if fx["on"] for v in fx["v"].values() if isinstance(v, list) and v]
            alive = layer["type"] == "video" or any(fx["on"] and fx["type"] in timed and fx["v"].get("speed", 1) != 0 for fx in layer["fx"])
            if layer["type"] == "text":
                pieces = len(layer["text"].split("\n") if layer["by"] == "line" else layer["text"].split() if layer["by"] == "word" else "".join(layer["text"].split()))
                run = layer["animTime"] + layer["stagger"] * max(0, pieces - 1)
                alive |= layer["anim"] == "wave" or layer["anim"] != "none" and t - layer["start"] < run or layer["animOut"] != "none" and layer["end"] - t < run
            now.append((*marks, t if alive else 0))
        return now

    found, length = [], comp["seconds"]
    times = [float(t) for t in np.arange(0, length, .1)]
    since, before = 0.0, state(0.0)
    for t in [*times[1:], length]:
        now = state(t) if t < length else None
        if now != before:
            if t - since >= STILL - .05:
                ending = since > 0 and now is None
                found.append(_problem(since, "warn" if ending else "reject", "still", f"Nothing moves from {since:.1f}s to {t:.1f}s. " +
                                      ("Shorten the end card or keep something moving in it." if ending else "Add movement, a camera move or a cut.")))
            since, before = t, now
    return found


def _comp_sound(comp) -> list[dict]:
    def heard(layer):
        return (layer["visible"] and layer["src"] and layer["start"] < comp["seconds"]
                and max([k[1] for k in layer["keys"].get("volume", [])] or [layer["volume"]]) > 0)
    if any(l["type"] == "audio" and heard(l) for l in comp["layers"]):
        return []
    if any(l["type"] == "video" and heard(l) for l in comp["layers"]):
        return [_problem(0, "warn", "no_sound", "There is no sound layer; only a video clip may carry sound. Add music or sound effects.")]
    return [_problem(0, "reject", "no_sound", "There is no sound layer. Add music, a voice or sound effects.")]


def _crowded(comp) -> list[dict]:
    """Texts that each stay long enough but together ask for more than 3 words a second."""
    texts = [(l["start"], min(l["end"], comp["seconds"]), " ".join(l["text"].split())) for l in comp["layers"]
             if l["type"] == "text" and l["visible"] and l["text"].strip() and l["start"] < comp["seconds"]]
    worst = (_WORDS + 1e-6, 0, 0, 0)
    for since in {start for start, _, _ in texts}:
        words, said = 0, set()
        for start, end, text in sorted((x for x in texts if x[0] >= since), key=lambda x: x[1]):
            if text not in said:   # echo trails repeat the same words
                said.add(text)
                words += len(text.split())
            if len(said) > 1 and end - since >= 1:
                worst = max(worst, (words / (end - since), since, end, words))
    rate, since, end, words = worst
    return [_problem(since, "warn", "too_many_words", f"From {since:.1f}s to {end:.1f}s there are {words} words to read, {rate:.1f} a second. "
                     "Cut words or give them more time.")] if words else []


def check_comp(comp: dict, folder: Path | None = None) -> list[dict]:
    """Problems in an Omni composition. `folder` is its project, used only to read the size of pictures and clips."""
    try:
        comp = omni.clean(comp)
    except (ValueError, TypeError, AttributeError) as exc:
        return [_problem(0, "reject", "unreadable", f"The composition cannot be read: {exc}.")]
    if not any(l["visible"] and l["type"] not in ("audio", "null", "camera", "light", "adjustment") for l in comp["layers"]):
        return [_problem(0, "reject", "no_picture", "The composition has nothing to see. Add layers.")] + _comp_sound(comp)
    folder = Path(folder) if folder else None

    def headline_at(t):
        for layer in comp["layers"]:
            if layer["type"] == "text" and _shown(layer, t) and layer["text"].strip() and _pose(comp, layer, t)[1] >= .3:
                box = _outline(comp, layer, t, None)
                if box is not None and _text_px(comp, layer, t, box) >= _HEADLINE:
                    return True
        return False
    found = _comp_sound(comp) + _comp_still(comp)
    for index, layer in enumerate(comp["layers"]):
        if layer["type"] == "text":
            found += _text_problems(comp, index, folder, headline_at)
    if not any(p["code"] == "too_fast" for p in found):
        found += _crowded(comp)
    return sorted(found, key=lambda p: p["at"])


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    path = Path(argv[0])
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            found = [_problem(0, "reject", "unreadable", f"The composition cannot be read: {exc}")]
        else:
            home = path.resolve().parent
            found = check_comp(data, home.parent if home.name == "omni" else home)
    else:
        found = check_video(path)
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(found, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
