"""Omni Studio's sound designer: scores a composition from its own animation.

It reads what moves and when (cuts, titles, cards, cubes flying together, scans, parts locking, waves of light), puts a sound
on each, in the music's key, and mixes it the way measured launch films do: loudest point on the frame, low layers under the
big moments, music that dips for them and stops for a breath before the drop, -14 LUFS and -1 dBTP at the end.
Effects come from the user's own sound folders (.orion/studio/sound.json: {"folders": [...]}) and from the small synthesizer below.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

import media_tools
import omni

RATE = 48000
SETTINGS = omni.ROOT / ".orion" / "studio" / "sound.json"
INDEX = omni.ROOT / ".orion" / "studio" / "sound-index.json"
ENDINGS = {".wav", ".mp3", ".aiff", ".aif", ".flac", ".m4a", ".ogg"}
NOT_OURS = re.compile(r"youtube|ytdown|y2mate|videoplayback|epidemic|official|lyrics|remix", re.I)   # ripped or licensed per account: never in someone's ad
KINDS = ("whoosh", "air", "hit", "sub", "click", "pop", "chime", "riser", "grain", "lock", "scan", "wave", "shimmer")
_lock = threading.Lock()


# ---------- reading and measuring ----------
def read(path, seconds=None, start=0.0) -> np.ndarray:
    cut = ["-ss", str(start)] if start else []
    long = ["-t", str(seconds)] if seconds else []
    made = subprocess.run([media_tools.find("ffmpeg"), "-v", "error", *cut, *long, "-i", str(path), "-ac", "2", "-ar", str(RATE), "-f", "f32le", "-"],
                          capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=120)
    return np.frombuffer(made.stdout, np.float32).reshape(-1, 2).astype(np.float64)


def measured(path: Path) -> dict | None:
    """Length, where it is loudest, where it is over, how bright and how low it is."""
    try:
        x = read(path, 20)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if len(x) < RATE // 40:
        return None
    mono, step = x.mean(axis=1), RATE // 100
    level = np.sqrt(np.add.reduceat(mono ** 2, np.arange(0, len(mono), step)) / step) + 1e-9
    top = level.max()
    power, f = np.abs(np.fft.rfft(mono)) ** 2, np.fft.rfftfreq(len(mono), 1 / RATE)
    whole = power.sum() + 1e-12
    return {"src": str(path), "long": round(len(x) / RATE, 3), "peak": round(int(level.argmax()) / 100, 2),
            "end": round((len(level) - int(np.argmax(level[::-1] > top * .1))) / 100, 2), "from": round(int(np.argmax(level > top * .1)) / 100, 2),
            "bright": round(float((f * power).sum() / whole)), "low": round(float(power[f < 150].sum() / whole), 3)}


def folders() -> list[Path]:
    try:
        return [Path(p) for p in json.loads(SETTINGS.read_text(encoding="utf-8")).get("folders", []) if Path(p).is_dir()]
    except (OSError, ValueError, AttributeError):
        return []


def library() -> list[dict]:
    """Every effect in the user's folders, measured once."""
    with _lock:
        files = sorted({p for f in folders() for p in f.rglob("*") if p.suffix.lower() in ENDINGS and not NOT_OURS.search(p.name)})[:6000]
        try:
            known = {o["src"]: o for o in json.loads(INDEX.read_text(encoding="utf-8"))}
        except (OSError, ValueError):
            known = {}
        fresh = [p for p in files if str(p) not in known]
        if fresh:
            with ThreadPoolExecutor(8) as crew:
                for path, info in zip(fresh, crew.map(measured, fresh)):
                    known[str(path)] = info or {"src": str(path), "long": 0}
            INDEX.parent.mkdir(parents=True, exist_ok=True)
            INDEX.write_text(json.dumps(list(known.values())), encoding="utf-8")
        have = {str(p) for p in files}
        return [o for o in known.values() if o["src"] in have and o["long"]]


