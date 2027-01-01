"""Take a picture apart so it can be rebuilt in 3D: every object on its own layer, a clean background, and surface maps.

    python tools/picture_layers.py PICTURE OUT_FOLDER ["name:x,y,w,h" ...]     boxes in shares of the picture, front first

split(picture, out, parts) writes, for each object, NAME.png (the cutout), NAME-color.png (colour with the painted light taken
out), NAME-height.png, NAME-normal.png and NAME-rough.png, then background.png and layers.json. Each entry of layers.json has
`object`: a ready studio_blender object of type "form", placed where the thing stood in the picture.
Everything runs on this computer. The cutout model (isnet, or u2net) is looked for in ~/.u2net and never downloaded.
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
from pathlib import Path

import cv2
import numpy as np

MODELS = Path(os.environ.get("U2NET_HOME") or Path.home() / ".u2net")
FINDERS = (("isnet-general-use.onnx", 1024, (.5, .5, .5), (1, 1, 1)), ("u2net.onnx", 320, (.485, .456, .406), (.229, .224, .225)), ("u2netp.onnx", 320, (.485, .456, .406), (.229, .224, .225)))
LARGEST = 4096       # longer side of a picture that is worked on
SMALLEST = 1800      # a small logo is drawn larger first, or its edge would show steps in 3D
MOST = 12            # layers of one picture
UNITS = 4.0          # the picture's longer side in Blender units: what fills a studio_blender frame
_lock, _finder = threading.Lock(), None


def _open():
    """(session, size, mean, spread) of the best cutout model on this computer, or None."""
    global _finder
    with _lock:
        if _finder is None:
            _finder = ()
            for name, size, mean, spread in FINDERS:
                if (MODELS / name).is_file():
                    import onnxruntime as ort

                    how = ort.SessionOptions()
                    how.intra_op_num_threads, how.log_severity_level = min(6, os.cpu_count() or 1), 3
                    _finder = (ort.InferenceSession(str(MODELS / name), how, providers=["CPUExecutionProvider"]), size, np.float32(mean), np.float32(spread))
                    break
    return _finder or None


def matte(picture: np.ndarray) -> np.ndarray:
    """How much each pixel belongs to the main subject, 0 to 1."""
    found = _open()
    if not found:
        raise ValueError("no cutout model on this computer (isnet-general-use.onnx in ~/.u2net)")
    session, size, mean, spread = found
    h, w = picture.shape[:2]
    x = cv2.resize(picture[..., 2::-1], (size, size), interpolation=cv2.INTER_AREA).astype(np.float32)
    x = ((x / max(1.0, float(x.max())) - mean) / spread).transpose(2, 0, 1)[None]
    said = session.run(None, {session.get_inputs()[0].name: x.astype(np.float32)})[0].squeeze()
    low, high = float(said.min()), float(said.max())
    said = (said - low) / max(1e-6, high - low)
    rough = np.clip(cv2.resize(said.astype(np.float32), (w, h), interpolation=cv2.INTER_CUBIC), 0, 1)
    return _tighten(picture[..., :3], rough)


def _tighten(picture: np.ndarray, rough: np.ndarray) -> np.ndarray:
    """Let the edge of the matte follow the edge in the picture (a guided filter), then firm it up."""
    guide, reach = cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255, max(2, round(max(picture.shape[:2]) / 260))
    mean = lambda v: cv2.blur(v, (2 * reach + 1,) * 2)
    mg, mr = mean(guide), mean(rough)
    a = (mean(guide * rough) - mg * mr) / (mean(guide * guide) - mg * mg + 1e-4)
    fine = mean(a) * guide + mean(mr - a * mg)
    return np.clip((fine - .18) / .64, 0, 1)


def _apart(alpha: np.ndarray, most: int) -> list[np.ndarray]:
    """One matte per separate thing, the largest first. Crumbs stay with nobody."""
    count, marks, stats, _ = cv2.connectedComponentsWithStats((alpha > .5).astype(np.uint8), connectivity=8)
    order = sorted(range(1, count), key=lambda i: -stats[i, cv2.CC_STAT_AREA])
    big = [i for i in order if stats[i, cv2.CC_STAT_AREA] > .004 * alpha.size][:most]
    if len(big) < 2:
        return [alpha] if big else []
    grown = cv2.dilate((alpha > .02).astype(np.uint8), np.ones((3, 3), np.uint8))
    near = np.stack([cv2.distanceTransform((marks != i).astype(np.uint8), cv2.DIST_L2, 3) for i in big]).argmin(0)
    return [np.where((near == n) & (grown > 0), alpha, 0).astype(np.float32) for n in range(len(big))]


def _unlit(color: np.ndarray, solid: np.ndarray) -> np.ndarray:
    """The colour without most of the light painted into it, so that Blender's lights can do that job."""
    lab = cv2.cvtColor(color, cv2.COLOR_BGR2LAB).astype(np.float32)
    light, weight, reach = lab[..., 0], solid.astype(np.float32), max(3, max(color.shape[:2]) // 9) | 1
    smooth = cv2.GaussianBlur(light * weight, (0, 0), reach) / np.maximum(cv2.GaussianBlur(weight, (0, 0), reach), 1e-3)
    usual = float(np.median(light[solid])) if solid.any() else 128.0
    flat = light - .65 * (smooth - usual)
    roof = float(np.percentile(flat[solid], 96)) if solid.any() else 255.0
    lab[..., 0] = np.clip(np.where(flat > roof, roof + (flat - roof) * .25, flat), 0, 255)   # painted highlights would stay put when the light moves
    return cv2.cvtColor(lab.astype(np.uint8), cv2.COLOR_LAB2BGR)


def maps(color: np.ndarray, alpha: np.ndarray, detail: float = .35, mark: bool = False) -> dict[str, np.ndarray]:
    """color, height (16 bit: 0 at the outline), normal and rough, all worked out from the picture alone: a good guess, not a scan.
    mark: a flat symbol, so a level face with rounded edges instead of a soft body."""
    solid = alpha > .5
    grey = cv2.cvtColor(color, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255
    reach = cv2.distanceTransform(solid.astype(np.uint8), cv2.DIST_L2, 5)
    thick = max(1.0, float(np.percentile(reach[solid], 97)) if solid.any() else 1.0)
    inside = np.clip(reach / thick, 0, 1)
    body = np.sin(inside * np.pi / 2)   # round like a pebble, full in the middle
    body = cv2.GaussianBlur(body, (0, 0), max(1.0, thick * .06)) * solid
    far, near = (cv2.GaussianBlur(grey, (0, 0), s) for s in (max(2.0, thick * .25), max(.8, thick * .012)))
    form = np.clip((near - far) * 2.2, -1, 1) * np.clip(reach / (thick * .22 + 1), 0, 1)   # what is lighter than its surroundings stands out a little
    height = np.clip(body * (1 - detail * .5) + form * detail * .5, 0, 1) * solid
    if mark:   # thin points get a lower edge by themselves, so they stay sharp
        height = cv2.GaussianBlur(np.sin(np.clip(reach / max(2.0, thick * .6), 0, 1) * np.pi / 2).astype(np.float32), (0, 0), max(1.0, thick * .05)) * solid
    fine = cv2.GaussianBlur(grey, (0, 0), .8) - cv2.GaussianBlur(grey, (0, 0), 6)
    dx, dy = (cv2.Sobel(fine, cv2.CV_32F, *d, ksize=3) * 1.6 * inside for d in ((1, 0), (0, 1)))
    normal = np.dstack([-dx, dy, np.ones_like(dx)])
    normal /= np.linalg.norm(normal, axis=2, keepdims=True)
    hsv = cv2.cvtColor(color, cv2.COLOR_BGR2HSV).astype(np.float32) / 255
    shine = cv2.GaussianBlur(np.clip((hsv[..., 2] - .78) / .22, 0, 1) * np.clip(1 - hsv[..., 1] * 1.4, 0, 1), (0, 0), 2)
    grain = np.clip(cv2.GaussianBlur(np.abs(fine), (0, 0), 3) * 9, 0, 1)
    rough = np.clip(.42 + .3 * grain - .3 * shine, .06, .95)
    return {"color": _unlit(color, solid), "height": (height * 65535).astype(np.uint16), "normal": ((normal[..., ::-1] * .5 + .5) * 255).astype(np.uint8),
            "rough": (rough * 255).astype(np.uint8)}


def _behind(picture: np.ndarray, hidden: np.ndarray) -> np.ndarray:
    """The background with the objects gone. Large gaps are filled with soft colour: a stage for the 3D, not a photograph."""
    h, w = picture.shape[:2]
    share = min(1.0, 420 / max(h, w))
    small = cv2.resize(picture, None, fx=share, fy=share, interpolation=cv2.INTER_AREA)
    hole = cv2.resize(hidden.astype(np.uint8), small.shape[1::-1], interpolation=cv2.INTER_NEAREST)
    hole = cv2.dilate(hole, np.ones((9, 9), np.uint8))
    if hole.all():
        return np.full_like(picture, np.median(picture.reshape(-1, 3), axis=0).astype(np.uint8))
    filled = cv2.inpaint(small, hole, 5, cv2.INPAINT_TELEA)
    soft = cv2.GaussianBlur(filled, (0, 0), 9)
    edge = cv2.GaussianBlur(hole.astype(np.float32), (0, 0), 3)[..., None]
    big = cv2.resize((filled * (1 - edge) + soft * edge).astype(np.uint8), (w, h), interpolation=cv2.INTER_CUBIC)
    gone = cv2.GaussianBlur(cv2.dilate(hidden.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(np.float32), (0, 0), max(1.5, max(h, w) / 500))[..., None]
    gone = np.maximum(gone, hidden[..., None])
    return (picture * (1 - gone) + big * gone).astype(np.uint8)


def _plain(color: np.ndarray, solid: np.ndarray) -> bool:
    """A flat mark or symbol: little happens inside its outline, so a real solid with a clean bevel suits it better than a soft form."""
    grey = cv2.GaussianBlur(cv2.cvtColor(color, cv2.COLOR_BGR2GRAY), (0, 0), 1.2).astype(np.float32)
    core = cv2.erode(solid.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
    if core.sum() < 200:
        return True
    return float(np.hypot(cv2.Sobel(grey, cv2.CV_32F, 1, 0), cv2.Sobel(grey, cv2.CV_32F, 0, 1))[core].mean()) < 5


def _save(path: Path, picture: np.ndarray) -> None:
    done, data = cv2.imencode(".png", picture)
    if not done:
        raise ValueError(f"could not write {path.name}")
    path.write_bytes(data.tobytes())


def split(picture: Path, out: Path, parts: list[dict] | None = None, detail: float = .35) -> dict:
    """Take the picture apart. parts: [{"name","box":[x,y,w,h]}], front first, when the agent knows what should be separate."""
    raw = np.frombuffer(Path(picture).read_bytes(), np.uint8)
    image = cv2.imdecode(raw, cv2.IMREAD_UNCHANGED)
    if image is None or image.ndim < 2:
        raise ValueError("this file is not a picture that can be read")
    if image.dtype != np.uint8:
        image = cv2.normalize(image, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)
    if image.ndim == 2:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    if (share := LARGEST / max(image.shape[:2])) < 1:
        image = cv2.resize(image, None, fx=share, fy=share, interpolation=cv2.INTER_AREA)
    if min(image.shape[:2]) < 32:
        raise ValueError("the picture is too small to take apart")
    if (share := SMALLEST / max(image.shape[:2])) > 1:
        if image.shape[2] == 4:   # clear pixels have no colour of their own and must not bleed into the edge
            thin = image[..., 3:].astype(np.float32) / 255
            big = cv2.resize(np.dstack([image[..., :3] * thin, thin]), None, fx=share, fy=share, interpolation=cv2.INTER_CUBIC)
            big[..., 3] = cv2.GaussianBlur(big[..., 3], (0, 0), share * .45)
            image = np.dstack([np.clip(big[..., :3] / np.maximum(big[..., 3:], .02), 0, 255), np.clip(big[..., 3:], 0, 1) * 255]).astype(np.uint8)
        else:
            image = cv2.resize(image, None, fx=share, fy=share, interpolation=cv2.INTER_CUBIC)
    h, w = image.shape[:2]
    color, own = image[..., :3].copy(), image[..., 3].astype(np.float32) / 255 if image.shape[2] == 4 and image[..., 3].min() < 250 else None

    found: list[tuple[str, np.ndarray]] = []
    taken = np.zeros((h, w), np.float32)
    for i, part in enumerate((parts or [])[:MOST]):
        box = part.get("box")
        if not (isinstance(box, (list, tuple)) and len(box) == 4 and all(isinstance(v, (int, float)) and np.isfinite(v) for v in box)):
            raise ValueError("each part needs a box: [x, y, width, height] in shares of the picture, 0 to 1")
        x, y, bw, bh = (float(v) for v in box)
        room = .08 * max(bw, bh)
        x0, y0 = max(0, int((x - room) * w)), max(0, int((y - room) * h))
        x1, y1 = min(w, int((x + bw + room) * w)), min(h, int((y + bh + room) * h))
        if x1 - x0 < 16 or y1 - y0 < 16:
            raise ValueError(f"the box of part {i + 1} is empty or outside the picture")
        whole = np.zeros((h, w), np.float32)
        whole[y0:y1, x0:x1] = own[y0:y1, x0:x1] if own is not None else matte(color[y0:y1, x0:x1])
        whole = np.minimum(whole, 1 - taken)   # what is in front is taken out of what is behind
        if (whole > .5).sum() < .0008 * h * w:
            raise ValueError(f"nothing stands out inside the box of '{part.get('name') or i + 1}'")
        taken = np.maximum(taken, whole)
        found.append((str(part.get("name") or f"part {i + 1}"), whole))
    if not parts:
        whole = own if own is not None else matte(color)
        found = [(f"part {i + 1}", a) for i, a in enumerate(_apart(whole, MOST))]
        taken = np.max([a for _, a in found], axis=0) if found else taken
        if not found:
            raise ValueError("no object stands out from the background; name the parts with boxes")

    out.mkdir(parents=True, exist_ok=True)
    layers, used = [], set()
    for i, (name, alpha) in enumerate(found):
        slug = re.sub(r"[^\w]+", "-", name.lower(), flags=re.UNICODE).strip("-")[:40] or f"part-{i + 1}"
        while slug in used or slug in ("background", "layers"):
            slug += "-2"
        used.add(slug)
        ys, xs = np.where(alpha > .02)
        pad = max(3, round(max(h, w) * .006))
        x0, x1, y0, y1 = max(0, xs.min() - pad), min(w, xs.max() + pad + 1), max(0, ys.min() - pad), min(h, ys.max() + pad + 1)
        piece, clear = color[y0:y1, x0:x1], alpha[y0:y1, x0:x1]
        solid = clear > .5
        if (~solid).any() and solid.any():   # carry the object's own colour past its edge, or the background shows as a fringe
            _, near = cv2.distanceTransformWithLabels((~cv2.erode(solid.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
            core = cv2.erode(solid.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
            if core.any():
                table = np.zeros((near.max() + 1, 3), np.uint8)
                table[near[core]] = piece[core]
                piece = np.where(core[..., None], piece, table[near])
        plain = _plain(piece, solid)
        made, a8 = maps(piece, clear, detail, plain), (clear * 255).astype(np.uint8)
        _save(out / f"{slug}.png", np.dstack([piece, a8]))
        _save(out / f"{slug}-color.png", np.dstack([made["color"], a8]))
        for kind in ("height", "normal", "rough"):
            _save(out / f"{slug}-{kind}.png", made[kind])
        pw, ph, longest = x1 - x0, y1 - y0, max(h, w)
        layers.append({
            "name": name, "file": f"{slug}.png", "box": [round(float(v), 4) for v in (x0 / w, y0 / h, pw / w, ph / h)], "share": round(float(solid.sum() / (h * w)), 4),
            "flat_mark": plain,
            "object": {"id": slug, "type": "form", "src": f"{slug}.png", "depth": .1 if plain else .28, **({"back": 1} if plain else {}),
                       "at": [round(float(((x0 + x1) / 2 - w / 2) / longest * UNITS), 3), round((.04 if plain else .45) * (i - (len(found) - 1) / 2), 3), round(float((h / 2 - (y0 + y1) / 2) / longest * UNITS), 3)],
                       "scale": round(float(max(pw, ph) / longest * UNITS), 3)}})
    _save(out / "background.png", _behind(color, taken > .04))
    sheet = {"picture": Path(picture).name, "size": [w, h], "layers": layers, "background": "background.png"}
    (out / "layers.json").write_text(json.dumps(sheet, indent=1, ensure_ascii=False), encoding="utf-8")
    return sheet


def main(args: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if len(args) < 2:
        print(__doc__)
        return 2
    parts = [{"name": n, "box": [float(v) for v in b.split(",")]} for n, _, b in (a.rpartition(":") for a in args[2:])]
    try:
        print(json.dumps(split(Path(args[0]), Path(args[1]), parts or None), indent=1, ensure_ascii=False))
    except (ValueError, OSError) as problem:
        print(f"Could not take it apart: {problem}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
