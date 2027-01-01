"""Montage: join finished scenes and clips into one film, of any length, the way an editor does.

    python montage.py plan reel 20            a shot plan with a rhythm: lengths, sizes, where to breathe
    python montage.py plan film 900
    python montage.py check film.json         what an editor would object to, before rendering
    python montage.py check finished.mp4      the same, from the cuts found in a video
    python montage.py build film.json         the film, next to film.json (film.mp4)

film.json: {"width","height","fps","kind","loudness","scenes":[...],"music":{"src","volume"}}
- loudness: LUFS of the whole film, -31 to -9. Left out: -14 for reel, ad and explainer, -16 for the others.
A scene: {"src","in","out","size","join","over","lead","tail","volume","say"}
- join, how this scene begins: cut (default), dissolve (time passes), dip (a chapter ends); over: its seconds.
- lead: seconds its own sound starts before its picture (J-cut). tail: seconds its sound goes on under the next one (L-cut).
- size: wide, medium, close, detail or graphic. say: true when somebody speaks in it.
Each scene is rendered once and kept, so changing one does not render the others again.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import math
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

import media_tools

RATE = 48000
JOINS = ("cut", "dissolve", "dip")
SIZES = ("wide", "medium", "close", "detail", "graphic")
# kind -> usual shot length in seconds, longest time without a change, loudness, and its parts: (name, share of the film, tempo; above 1 is slower)
# The lengths are working values for planning, not measurements. Feature films average about 4 seconds a shot today (Cutting and others).
KINDS = {
    "reel": (1.5, 3.0, -14, (("hook", .12, .6), ("build", .5, 1.0), ("turn", .23, .8), ("payoff", .15, 1.4))),
    "ad": (1.8, 3.5, -14, (("hook", .12, .6), ("problem", .2, 1.0), ("proof", .45, .9), ("offer", .23, 1.3))),
    "explainer": (3.5, 8.0, -14, (("hook", .08, .6), ("problem", .2, 1.0), ("how it works", .47, 1.1), ("proof", .15, .9), ("next step", .1, 1.2))),
    "documentary": (5.0, 14.0, -16, (("cold open", .06, .6), ("world", .2, 1.2), ("question", .24, 1.0), ("evidence", .32, .9), ("answer", .18, 1.3))),
    "film": (4.0, 20.0, -16, (("opening", .08, 1.3), ("setup", .17, 1.1), ("complication", .25, 1.0), ("development", .25, .9), ("climax", .18, .6), ("after", .07, 1.6))),
}


# ---------- rhythm ----------

def plan(kind: str, seconds: float) -> dict:
    """Shots with uneven lengths: runs of quick ones, then a breath. An even row of equal shots reads as a slideshow."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of: {', '.join(KINDS)}")
    if not 3 <= seconds <= 4 * 3600:
        raise ValueError("seconds must be from 3 to 14400")
    usual, longest, loud, parts = KINDS[kind]
    wave, start, out = (1.25, .8, .65, .9, 1.5, .7, 1.05, .6, 1.3), 0.0, []
    for name, share, tempo in parts:
        room = seconds * share
        many = max(1, round(room / (usual * tempo)))
        weights = [wave[(len(out) + i) % len(wave)] for i in range(many)]
        for i, w in enumerate(weights):
            long = min(room * w / sum(weights), longest) if many > 1 else room
            size = "wide" if i == 0 and name not in ("hook", "cold open") else ("close", "medium", "detail", "medium", "wide")[i % 5]
            out.append({"part": name, "start": round(start, 2), "seconds": round(long, 2), "size": size})
            start += long
    return {"kind": kind, "seconds": round(start, 2), "shots": out, "loudness": loud}