FITS = {"whoosh": lambda o, n: re.search(r"whoosh|swoosh|wipe|transition|pan|zoom", n) and .5 < o["long"] < 2.2 and o["peak"] > .15 and 120 < o["bright"] < 1300,
        "air": lambda o, n: re.search(r"whoosh|swoosh", n) and .3 < o["long"] < 1.4 and o["peak"] > .1 and 1400 < o["bright"] < 5200 and o["low"] < .3,
        "hit": lambda o, n: re.search(r"impact|hit|boom", n) and not re.search(r"alarm|drill|scissor|clock", n) and .8 < o["long"] < 5 and o["peak"] < .12 and o["low"] > .8,
        "click": lambda o, n: re.search(r"click|tap|ui-|select", n) and o["long"] < .45 and o["bright"] > 2200 and o["low"] < .1,
        "pop": lambda o, n: re.search(r"pop|bubble", n) and o["long"] < .5,
        "riser": lambda o, n: re.search(r"riser|suction|rise|reverse", n) and 1 < o["peak"] < 4 and o["peak"] > .7 * o["long"] and o["low"] < .5}


def choose(kind: str, stock: list[dict], turn: int) -> dict | None:
    fit = [o for o in stock if FITS[kind](o, Path(o["src"]).stem.lower())] if kind in FITS else []
    fit.sort(key=lambda o: hashlib.md5(Path(o["src"]).name.encode()).hexdigest())   # mixed, but the same every time
    return fit[turn % len(fit)] if fit else None


# ---------- the synthesizer ----------
def seconds(n):
    return np.arange(int(n * RATE)) / RATE


def tone(f, long, soft=.004, fall=6.0, parts=((1, 1.0), (2, .25), (3, .08))):
    t = seconds(long)
    x = sum(a * np.sin(2 * np.pi * f * k * t) * np.exp(-t * fall * (1 + .35 * (k - 1))) for k, a in parts)
    return x * np.minimum(1, t / soft) * np.minimum(1, (long - t) / .02).clip(0)


def band(x, low, high):
    """Keep low..high Hz, with soft sides."""
    f = np.fft.rfftfreq(len(x), 1 / RATE)
    keep = 1 / (1 + (low / np.maximum(f, 1)) ** 4) / (1 + (f / high) ** 4)
    return np.fft.irfft(np.fft.rfft(x, axis=0) * (keep[:, None] if x.ndim > 1 else keep), len(x), axis=0)


def wide(x, pan=0.0):
    a = (pan + 1) * math.pi / 4
    return np.stack([x * math.cos(a), x * math.sin(a)], 1) * 1.2


def room(x, long=1.6, amount=.25, seed=3, dark=5200):
    """A smooth hall: decaying noise, a little different on each side."""
    rng, t = np.random.default_rng(seed), seconds(long)
    hall = rng.standard_normal((len(t), 2)) * np.exp(-t * 6.2 / long)[:, None]
    hall[:int(.012 * RATE)] = 0
    hall = band(hall, 180, dark)
    hall /= np.sqrt((hall ** 2).sum(axis=0))
    n = len(x) + len(hall)
    wet = np.fft.irfft(np.fft.rfft(x, n, axis=0) * np.fft.rfft(hall, n, axis=0), n, axis=0)
    wet[:len(x)] += x / max(amount, 1e-6)
    return wet * amount


NAMES = {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5, "F#": 6, "G": 7, "G#": 8, "A": 9, "A#": 10, "B": 11}


def scale(key="Dm", low=72, count=15):
    """Pentatonic notes of the key, so no sound clashes with the music."""
    root = NAMES.get(key.rstrip("m"), 2)
    steps = (0, 3, 5, 7, 10) if key.endswith("m") else (0, 2, 4, 7, 9)
    notes = [n for n in range(low, 127) if (n - root) % 12 in steps][:count]
    return [440 * 2 ** ((n - 69) / 12) for n in notes]


