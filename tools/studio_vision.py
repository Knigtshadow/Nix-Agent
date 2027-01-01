"""The studio's eyes: a fast preview rendered by the export engine, a contact sheet, and checks.

The editor shows the result under Preview; the agent runs this file and looks at the sheet.
    python {ORION}/tools/studio_vision.py        (from the project folder)
"""
from __future__ import annotations

import copy
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageStat

import media_tools
import video_render
import video_studio

PREVIEW = "video/previews/preview.mp4"
SHEET = "video/previews/sheet.png"
_SHORT = 360    # the preview's shorter side
_FRAMES = 20


def small(timeline: dict) -> dict:
    """The same timeline on a smaller canvas; every position is relative, so it looks the same."""
    out = copy.deepcopy(timeline)
    k = min(1.0, _SHORT / min(out["width"], out["height"]))
    out["width"], out["height"] = round(out["width"] * k / 2) * 2, round(out["height"] * k / 2) * 2
    return out


def text_issues(timeline: dict) -> list[dict]:
    width, height = timeline["width"], timeline["height"]
    scale = min(width, height) / 1080
    font = next((f for f in video_render._FONTS if Path(f).is_file()), None)
    found = []
    for title in timeline["tracks"]["titles"]:
        label = f"“{title['text'].splitlines()[0][:30]}”" if title["text"].strip() else "a title"

        def add(text, at=title["start"]):
            found.append({"at": round(at, 2), "level": "warn", "text": f"{label} {text}"})

        if title["size"] < 40:
            add(f"is size {title['size']:.0f}: too small to read on a phone (use 40 or more).")
        if font:
            face = ImageFont.truetype(font, max(4, round(title["size"] * scale)))
            for line in title["text"].split("\n"):
                half = face.getlength(line) / 2
                if title["x"] * width - half < 0 or title["x"] * width + half > width:
                    add("runs off the side of the frame.")
                    break
        if height > width and not 0.1 <= title["y"] <= 0.8:
            add("sits where a reel's captions and buttons cover it (keep y between 0.1 and 0.8).")
        words = len(title["text"].split())
        if title["duration"] < words / 3:
            add(f"has {words} words on screen for only {title['duration']:.1f}s.")
    return found


def frame_issues(shots: list[tuple[float, Image.Image]]) -> list[dict]:
    found, still_since, before = [], None, None
    for i, (at, image) in enumerate(shots):
        grey = image.convert("L")
        light = ImageStat.Stat(grey).mean[0]
        if ImageStat.Stat(grey).extrema[0][1] < 30:
            found.append({"at": at, "level": "error", "text": "the frame is blank."})
        elif i == 0 and light < 35:
            found.append({"at": at, "level": "warn", "text": "the opening frame is very dark; the first frame has to stop the scroll."})
        if before is not None and ImageStat.Stat(ImageChops.difference(grey, before)).mean[0] < 0.6:
            still_since = shots[i - 1][0] if still_since is None else still_since
            if at - still_since >= 3:
                found.append({"at": still_since, "level": "warn", "text": "nothing changes for 3 seconds or more."})
                still_since = at
        else:
            still_since = None
        before = grey
    return found


def _peak(video: Path) -> float | None:
    log = subprocess.run([media_tools.find("ffmpeg"), "-hide_banner", "-nostats", "-i", str(video), "-vn",
                          "-af", "volumedetect", "-f", "null", "-"], capture_output=True, timeout=300,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stderr.decode("utf-8", "replace")
    found = re.search(r"max_volume: (-?[\d.]+) dB", log)
    return float(found[1]) if found else None


def _sheet(shots: list[tuple[float, Image.Image]], out: Path) -> None:
    w, h = shots[0][1].size
    k = 320 / max(w, h)
    w, h = round(w * k), round(h * k)
    columns = 4 if h > w else 3
    sheet = Image.new("RGB", (columns * (w + 8) + 8, -(-len(shots) // columns) * (h + 26) + 8), "#202024")
    draw = ImageDraw.Draw(sheet)
    for i, (at, image) in enumerate(shots):
        x, y = 8 + i % columns * (w + 8), 8 + i // columns * (h + 26)
        sheet.paste(image.resize((w, h)), (x, y))
        draw.text((x + 2, y + h + 4), f"{at:.2f}s", fill="#ffffff")
    sheet.save(out)


def review(folder: Path, data, resolve) -> dict:
    """Render the preview and the contact sheet under video/previews/ and list what looks wrong."""
    timeline = video_studio.clean(data)
    video, sheet = folder / PREVIEW, folder / SHEET
    video.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="orion-preview-") as work:
        args, total = video_render.build(small(timeline), resolve, Path(work))
        media_tools.run("ffmpeg", *args, str(video), timeout=900, cwd=work)
        count = min(_FRAMES, max(2, round(total) + 1))
        times = [0.0] + [round((total - 0.1) * i / (count - 1), 2) for i in range(1, count)]
        shots = []
        for i, at in enumerate(times):
            frame = Path(work) / f"f{i}.png"
            media_tools.run("ffmpeg", "-v", "error", "-y", "-ss", f"{at:.3f}", "-i", str(video),
                            "-frames:v", "1", str(frame))
            if frame.is_file():
                with Image.open(frame) as image:
                    shots.append((at, image.convert("RGB")))
    issues = text_issues(timeline) + (frame_issues(shots) if shots else [])
    peak = _peak(video)
    if peak is None:
        issues.append({"at": 0, "level": "warn", "text": "there is no sound."})
    elif peak > -1:
        issues.append({"at": 0, "level": "warn", "text": f"the sound peaks at {peak:.1f} dB and may clip; lower the volume."})
    if shots:
        _sheet(shots, sheet)
    return {"preview": PREVIEW, "sheet": SHEET, "seconds": round(total, 2),
            "issues": sorted(issues, key=lambda x: x["at"])}


if __name__ == "__main__":
    here = Path.cwd()
    loaded = video_studio.load(here)
    if loaded["error"] or not loaded["rev"]:
        sys.exit(loaded["error"] or f"no {video_studio.TIMELINE} in {here}")
    print(json.dumps(review(here, loaded["timeline"], lambda src: here / src), indent=2, ensure_ascii=False))