def rhythm(lengths: list[float], kind: str, sizes: list[str] | None = None) -> list[str]:
    """What is wrong with the pace, in words that say where."""
    usual, longest, _, _ = KINDS[kind]
    at, out = np.concatenate([[0], np.cumsum(lengths)]), []
    when = lambda i: f"shot {i + 1} at {int(at[i] // 60)}:{at[i] % 60:04.1f}"
    if lengths and lengths[0] > {"reel": 2.5, "ad": 2.5, "explainer": 5}.get(kind, longest):
        out.append(f"nothing changes for the first {lengths[0]:.1f}s: cut or move something sooner")
    out += [f"{when(i)} holds {n:.1f}s: shorten it, or make something happen inside it" for i, n in enumerate(lengths) if i and n > longest][:6]
    out += [f"{when(i)} lasts {n:.2f}s: too short to read" for i, n in enumerate(lengths) if n < .25][:6]
    for i in range(len(lengths) - 4):
        five = lengths[i:i + 5]
        if max(five) - min(five) < .12 * (sum(five) / 5):
            out.append(f"{when(i)}: five shots of the same length in a row, it will feel like a slideshow. Shorten two and let one breathe")
            break
    if len(lengths) >= 8 and np.std(lengths) / np.mean(lengths) < .25:
        out.append("every shot is about the same length: give the film quick runs and pauses")
    for i in range(len(sizes or []) - 2):
        if sizes[i] and sizes[i] == sizes[i + 1] == sizes[i + 2] and sizes[i] != "graphic":
            out.append(f"{when(i)}: three {sizes[i]} shots in a row. Change the size, or the cuts will look like jumps")
            break
    return out