def made(kind: str, key: str, long: float, seed: int) -> tuple[np.ndarray, float]:
    """(stereo sound, where its moment is)"""
    rng, notes = np.random.default_rng(seed), scale(key)
    long = min(6.0, max(.05, long))
    if kind == "sub":   # falls from 64 to 42 Hz, as measured in launch films
        t = seconds(1.1)
        f = 42 + 22 * np.exp(-t * 4)
        x = np.sin(2 * np.pi * np.cumsum(f) / RATE) * np.minimum(1, t / .008) * np.exp(-t * 3.2)
        return wide(np.tanh(x * 1.5)), .02
    if kind == "grain":   # hundreds of small glass ticks that thicken and climb until the object is whole
        out, count = np.zeros((int((long + .5) * RATE), 2)), int(long * 46)
        for i in range(count):
            share = (i + rng.random()) / count
            at = long * share ** .72
            note = notes[min(len(notes) - 1, int(share * 9 + rng.integers(0, 5)))] * rng.choice([1, 1, 2])
            tick = wide(tone(note, .09 + .05 * rng.random(), .001, 42, ((1, 1), (2.76, .5), (5.4, .2))) * rng.uniform(.25, 1) * (.35 + .65 * share), rng.uniform(-.8, .8))
            a = int(at * RATE)
            out[a:a + len(tick)] += tick[:len(out) - a]
        return room(out, 1.1, .3, seed), long
    if kind == "lock":   # a part seating: a dull thud, then a bright click 25 ms later
        x = np.zeros(int(.35 * RATE))
        thud, snap = tone(130, .12, .001, 38), band(rng.standard_normal(int(.03 * RATE)), 2600, 9000) * np.exp(-seconds(.03) * 160)
        x[:len(thud)] += thud
        x[int(.025 * RATE):int(.025 * RATE) + len(snap)] += snap * .6
        return room(wide(x, rng.uniform(-.35, .35)), .6, .3, seed), .004
    if kind == "scan":   # a beam passing: filtered air that rises, with a thin tone in key
        t = seconds(long)
        share, noise, x = t / long, rng.standard_normal(len(t)), np.zeros(len(t))
        for k in range(6):   # six bands that open one after another
            x += band(noise, 500 * 1.6 ** k, 900 * 1.6 ** k) * np.exp(-((share - (k + .5) / 6) / .16) ** 2)
        line = np.sin(2 * np.pi * np.cumsum(notes[2] * (1 + share)) / RATE) * .08
        x = (x * .5 + line) * np.sin(np.pi * share) ** .7
        side = share * 2 - 1
        return room(np.stack([x * np.sqrt((1 - side) / 2 + .15), x * np.sqrt((1 + side) / 2 + .15)], 1), 1.2, .35, seed), long * .55
    if kind == "wave":   # lights coming on one row after another
        out, rows = np.zeros((int((long + .9) * RATE), 2)), max(4, int(long * 10))
        for i in range(rows):
            x = wide(tone(notes[min(len(notes) - 1, i % 10)], .5, .003, 9) * .5, -.7 + 1.4 * i / rows)
            a = int(long * i / rows * RATE)
            out[a:a + len(x)] += x[:len(out) - a]
        return room(out, 1.6, .35, seed), 0.0
    if kind == "chime":   # two notes a fifth apart
        out = np.zeros((int(1.9 * RATE), 2))
        for i, (n, at) in enumerate(((notes[3], 0), (notes[3] * 1.5, .085))):
            x = wide(tone(n, 1.6, .002, 4.5, ((1, 1), (2, .3), (3.01, .15), (4.2, .06))), -.2 + .4 * i)
            out[int(at * RATE):int(at * RATE) + len(x)] += x
        return room(out, 2.0, .35, seed), .01
    if kind == "shimmer":
        out = np.zeros((int(2.6 * RATE), 2))
        for i in range(14):
            x = wide(tone(notes[4 + i % 9] * 2, .8, .002, 7) * rng.uniform(.2, .6), rng.uniform(-.9, .9))
            a = int(rng.random() ** 1.4 * 1.2 * RATE)
            out[a:a + len(x)] += x
        return room(out, 2.2, .4, seed), .02
    if kind == "riser":
        t = seconds(max(.6, long))
        share = t / t[-1]
        x = band(rng.standard_normal((len(t), 2)), 700, 9000) * (10 ** (-38 * (1 - share) ** 1.4 / 20))[:, None]
        return x, float(t[-1])
    if kind in ("whoosh", "air"):
        t = seconds(.9)
        shape = np.exp(-((t - .4) / .15) ** 2)
        return band(rng.standard_normal((len(t), 2)), *((90, 900) if kind == "whoosh" else (1200, 6000))) * shape[:, None], .4
    if kind == "hit":
        t = seconds(1.6)
        x = np.sin(2 * np.pi * np.cumsum(48 + 60 * np.exp(-t * 26)) / RATE) * np.exp(-t * 4.5)
        return room(wide(np.tanh(x * 1.8)), 1.8, .3, seed), .01
    x = tone(notes[6] if kind == "pop" else 3400, .06, .001, 70) + band(rng.standard_normal(int(.06 * RATE)), 2500, 9000) * np.exp(-seconds(.06) * 190) * .5
    return room(wide(x, rng.uniform(-.3, .3)), .4, .25, seed), .003


