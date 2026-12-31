"""The storyboard behind a video: shots with script, animation and layers, in video/storyboard.json.

    python storyboard.py score [project folder]
    python storyboard.py build [project folder]          # storyboard -> video/timeline.json
    python storyboard.py cut  image boxes.json out_dir   # cut a frame into animatable PNG layers
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import video_studio

STORYBOARD = "video/storyboard.json"
PURPOSES = ("hook", "problem", "value", "proof", "transition", "cta")
FORMATS = {"reel": (1080, 1920, 7, 30), "ad": (1080, 1920, 6, 30), "feed": (1080, 1350, 6, 60),
           "promo": (1920, 1080, 15, 60), "explainer": (1920, 1080, 30, 120), "cartoon": (1920, 1080, 15, 120)}
# criteria only a viewer can judge; the agent fills them in with what it compared against
JUDGED = ("taste", "brand_fit", "originality", "credibility")
_TEXT = ("visual", "script", "on_screen", "animation", "lighting", "sound", "image", "prompt")


def clean(data) -> dict:
    if not isinstance(data, dict) or not isinstance(data.get("shots", []), list):
        raise ValueError("not a storyboard: expected an object with 'shots'")
    n = video_studio._number
    out = {"title": str(data.get("title") or "")[:200], "concept": str(data.get("concept") or "")[:1000],
           "audience": str(data.get("audience") or "")[:300],
           "format": data.get("format") if data.get("format") in FORMATS else "reel", "shots": [], "review": {},
           "style": str(data.get("style") or "")[:1000],   # the look every picture shares
           "research": [{"note": str(r.get("note") or "")[:500], "source": str(r.get("source") or "")[:300]}
                        for r in (data.get("research") or [])[:40] if isinstance(r, dict) and r.get("note")]}
    video = video_studio.CHOICES["video"]
    for i, shot in enumerate(data.get("shots", [])[:100]):
        if not isinstance(shot, dict):
            raise ValueError(f"shot {i} is not an object")
        item = {"id": str(shot.get("id") or f"shot-{i + 1}")[:64], "seconds": n(shot.get("seconds"), 2.5, 0.3, 60),
                "purpose": shot.get("purpose") if shot.get("purpose") in PURPOSES else "value"}
        item.update({k: str(shot.get(k) or "")[:1000] for k in _TEXT})
        item.update({k: shot.get(k) if shot.get(k) in video[k] else video[k][0] for k in ("motion", "transition", "look")})
        item["elements"] = []
        for e in (shot.get("elements") or [])[:30]:
            if isinstance(e, dict):
                item["elements"].append({
                    "name": str(e.get("name") or "element")[:80], "type": str(e.get("type") or "icon")[:20],
                    "src": str(e.get("src") or "")[:1000],
                    "anim": e.get("anim") if e.get("anim") in video_studio.CHOICES["elements"]["anim"] else "pop",
                    "x": n(e.get("x"), 0.5, 0, 1), "y": n(e.get("y"), 0.5, 0, 1), "width": n(e.get("width"), 0.3, 0.02, 1),
                    "delay": n(e.get("delay"), 0, 0, 60), "shadow": n(e.get("shadow"), 0, 0, 1)})
        out["shots"].append(item)
    review = data.get("review") if isinstance(data.get("review"), dict) else {}
    for key in JUDGED:
        entry = review.get(key)
        if isinstance(entry, dict) and entry.get("evidence"):
            out["review"][key] = {"score": n(entry.get("score"), 0, 0, 10), "evidence": str(entry["evidence"])[:600]}
    return out


def load(folder: Path) -> dict:
    path = folder / STORYBOARD
    if not path.is_file():
        return {"storyboard": clean({}), "rev": "", "error": ""}
    rev = str(path.stat().st_mtime_ns)
    try:
        return {"storyboard": clean(json.loads(path.read_text(encoding="utf-8-sig"))), "rev": rev, "error": ""}
    except (OSError, ValueError) as exc:
        return {"storyboard": None, "rev": rev, "error": f"{STORYBOARD} cannot be read: {exc}"[:300]}


def save(folder: Path, data) -> dict:
    board = clean(data)
    path = folder / STORYBOARD
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".json.part")
    part.write_text(json.dumps(board, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(part, path)
    return {"storyboard": board, "rev": str(path.stat().st_mtime_ns), "error": ""}


def score(folder: Path, data) -> dict:
    """Checks that can be measured from the plan, against short-form rules of thumb. Not predicted performance."""
    board = clean(data)
    shots = board["shots"]
    checks = []

    def check(name, weight, part, note):
        checks.append({"name": name, "points": round(weight * max(0, min(1, part))), "of": weight, "note": note})

    total = sum(s["seconds"] for s in shots)
    low, high = FORMATS[board["format"]][2:]
    first = shots[0] if shots else None
    hook = bool(first) and [bool(first["on_screen"]) and len(first["on_screen"].split()) <= 7, first["seconds"] <= 3,
                            first["motion"] != "none" or any(e["anim"] != "none" for e in first["elements"])]
    check("Hook", 20, sum(hook) / 3 if hook else 0, "first shot: 7 words or fewer on screen, 3s or shorter, moving")
    check("Length", 10, 1 if low <= total <= high else 0, f"{total:.1f}s, target {low}-{high}s")
    longest = max((s["seconds"] for s in shots), default=0)
    check("Pacing", 15, (len(shots) >= 4) * 0.4 + (bool(shots) and total / len(shots) <= 4) * 0.3 + (0 < longest <= 5) * 0.3,
          f"{len(shots)} shots, longest {longest:.1f}s")
    crowded = [i + 1 for i, s in enumerate(shots) if len(s["on_screen"].split()) / s["seconds"] > 3]
    check("Readability", 10, 1 - len(crowded) / len(shots) if shots else 0,
          f"over 3 words a second in shots {crowded}" if crowded else "3 words a second or fewer")
    moves = {v for s in shots for v in [s["motion"], s["transition"], *[e["anim"] for e in s["elements"]]] if v != "none"}
    check("Motion variety", 10, len(moves) / 4, f"{len(moves)} kinds of movement")
    layers = sum(bool(e["src"]) for s in shots for e in s["elements"])
    check("Layers", 10, layers / (2 * len(shots)) if shots else 0, f"{layers} cut-out layers across {len(shots)} shots")
    art = sum(bool(s["image"]) and (folder / s["image"]).is_file() for s in shots)
    check("Artwork", 5, art / len(shots) if shots else 0, f"{art} of {len(shots)} shots have a frame")
    scripted = sum(bool(s["script"] or s["sound"]) for s in shots)
    check("Script and sound", 10, scripted / len(shots) if shots else 0, f"{scripted} of {len(shots)} shots")
    check("Call to action", 10, 1 if shots and shots[-1]["purpose"] == "cta" and shots[-1]["on_screen"] else 0,
          "last shot: purpose cta with on-screen words")
    judged = board["review"]
    return {"measured": sum(c["points"] for c in checks), "checks": checks, "judged": judged,
            "unjudged": [k for k in JUDGED if k not in judged],
            "note": "Rules of thumb for the plan, not measured market performance."}


def to_timeline(data, audio=()) -> dict:
    board = clean(data)
    timeline = video_studio.empty()
    timeline["width"], timeline["height"] = FORMATS[board["format"]][:2]
    tracks, at = timeline["tracks"], 0.0
    for s in board["shots"]:
        seconds = s["seconds"]
        if s["image"]:
            tracks["video"].append({"id": s["id"], "src": s["image"], "start": at, "in": 0, "out": seconds,
                                    "motion": s["motion"], "transition": s["transition"], "look": s["look"]})
        for i, e in enumerate(s["elements"]):
            if e["src"] and e["delay"] < seconds:
                tracks["elements"].append({**e, "id": f"{s['id']}-e{i}", "start": at + e["delay"],
                                           "duration": seconds - e["delay"]})
        if s["on_screen"]:
            tracks["titles"].append({"id": f"{s['id']}-t", "text": s["on_screen"], "start": at, "duration": seconds,
                                     "x": 0.5, "y": 0.2, "size": 80 if s["purpose"] == "hook" else 64, "anim": "rise"})
        at += seconds
    tracks["audio"] = list(audio)
    return video_studio.clean(timeline)


def build(folder: Path, data) -> dict:
    """Write the timeline from the storyboard, keeping its sound and the previous file as .bak."""
    old = video_studio.load(folder)["timeline"]
    path = folder / video_studio.TIMELINE
    if path.is_file():
        path.with_suffix(".json.bak").write_bytes(path.read_bytes())
    return video_studio.save(folder, to_timeline(data, old["tracks"]["audio"] if old else ()))


def cut(image: Path, boxes: list, out: Path) -> list[str]:
    """boxes: [{name, box:[left, top, right, bottom] as fractions, key: true to remove the flat background}]"""
    from PIL import Image, ImageChops, ImageFilter

    source = Image.open(image).convert("RGBA")
    w, h = source.size
    out.mkdir(parents=True, exist_ok=True)
    made = []
    for i, spec in enumerate(boxes):
        left, top, right, bottom = spec["box"]
        part = source.crop((round(left * w), round(top * h), round(right * w), round(bottom * h)))
        if spec.get("key"):  # the corner colour is the background; soft edge between 24 and 72 levels away from it
            flat = Image.new("RGB", part.size, part.getpixel((0, 0))[:3])
            r, g, b = ImageChops.difference(part.convert("RGB"), flat).split()
            far = ImageChops.lighter(ImageChops.lighter(r, g), b)
            alpha = far.point(lambda v: max(0, min(255, (v - 24) * 255 // 48)))
            part.putalpha(ImageChops.darker(alpha.filter(ImageFilter.GaussianBlur(0.6)), part.getchannel("A")))
        name = "".join(c if c.isalnum() or c in "-_" else "-" for c in str(spec.get("name") or f"layer{i + 1}"))[:60]
        target = out / f"{name}.png"
        while target.exists():
            target = out / f"{target.stem}-{i + 1}.png"
        part.save(target)
        made.append(str(target))
    return made


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["cut"] and len(args) == 4:
        print("\n".join(cut(Path(args[1]), json.loads(Path(args[2]).read_text(encoding="utf-8-sig")), Path(args[3]))))
    elif args[:1] in (["score"], ["build"]):
        root = Path(args[1] if len(args) > 1 else ".")
        found = load(root)
        if found["error"] or not found["rev"]:
            raise SystemExit(found["error"] or f"no {STORYBOARD} in {root.resolve()}")
        if args[0] == "score":
            print(json.dumps(score(root, found["storyboard"]), indent=2, ensure_ascii=False))
        else:
            build(root, found["storyboard"])
            print(f"wrote {video_studio.TIMELINE}")
    else:
        raise SystemExit(__doc__)