def found_cuts(video: Path) -> tuple[list[float], float]:
    """Shot lengths of a finished video, and how long it is."""
    done = subprocess.run([media_tools.find("ffmpeg"), "-hide_banner", "-i", str(video), "-an", "-vf", "scale=320:-2,select='gt(scene,0.3)',showinfo", "-f", "null", "-"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3600)
    total = re.search(r"Duration: (\d+):(\d+):([\d.]+)", done.stderr)
    if done.returncode or not total:
        raise ValueError(f"cannot read {video.name}")
    long = int(total[1]) * 3600 + int(total[2]) * 60 + float(total[3])
    marks = [0.0, *(float(x) for x in re.findall(r"pts_time:([\d.]+)", done.stderr)), long]
    return [b - a for a, b in zip(marks, marks[1:]) if b - a > .001], long


# ---------- the film file ----------

def _num(value, default: float | None, low: float, high: float, name: str) -> float | None:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{name} must be a number from {low:g} to {high:g}")
    return float(value)


def _about(path: Path) -> tuple[float, bool, bool]:
    """Seconds, has a picture, has sound."""
    raw = json.loads(media_tools.run("ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type", "-of", "json", str(path)))
    kinds = {s.get("codec_type") for s in raw.get("streams", [])}
    return float(raw.get("format", {}).get("duration") or 0), "video" in kinds, "audio" in kinds


def read(path: Path) -> dict:
    """film.json checked, with every time in whole frames."""
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or not isinstance(data.get("scenes"), list) or not data["scenes"]:
        raise ValueError("film.json needs a list of scenes")
    fps = int(_num(data.get("fps"), 30, 12, 60, "fps"))
    film = {"width": int(_num(data.get("width"), 1920, 64, 3840, "width")) // 2 * 2, "height": int(_num(data.get("height"), 1080, 64, 3840, "height")) // 2 * 2,
            "fps": fps, "kind": data.get("kind") if data.get("kind") in KINDS else "film", "loudness": _num(data.get("loudness"), None, -31, -9, "loudness"), "scenes": [], "music": None}
    known = {}
    for i, one in enumerate(data["scenes"]):
        name = f"scene {i + 1}"
        if not isinstance(one, dict) or not one.get("src"):
            raise ValueError(f"{name} needs src")
        src = (path.parent / str(one["src"])).resolve()
        if not src.is_file():
            raise ValueError(f"{name}: there is no file {one['src']}")
        if src not in known:
            known[src] = _about(src)
        long, picture, sound = known[src]
        if not picture:
            raise ValueError(f"{name}: {src.name} has no picture")
        begin = _num(one.get("in"), 0, 0, 1e6, f"{name}: in")
        end = min(_num(one.get("out"), long, 0, 1e6, f"{name}: out"), long)
        frames = round((end - begin) * fps)
        if frames < 2:
            raise ValueError(f"{name}: out must be after in, inside the {long:.2f}s of {src.name}")
        join = one.get("join") or "cut"
        if join not in JOINS:
            raise ValueError(f"{name}: join must be {', '.join(JOINS)}")
        over = 0 if join == "cut" or i == 0 else max(2, round(_num(one.get("over"), .5, .04, 5, f"{name}: over") * fps))
        film["scenes"].append({"src": src, "in": begin, "frames": frames, "join": join if over else "cut", "over": over, "sound": sound, "size": one.get("size") if one.get("size") in SIZES else "",
                               "lead": _num(one.get("lead"), 0, 0, 10, f"{name}: lead"), "tail": _num(one.get("tail"), 0, 0, 10, f"{name}: tail"),
                               "volume": _num(one.get("volume"), 1, 0, 4, f"{name}: volume"), "say": one.get("say") is True, "long": long})
    for i, one in enumerate(film["scenes"]):
        after = film["scenes"][i + 1]["over"] if i + 1 < len(film["scenes"]) and film["scenes"][i + 1]["join"] == "dissolve" else 0
        if (one["over"] if one["join"] == "dissolve" else 0) + after >= one["frames"]:
            raise ValueError(f"scene {i + 1} is shorter than the dissolves around it")
    at = 0
    for one in film["scenes"]:
        at -= one["over"] if one["join"] == "dissolve" else 0
        one["at"] = at
        at += one["frames"]
    film["frames"] = at
    if isinstance(data.get("music"), dict) and data["music"].get("src"):
        src = (path.parent / str(data["music"]["src"])).resolve()
        if not src.is_file():
            raise ValueError(f"there is no music file {data['music']['src']}")
        film["music"] = {"src": src, "volume": _num(data["music"].get("volume"), .35, 0, 2, "music volume")}
    return film


def _glimpse(film: dict, src: Path, at: float) -> np.ndarray | None:
    """One small grey picture, laid in the film's frame."""
    w, h = 96, max(8, round(96 * film["height"] / film["width"]))
    try:
        raw = media_tools.run("ffmpeg", "-v", "error", "-ss", f"{max(0, at - .5 / film['fps']):.5f}", "-i", str(src), "-frames:v", "1", "-vf",
                              f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:-1:-1", "-f", "rawvideo", "-pix_fmt", "gray", "-", timeout=60)
    except (ValueError, OSError, subprocess.SubprocessError):
        return None
    return np.frombuffer(raw, np.uint8).reshape(h, w).astype(np.float32) if len(raw) == w * h else None


def _focus(seen: np.ndarray) -> np.ndarray | None:
    """Where the eye probably is, as parts of the frame (x, y): the one place that stands out. None when nothing does."""
    def soft(x, r):
        k = np.ones(2 * r + 1, np.float32) / (2 * r + 1)
        line = lambda v: np.convolve(np.pad(v, r, mode="edge"), k, "valid")
        return np.apply_along_axis(line, 0, np.apply_along_axis(line, 1, x))
    h, w = seen.shape
    out = np.abs(soft(seen, 2) - soft(seen, w // 4))
    if out.max() < 12:
        return None
    top = np.where(out >= .6 * out.max(), out, 0)
    y, x = np.mgrid[0:h, 0:w]
    at = np.array([(x * top).sum(), (y * top).sum()]) / top.sum()
    if np.sqrt((((x - at[0]) ** 2 + (y - at[1]) ** 2) * top).sum() / top.sum()) > .16 * w:   # spread out: no single place
        return None
    return (at + .5) / (w, h)


def seams(film: dict) -> list[str]:
    """The last picture before each plain cut against the first one after it: jump cuts, and an eye sent across the frame."""
    scenes, fps = film["scenes"], film["fps"]

    def look(i):
        a, b = scenes[i - 1], scenes[i]
        end = a["in"] + a["frames"] / fps
        if b["join"] != "cut" or (a["src"] == b["src"] and abs(b["in"] - end) < 1.5 / fps):   # the same take, running on
            return None
        before, after = _glimpse(film, a["src"], end - 1 / fps), _glimpse(film, b["src"], b["in"])
        if before is None or after is None or min(before.std(), after.std()) < 4:
            return None
        if np.corrcoef(before.ravel(), after.ravel())[0, 1] > .93:
            return "jump", i, 0
        if max(a["frames"], b["frames"]) / fps > 2.5:   # a longer shot gives the eye time to travel
            return None
        x, y = _focus(before), _focus(after)
        far = 0 if x is None or y is None else float(np.hypot(*((y - x) * (film["width"], film["height"]))) / math.hypot(film["width"], film["height"]))
        return ("eye", i, far) if far > .4 else None

    with ThreadPoolExecutor(6) as pool:
        found = [f for f in pool.map(look, range(1, len(scenes))) if f]
    when = lambda i: f"cut into scene {i + 1} at {int(scenes[i]['at'] / fps // 60)}:{scenes[i]['at'] / fps % 60:04.1f}"
    out = [f"{when(i)}: almost the same picture on both sides, it will look like a jump. Change the size or angle, or join them as one shot" for what, i, _ in found if what == "jump"][:6]
    return out + [f"{when(i)}: what stands out moves {far:.0%} of the frame across a fast cut. Look at both frames: if that is the subject, bring it closer to where the eye was"
                  for what, i, far in found if what == "eye"][:6]


def objections(film: dict) -> list[str]:
    """Rhythm, and how the sound goes over the cuts."""
    scenes, fps = film["scenes"], film["fps"]
    out = rhythm([(s["frames"] - (s["over"] if s["join"] == "dissolve" else 0)) / fps for s in scenes], film["kind"], [s["size"] for s in scenes])
    for i, one in enumerate(scenes):
        if one["lead"] and one["in"] < one["lead"]:
            out.append(f"scene {i + 1}: its sound cannot start {one['lead']:g}s early, there is only {one['in']:.2f}s before its in point")
        room = one["long"] - one["in"] - one["frames"] / fps
        if one["tail"] > room + .02:
            out.append(f"scene {i + 1}: its sound cannot go on for {one['tail']:g}s, there is only {max(0, room):.2f}s left after its out point")
        if (one["lead"] or one["tail"]) and not one["sound"]:
            out.append(f"scene {i + 1}: lead or tail is set but the file has no sound")
    talk = [i for i in range(1, len(scenes)) if scenes[i]["say"] and scenes[i - 1]["say"]]
    if len(talk) >= 3 and not any(scenes[i]["lead"] or scenes[i - 1]["tail"] for i in talk):
        out.append("every line of speech starts exactly on its cut: let some voices begin 0.2 to 0.5s early (lead) or end late (tail)")
    soft = sum(s["join"] != "cut" for s in scenes)
    if len(scenes) > 6 and soft > len(scenes) / 3:
        out.append(f"{soft} of {len(scenes) - 1} joins are dissolves or dips: keep them for passing time and chapters, cut the rest")
    return out


# ---------- building ----------

def _encode(film: dict, inputs: list[str], chain: str, frames: int, out: Path) -> Path:
    if not out.is_file():
        part = out.with_suffix(".part.mp4")
        media_tools.run("ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", chain, "-map", "[v]", "-an", "-frames:v", str(frames), "-r", str(film["fps"]), "-c:v", "libx264",
                        "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p", "-video_track_timescale", str(film["fps"] * 1000), str(part), timeout=7200)
        part.replace(out)
    return out


def _pieces(film: dict, kept: Path) -> list[tuple[Path, int]]:
    """The picture as files that can be joined without encoding again: the middle of each scene, and each dissolve."""
    w, h, fps, scenes = film["width"], film["height"], film["fps"], film["scenes"]
    fit = f"fps={fps},scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p,tpad=stop_mode=clone:stop_duration=1,settb=1/{fps}"
    take = lambda s, first, many: ["-ss", f"{s['in'] + first / fps:.5f}", "-t", f"{many / fps + .5:.5f}", "-i", str(s["src"])]
    jobs = []
    for i, one in enumerate(scenes):
        after = scenes[i + 1] if i + 1 < len(scenes) else None
        head = one["over"] if one["join"] == "dissolve" else 0
        foot = after["over"] if after and after["join"] == "dissolve" else 0
        if head:
            before, chain = scenes[i - 1], f"[0:v]{fit},trim=end_frame={head}[a];[1:v]{fit},trim=end_frame={head}[b];[a][b]xfade=transition=fade:duration={head / fps:.5f}:offset=0[v]"
            jobs.append(([*take(before, before["frames"] - head, head), *take(one, 0, head)], chain, head, (before["src"], one["src"])))
        many, chain = one["frames"] - head - foot, f"[0:v]{fit}"
        if one["join"] == "dip":
            chain += f",fade=t=in:start_frame=0:nb_frames={min(one['over'], many)}"
        if after and after["join"] == "dip":
            chain += f",fade=t=out:start_frame={max(0, many - after['over'])}:nb_frames={min(after['over'], many)}"
        jobs.append((take(one, head, many), chain + "[v]", many, (one["src"],)))

    def make(job):
        inputs, chain, frames, files = job
        name = hashlib.sha1(json.dumps([inputs, chain, frames, [f.stat().st_mtime_ns for f in files]]).encode()).hexdigest()[:20]
        return _encode(film, inputs, chain, frames, kept / f"{name}.mp4"), frames

    with ThreadPoolExecutor(3) as pool:
        return list(pool.map(make, jobs))


def _heard(path: Path, start: float, seconds: float) -> np.ndarray:
    raw = media_tools.run("ffmpeg", "-v", "error", "-ss", f"{start:.5f}", "-t", f"{seconds:.5f}", "-i", str(path), "-vn", "-ac", "2", "-ar", str(RATE), "-f", "f32le", "-", timeout=3600)
    return np.frombuffer(raw, np.float32).reshape(-1, 2).copy()


def _sound(film: dict, out: Path, work: Path) -> Path:
    """Every scene's sound at its place, over the cuts where asked, music lower under speech."""
    fps, scenes = film["fps"], film["scenes"]
    total = round(film["frames"] / fps * RATE)
    mix = np.memmap(work / "mix.f32", np.float32, "w+", shape=(total, 2))
    span = lambda s: (s["at"] / fps, (s["at"] + s["frames"]) / fps, min(s["lead"], s["in"], s["at"] / fps))
    speech = [(a - s["lead"], b + s["tail"]) for s in scenes if s["say"] for a, b, _ in [span(s)]]

    def load(one):
        start, end, lead = span(one)
        return _heard(one["src"], one["in"] - lead, end - start + lead + one["tail"]) * one["volume"] if one["sound"] and one["volume"] else None

    def heard():   # a few at a time, so a long film does not fill the memory
        with ThreadPoolExecutor(4) as pool:
            for first in range(0, len(scenes), 8):
                yield from pool.map(load, scenes[first:first + 8])

    for (i, one), x in zip(enumerate(scenes), heard()):
        if x is None:
            continue
        start, _, lead = span(one)
        after = scenes[i + 1] if i + 1 < len(scenes) else None
        # a 10 ms edge hides the click of a cut; sound that crosses a cut, and dissolves, fade over their own length
        into = max(.01, min(lead, .25), one["over"] / fps)
        away = max(.01, min(one["tail"], .4), after["over"] / fps if after else 0)
        for side, long in ((1, into), (-1, away)):
            n = min(len(x), round(long * RATE))
            x[::side][:n] *= np.sin(np.linspace(0, math.pi / 2, n, dtype=np.float32))[:, None]
        at = round((start - lead) * RATE)
        x = x[:total - at]
        mix[at:at + len(x)] += x
    if film["music"]:
        have = _about(film["music"]["src"])[0]
        for turn in range(math.ceil(total / RATE / max(have, 1))):
            at = round(turn * have * RATE)
            x = _heard(film["music"]["src"], 0, min(have, (total - at) / RATE))[:total - at] * film["music"]["volume"]
            t = (at + np.arange(len(x))) / RATE
            low = np.ones(len(x), np.float32)
            for a, b in speech:   # a quarter as loud under speech, sliding there in 0.3s
                i, j = np.searchsorted(t, (a - .3, b + .3))
                if j > i:
                    low[i:j] = np.minimum(low[i:j], 1 - .72 * np.clip(np.minimum((t[i:j] - a + .3) / .3, (b + .3 - t[i:j]) / .3), 0, 1))
            mix[at:at + len(x)] += x * low[:, None]
        n = min(total, RATE * 2)
        mix[-n:] *= np.linspace(1, 0, n, dtype=np.float32)[:, None]
    mix.flush()
    del mix
    loud = KINDS[film["kind"]][2] if film["loudness"] is None else film["loudness"]
    media_tools.run("ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(RATE), "-ac", "2", "-i", str(work / "mix.f32"), "-af", f"loudnorm=I={loud}:TP=-1.5:LRA=11", "-ar", str(RATE),
                    "-c:a", "aac", "-b:a", "256k", str(out), timeout=7200)
    return out


def build(path: Path) -> dict:
    film = read(path)
    notes, kept, out = objections(film) + seams(film), path.parent / ".montage" / path.stem, path.with_suffix(".mp4")
    if any(s["src"] == out.resolve() for s in film["scenes"]):
        raise ValueError(f"{out.name} is also one of the scenes: give film.json another name")
    kept.mkdir(parents=True, exist_ok=True)
    before = {p.name for p in kept.glob("*.mp4")}
    made = _pieces(film, kept)   # each with its exact length, or hundreds of joins drift out of step with the sound
    pieces = [p for p, _ in made]
    with tempfile.TemporaryDirectory(dir=kept, ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        (work / "list.txt").write_text("".join(f"file '{p.resolve().as_posix()}'\nduration {n / film['fps']:.6f}\n" for p, n in made), encoding="utf-8")
        sound = _sound(film, work / "sound.m4a", work)
        done = out.with_suffix(".part.mp4")
        media_tools.run("ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(work / "list.txt"), "-i", str(sound), "-map", "0:v", "-map", "1:a", "-c", "copy",
                        "-movflags", "+faststart", str(done), timeout=7200)
        done.replace(out)
    for old in kept.glob("*.mp4"):   # only what this film no longer uses
        if old not in pieces:
            with contextlib.suppress(OSError):
                old.unlink()
    return {"film": str(out), "seconds": round(film["frames"] / film["fps"], 2), "scenes": len(film["scenes"]),
            "rendered_again": len({p.name for p in pieces} - before), "kept": len({p.name for p in pieces} & before), "objections": notes}


def check(path: Path, kind: str = "") -> dict:
    if path.suffix.lower() == ".json":
        film = read(path)
        return {"seconds": round(film["frames"] / film["fps"], 2), "objections": objections(film) + seams(film)}
    lengths, long = found_cuts(path)
    kind = kind if kind in KINDS else "reel" if long <= 60 else "film"
    return {"seconds": round(long, 2), "shots": len(lengths), "usual_shot": round(float(np.median(lengths)), 2), "judged_as": kind, "objections": rhythm(lengths, kind)}


def main(argv: list[str]) -> int:
    try:
        if len(argv) >= 3 and argv[0] == "plan":
            done = plan(argv[1], float(argv[2]))
        elif len(argv) >= 2 and argv[0] == "check":
            done = check(Path(argv[1]), argv[2] if len(argv) > 2 else "")
        elif len(argv) == 2 and argv[0] == "build":
            done = build(Path(argv[1]))
        else:
            print(__doc__)
            return 2
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(json.dumps({"error": str(exc)[:800]}, ensure_ascii=False))
        return 1
    print(json.dumps(done, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main(sys.argv[1:]))