# ---------- what happens when ----------
def events(comp: dict, folder: Path, cuts: list[float] | None = None) -> list[dict]:
    """The sounds this composition asks for, from what its layers and Blender scenes do."""
    found = []
    put = lambda at, kind, gain=0.0, long=1.0, why="": found.append({"at": round(at, 3), "kind": kind, "gain": gain, "long": long, "why": why})
    layers = [la for la in comp["layers"] if la.get("visible", True) and la["type"] not in ("audio", "camera", "light", "null")]
    if cuts is None:
        try:
            shots = json.loads((folder / "video" / "storyboard.json").read_text(encoding="utf-8")).get("shots", [])
            cuts, t = [], 0.0
            for shot in shots:
                cuts.append(round(t, 3))
                t += float(shot.get("seconds") or 0)
        except (OSError, ValueError, TypeError):
            cuts = []
    for i, at in enumerate(cuts):
        if 0 < at < comp["seconds"]:
            put(at, "whoosh" if i % 2 else "air", -2, why="cut")
            put(at, "hit", -12, why="cut lands")
    for la in layers:
        name, start = la.get("name", la["id"]), la["start"]
        scene = folder / Path(str(la.get("src") or "")).parent / "scene.json" if la["type"] == "video" else None
        if scene and "omni/renders" in str(la.get("src")).replace("\\", "/") and scene.is_file():
            try:
                spec = json.loads(scene.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                spec = {}
            skip, speed = la.get("in") or 0, la.get("speed") or 1
            when = lambda t: start + (t - skip) / speed
            things = [o for o in spec.get("objects", []) if isinstance(o, dict)]
            for how in [spec.get("reveal"), *(o.get("reveal") for o in things)]:
                if isinstance(how, dict):
                    a, b = when(max(skip, float(how.get("from") or 0))), when(float(how.get("to") or 1.4))
                    if b > start:
                        kind = {"voxels": "grain", "blocks": "grain"}.get(how.get("type"), "scan")
                        put(a, kind, -11 if kind == "grain" else -8, max(.3, b - a - (.16 if kind == "grain" else 0)), f"{name}: {how.get('type')}")
                        if kind == "grain" and not how.get("out"):
                            put(b, "hit", -3, why=f"{name}: whole")
            for o in things:
                if isinstance(o.get("light_up"), dict):
                    a, b = when(float(o["light_up"].get("from") or 0)), when(float(o["light_up"].get("to") or 1.4))
                    put(a, "wave", -13, b - a, f"{name}: {o.get('id')} lights up")
            if isinstance(spec.get("explode"), dict):
                keys, loose = spec["explode"].get("keys") or [[0, 1], [1.2, 0]], [o for o in things if o.get("explode")]
                step = float(spec["explode"].get("stagger") or .05)
                home = next((k[0] for k in keys if not k[1]), keys[-1][0])
                for i in range(0, len(loose), max(1, len(loose) // 6)):
                    put(when(home - .3 + i * step), "lock", -6 + i * .25, why=f"{name}: part {i + 1}")
        elif la["type"] in ("shape", "image") and la.get("motion", "none") not in ("none", "fade"):
            put(start + .12, "click", -9, why=name)
        elif la["type"] == "text" and (la.get("size") or 0) >= 80 and la.get("anim", "none") != "none":
            put(start + .1, "air", -14, why=name)
    found.sort(key=lambda e: e["at"])
    kept = []
    for e in found:   # one sound per moment and kind, and never a machine gun
        if not any(k["kind"] == e["kind"] and abs(k["at"] - e["at"]) < (.09 if e["kind"] in ("lock", "click") else .3) for k in kept):
            kept.append(e)
    return kept


# ---------- music ----------
def pulse(x: np.ndarray, after: float = 0) -> tuple[float, float, float, str]:
    """(beats a minute, first beat, where the song lifts, key). With "after", the lift is looked for where at least so much of the song comes before it."""
    mono, hop, size = x.mean(axis=1)[::2], 512, 2048
    rate, n = RATE / 2, (len(mono) - size) // hop
    if n < 200:
        return 120.0, 0.0, 0.0, "Dm"
    window = np.hanning(size)
    spec = np.abs(np.stack([np.fft.rfft(mono[i * hop:i * hop + size] * window) for i in range(n)], 1))
    flux = np.maximum(0, np.diff(np.log1p(50 * spec / spec.max()), axis=1)).mean(0)
    flux = np.maximum(0, flux - np.convolve(flux, np.ones(43) / 43, "same"))
    frames = rate / hop
    match = np.fft.irfft(np.abs(np.fft.rfft(flux, 2 * len(flux))) ** 2)[:len(flux)]
    bpm = max(np.arange(70, 160, .05), key=lambda b: sum(np.interp(60 * frames / b * k, np.arange(len(match)), match) / k ** .5 for k in (1, 2, 4, 8, 16)) * math.exp(-.5 * (math.log2(b / 112) / .5) ** 2))
    gap = 60 * frames / bpm
    grid = lambda phase: np.interp(np.arange(phase, len(flux) - 1, gap), np.arange(len(flux)), flux).sum()
    first = max(np.arange(0, gap, .5), key=grid) / frames
    f = np.fft.rfftfreq(size, 1 / rate)
    level = 10 * np.log10((spec ** 2).sum(0) + 1e-9)
    beat = 60 / bpm
    lifts = []
    for bar in np.arange(first + 4 * beat, min(len(mono) / rate - 8 * beat, 70 + after), beat):
        i, w = int(bar * frames), int(4 * beat * frames)
        lifts.append((level[i:i + w].mean() - level[max(0, i - w):i].mean(), bar))
    lift = max([x for x in lifts if x[1] >= after] or lifts)[1] if lifts else 0.0
    tones, slow = np.zeros(12), np.convolve(mono, np.ones(3) / 3, "same")[::3]   # single notes only: long windows, and nothing but the peaks
    for i in range(0, min(len(slow), 90 * 8000) - 8192, 4096):
        s_ = np.abs(np.fft.rfft(slow[i:i + 8192] * np.hanning(8192)))
        top = np.where((s_[1:-1] > s_[:-2]) & (s_[1:-1] >= s_[2:]) & (s_[1:-1] > .08 * s_.max()))[0] + 1
        for j in top[(top > 56) & (top < 1536)]:   # 55 to 1500 Hz
            tones[int(round(12 * math.log2(j * 8000 / 8192 / 440))) % 12] += math.sqrt(s_[j])
    major, minor = (6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88), (6.33, 2.68, 3.52, 5.38, 2.6, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17)
    names = "A A# B C C# D D# E F F# G G#".split()
    key = max((np.corrcoef(np.roll(q, s), tones)[0, 1], names[s] + end) for q, end in ((major, ""), (minor, "m")) for s in range(12))[1]
    return float(bpm), float(first), float(lift), key


def bed(path: Path, long: float, drop: float, tempo: float | None) -> tuple[np.ndarray, dict]:
    """The part of the song whose lift lands on the film's big moment, on the beat."""
    x = read(path, 150)
    bpm, first, lift, key = pulse(x, drop * 1.06)   # a tempo change may shorten what comes before
    if tempo and .94 < tempo / bpm < 1.06:   # a small stretch puts the beats exactly on the cuts
        made_ = subprocess.run([media_tools.find("ffmpeg"), "-v", "error", "-f", "f32le", "-ar", str(RATE), "-ac", "2", "-i", "-", "-af", f"atempo={tempo / bpm:.6f}", "-f", "f32le", "-"],
                               input=x.astype(np.float32).tobytes(), capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=120)
        x, lift = np.frombuffer(made_.stdout, np.float32).reshape(-1, 2).astype(np.float64), lift * bpm / tempo
    start = lift - drop
    if start < 0:   # the song is too short before its lift: start it later on the same beat, never with silence
        beat = 60 / (tempo if tempo and .94 < tempo / bpm < 1.06 else bpm)
        start += math.ceil(-start / beat) * beat
    whole = np.zeros((int(long * RATE), 2))
    a, b = max(0, int(start * RATE)), max(0, int(-start * RATE))
    part = x[a:a + len(whole) - b]
    whole[b:b + len(part)] = part
    return whole, {"bpm": round(tempo or bpm, 1), "song_bpm": round(bpm, 2), "lift": round(lift, 2), "key": key}


def score(folder: Path, comp: dict, args: dict) -> dict:
    """Make the soundtrack. Returns {src, sounds, music, loudness}."""
    long = float(comp["seconds"])
    stock, wanted = library(), args.get("sounds")
    notes = [e for e in wanted if isinstance(e, dict) and e.get("kind") in KINDS] if isinstance(wanted, list) else events(comp, folder, args.get("cuts"))
    notes += [e for e in args.get("add") or [] if isinstance(e, dict) and e.get("kind") in KINDS]
    drop = omni.number(args.get("drop"), 0, 0, long)
    if not drop:
        big = [e["at"] for e in notes if e.get("why") == "cut" and .2 * long < e["at"] < .5 * long]
        drop = big[0] if big else long * .3
    if args.get("drop") is not False:
        notes += [{"at": drop, "kind": "sub", "gain": -4, "why": "drop"}, {"at": drop, "kind": "hit", "gain": -3, "why": "drop"},
                  {"at": drop, "kind": "riser", "gain": -15, "long": 1.6, "why": "drop"}]
    total = np.zeros((int((long + 4) * RATE), 2))
    music, about = np.zeros((int(long * RATE), 2)), {"key": str(args.get("key") or "Dm")}
    if args.get("music"):
        path = _music(folder, str(args["music"]))
        music, about = bed(path, long, drop, omni.number(args.get("bpm"), 0, 60, 200) if args.get("bpm") else None)
        music *= 10 ** (-20 / 20) / (np.sqrt((music[int(drop * RATE):] ** 2).mean()) + 1e-9)
        t = np.arange(len(music)) / RATE
        muffled, open_ = band(music, 20, 900), np.clip((t - max(0, drop - 4)) / 3.6, 0, 1) ** 2   # under a blanket until the drop
        music = np.where((t < drop)[:, None], muffled * (1 - open_)[:, None] + music * open_[:, None], music)
        music[t < drop] *= 10 ** (5.5 / 20)
        breath = np.clip(np.abs(t - (drop - .11)) / .11, 0, 1) ** .5   # the breath before the drop
        music *= np.where(np.abs(t - (drop - .11)) < .11, .05 + .95 * breath, 1)[:, None]
    dip, turns, used = np.zeros(len(total)), {}, []
    for i, e in enumerate(sorted(notes, key=lambda e: float(e.get("at") or 0))[:240]):
        at, kind = omni.number(e.get("at"), 0, 0, long), e["kind"]
        turns[kind] = turns.get(kind, -1) + 1
        pick = next((o for o in stock if Path(o["src"]).stem.lower() == str(e.get("src", "")).lower()), None) if e.get("src") else choose(kind, stock, turns[kind])
        if pick:
            x, moment = read(pick["src"], min(pick["long"], 6)), pick["peak"]
        else:
            x, moment = made(kind, about["key"], omni.number(e.get("long"), 1, .05, 6), i + 11)
        if not len(x):
            continue
        x = x / (np.abs(x).max() + 1e-9) * 10 ** ((omni.number(e.get("gain"), -10, -60, 6) - 4) / 20)
        if kind == "hit":   # leave the very bottom to the sub, and keep the tail short
            x = band(x, 45, 7000) * np.exp(-np.maximum(0, np.arange(len(x)) / RATE - moment - .5) * 3)[:, None]
        a = int((at + .01 - moment) * RATE)
        if a < 0:
            x, a = x[-a:], 0
        x = x[:len(total) - a]
        fade = min(len(x), int(.03 * RATE))
        if len(x):
            x[-fade:] *= np.linspace(1, 0, fade)[:, None]
            total[a:a + len(x)] += x
        depth = {"hit": 5.5, "sub": 3.5, "whoosh": 2.5, "riser": 0, "grain": 1.5}.get(kind, 1.0)
        n = np.arange(len(dip)) / RATE - at
        dip = np.maximum(dip, depth * np.exp(np.where(n < 0, n / .03, -n / .28)))
        used.append({"at": round(at, 2), "kind": kind, "from": Path(pick["src"]).name if pick else "made here", "why": e.get("why", "")})
    mix = total[:len(music)] + music * (10 ** (-dip[:len(music)] / 20))[:, None]
    tail = int(min(1.4, long / 5) * RATE)
    mix[-tail:] *= (np.cos(np.linspace(0, np.pi / 2, tail)) ** 1.2)[:, None]
    mix[:480] *= np.linspace(0, 1, 480)[:, None]
    out = folder / "omni" / "sound"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"score-{hashlib.md5(mix.tobytes()).hexdigest()[:6]}.wav"
    said = _master(mix, path)
    gaps = holes(path, long)
    return {**({"warning": "No sound at all at " + ", ".join(f"{a:g}-{b:g} s" for a, b in gaps) + ". Fill it with music or a quiet sound, unless the silence is meant."} if gaps else {}),
            "src": path.relative_to(folder).as_posix(), "sounds": used, "music": about, "drop": round(drop, 2), "loudness": said}


def _music(folder: Path, name: str) -> Path:
    """A file in the project, or a song of that name in the user's sound folders."""
    here = (folder / name).resolve()
    if here.is_relative_to(folder.resolve()) and here.is_file():
        return here
    for f in folders():
        for p in f.rglob("*"):
            if p.suffix.lower() in ENDINGS and name.lower() in p.name.lower() and not NOT_OURS.search(p.name):
                return p
    raise ValueError(f"no song called '{name}' in the project or the sound folders")


def holes(path: Path, long: float) -> list[list[float]]:
    """Where a soundtrack falls silent for more than .4 s before its last second: [[from, to]]."""
    x, step = read(path), RATE // 10
    level = np.sqrt((x[:len(x) // step * step].reshape(-1, step * 2) ** 2).mean(1))
    still, out, began = level < 10 ** (-45 / 20), [], None
    for i, quiet in enumerate([*still, False]):
        if quiet and began is None:
            began = i
        elif not quiet and began is not None:
            if i - began > 4 and began / 10 < long - 1:
                out.append([round(began / 10, 1), round(i / 10, 1)])
            began = None
    return out


def loud(path: Path) -> dict:
    said = subprocess.run([media_tools.find("ffmpeg"), "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128=peak=true", "-f", "null", "-"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=120).stderr
    end = said[said.rfind("Summary:"):]
    pick = lambda what: float(m[1]) if (m := re.search(what + r":\s+(-?[\d.]+)", end)) else 0.0
    return {"lufs": pick("I"), "range": pick("LRA"), "peak": pick("Peak")}


def _master(mix: np.ndarray, path: Path) -> dict:
    gain = 0.0
    for _ in range(3):   # raise it to -14 LUFS with a gentle limiter, not by crushing it
        subprocess.run([media_tools.find("ffmpeg"), "-v", "error", "-y", "-f", "f32le", "-ar", str(RATE), "-ac", "2", "-i", "-", "-af",
                        f"highpass=f=28,volume={gain:.2f}dB,aresample=192000,alimiter=limit=0.76:attack=4:release=90:level=disabled,aresample={RATE}", "-c:a", "pcm_s24le", str(path)],
                       input=mix.astype(np.float32).tobytes(), check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=180)
        said = loud(path)
        if abs(said["lufs"] + 14) < .3:
            break
        gain += -14 - said["lufs"]
    return said


def place(folder: Path, args: dict, agent: str = "Orion") -> dict:
    """The studio_sound tool: list what there is, or score the film and put the track in it."""
    wanted = str(args.get("list") or "")
    if wanted == "music":
        songs = sorted({p.stem for f in folders() for d in f.rglob("*") if d.is_dir() and "music" in d.name.lower() for p in d.glob("*") if p.suffix.lower() in ENDINGS and p.stat().st_size > 900_000 and not NOT_OURS.search(p.name)})   # songs, not short sounds
        return {"music": songs[:300], "note": "Check that the user may publish with a song before you use it."}
    if wanted:
        return {wanted: [Path(o["src"]).stem for o in library() if wanted not in FITS or FITS[wanted](o, Path(o["src"]).stem.lower())][:120]}
    comp = omni.load(folder)
    made = score(folder, comp, args)
    old = [x for x in comp["layers"] if x["type"] == "audio" and x["visible"] and (x["id"] == "score" or x["end"] - x["start"] > .8 * comp["seconds"])]
    steps = [{"op": "remove", "id": "score"} if x["id"] == "score" else {"op": "set", "id": x["id"], "set": {"visible": False}} for x in old]   # an earlier soundtrack is only switched off
    done = omni.act(folder, [*steps, {"op": "add", "index": len(comp["layers"]), "layer": {"id": "score", "type": "audio", "name": "Soundtrack", "src": made["src"], "start": 0, "end": comp["seconds"], "volume": 100}}], agent)
    return {**made, "problems": done["problems"], "replaced": [x["name"] for x in old]}


GUIDE = """studio_sound: scores the whole video from its own animation: a sound on every cut, title, card, cube assembly, scan, part that locks and wave of light, in the key of the music, mixed to -14 LUFS. Call it after the timing is final, and again after changes.
 {"music": a song's file name in the user's sound folders or a project file, "drop": the second of the big reveal (the song's lift lands there), "bpm": to put beats on the cuts (120 suits cuts on half seconds),
  "sounds": [{"at","kind","gain" dB,"long","src"}] to replace the automatic ones, "add": [...] to add to them}
 kinds: whoosh air hit sub click pop chime riser grain(cubes building) lock(a part seats) scan wave(lights in a row) shimmer. "list": "music" or a kind lists what the user owns.
 Taste: one big hit per film section, not on every cut; clicks 10 dB under the music's accents; about 1.5 sounds a second; quiet hook, lift at the first product shot, resolve on the logo."""
