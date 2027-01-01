"""Pure-stdlib 2D motion-graphics renderer: JSON scene -> frames -> mp4 (ffmpeg) / PNG.

Scene: {"width","height","fps","duration","background":"#rrggbb","layers":[layer,...]}
Layer: {"id","type":"rect|circle|text","x","y","w","h","r","text","size","color","opacity","anim":{prop:[[t,value,easing?],...]}}
Animatable props: x y w h r opacity scale.  Easings: linear easeIn easeOut easeInOut easeOutBack easeOutBounce easeOutElastic step.
Opacity blends against what is already drawn using C-speed byte translation (no per-pixel Python loops).
Text uses a built-in 5x7 bitmap font (A-Z 0-9 . ! ? - : space).  Coordinates refer to the scene size; the renderer scales output if asked.
"""
from __future__ import annotations
import math, shutil, struct, subprocess, zlib

MAX_W, MAX_H, MAX_SECONDS, MAX_LAYERS, MAX_FRAMES = 1080, 1920, 30, 60, 900

_G = {"A": "0E 11 11 1F 11 11 11", "B": "1E 11 11 1E 11 11 1E", "C": "0E 11 10 10 10 11 0E", "D": "1E 11 11 11 11 11 1E", "E": "1F 10 10 1E 10 10 1F",
      "F": "1F 10 10 1E 10 10 10", "G": "0E 11 10 17 11 11 0F", "H": "11 11 11 1F 11 11 11", "I": "0E 04 04 04 04 04 0E", "J": "07 02 02 02 02 12 0C",
      "K": "11 12 14 18 14 12 11", "L": "10 10 10 10 10 10 1F", "M": "11 1B 15 15 11 11 11", "N": "11 11 19 15 13 11 11", "O": "0E 11 11 11 11 11 0E",
      "P": "1E 11 11 1E 10 10 10", "Q": "0E 11 11 11 15 12 0D", "R": "1E 11 11 1E 14 12 11", "S": "0F 10 10 0E 01 01 1E", "T": "1F 04 04 04 04 04 04",
      "U": "11 11 11 11 11 11 0E", "V": "11 11 11 11 11 0A 04", "W": "11 11 11 15 15 15 0A", "X": "11 11 0A 04 0A 11 11", "Y": "11 11 0A 04 04 04 04",
      "Z": "1F 01 02 04 08 10 1F", "0": "0E 11 13 15 19 11 0E", "1": "04 0C 04 04 04 04 0E", "2": "0E 11 01 02 04 08 1F", "3": "1F 02 04 02 01 11 0E",
      "4": "02 06 0A 12 1F 02 02", "5": "1F 10 1E 01 01 11 0E", "6": "06 08 10 1E 11 11 0E", "7": "1F 01 02 04 08 08 08", "8": "0E 11 11 0E 11 11 0E",
      "9": "0E 11 11 0F 01 02 0C", ".": "00 00 00 00 00 0C 0C", "!": "04 04 04 04 04 00 04", "?": "0E 11 01 02 04 00 04", "-": "00 00 00 1F 00 00 00",
      ":": "00 0C 0C 00 0C 0C 00", " ": "00 00 00 00 00 00 00"}
FONT = {k: [int(x, 16) for x in v.split()] for k, v in _G.items()}


def _bounce(t):
    if t < 1 / 2.75: return 7.5625 * t * t
    if t < 2 / 2.75: t -= 1.5 / 2.75; return 7.5625 * t * t + .75
    if t < 2.5 / 2.75: t -= 2.25 / 2.75; return 7.5625 * t * t + .9375
    t -= 2.625 / 2.75; return 7.5625 * t * t + .984375


EASE = {"linear": lambda t: t, "easeIn": lambda t: t * t * t, "easeOut": lambda t: 1 - (1 - t) ** 3,
        "easeInOut": lambda t: 4 * t ** 3 if t < .5 else 1 - (-2 * t + 2) ** 3 / 2,
        "easeOutBack": lambda t: 1 + 2.70158 * (t - 1) ** 3 + 1.70158 * (t - 1) ** 2, "easeOutBounce": _bounce,
        "easeOutElastic": lambda t: 0 if t == 0 else 1 if t == 1 else 2 ** (-10 * t) * math.sin((t * 10 - .75) * (2 * math.pi) / 3) + 1,
        "step": lambda t: 1.0 if t >= 1 else 0.0}


def hex_rgb(c: str):
    c = c.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) != 6:
        raise ValueError(f"bad colour {c!r}")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def validate(scene: dict) -> dict:
    s = dict(scene)
    s["width"], s["height"] = int(s.get("width", 360)), int(s.get("height", 640))
    s["fps"], s["duration"] = int(s.get("fps", 24)), float(s.get("duration", 3))
    if not (16 <= s["width"] <= MAX_W and 16 <= s["height"] <= MAX_H):
        raise ValueError(f"size must be within 16..{MAX_W}x16..{MAX_H}")
    if not (1 <= s["fps"] <= 60) or not (0 < s["duration"] <= MAX_SECONDS):
        raise ValueError(f"fps 1..60 and duration 0..{MAX_SECONDS}s required")
    if s["fps"] * s["duration"] > MAX_FRAMES:
        raise ValueError(f"too many frames (max {MAX_FRAMES}); lower fps/duration")
    hex_rgb(s.get("background", "#000000"))
    layers = s.get("layers", [])
    if not isinstance(layers, list) or len(layers) > MAX_LAYERS:
        raise ValueError(f"layers must be a list of at most {MAX_LAYERS}")
    for i, l in enumerate(layers):
        if l.get("type") not in ("rect", "circle", "text"):
            raise ValueError(f"layer {i}: type must be rect|circle|text")
        hex_rgb(l.get("color", "#ffffff"))
        for prop, keys in (l.get("anim") or {}).items():
            if prop not in ("x", "y", "w", "h", "r", "opacity", "scale") or not keys:
                raise ValueError(f"layer {i}: bad anim property {prop}")
            for k in keys:
                if len(k) < 2 or (len(k) > 2 and k[2] not in EASE):
                    raise ValueError(f"layer {i}.{prop}: keyframe must be [t, value, easing?] with a known easing")
    return s


def sample(layer: dict, prop: str, t: float, default: float) -> float:
    keys = sorted((layer.get("anim") or {}).get(prop) or [], key=lambda k: k[0])
    if not keys:
        return float(layer.get(prop, default))
    if t <= keys[0][0]:
        return float(keys[0][1])
    for a, b in zip(keys, keys[1:]):
        if t <= b[0]:
            u = (t - a[0]) / max(b[0] - a[0], 1e-9)
            e = EASE[b[2] if len(b) > 2 else "linear"](u)
            return a[1] + (b[1] - a[1]) * e
    return float(keys[-1][1])


class Canvas:
    def __init__(self, w, h, bg):
        self.w, self.h = w, h
        self.rows = [bytearray(bytes(bg) * w) for _ in range(h)]

    def span(self, y, x0, x1, rgb, a):
        if y < 0 or y >= self.h:
            return
        x0, x1 = max(0, int(x0)), min(self.w, int(x1))
        if x1 <= x0 or a <= 0:
            return
        row = self.rows[y]
        if a >= 1:
            row[x0 * 3:x1 * 3] = bytes(rgb) * (x1 - x0)
            return
        for ch in range(3):
            tbl = bytes(int(rgb[ch] * a + v * (1 - a) + .5) for v in range(256))
            row[x0 * 3 + ch:x1 * 3:3] = row[x0 * 3 + ch:x1 * 3:3].translate(tbl)

    def rect(self, x, y, w, h, rgb, a):
        for yy in range(int(round(y)), int(round(y + h))):
            self.span(yy, round(x), round(x + w), rgb, a)

    def circle(self, cx, cy, r, rgb, a):
        for yy in range(int(cy - r), int(cy + r) + 1):
            d = r * r - (yy + .5 - cy) ** 2
            if d > 0:
                dx = math.sqrt(d); self.span(yy, round(cx - dx), round(cx + dx), rgb, a)

    def text(self, x, y, s, size, rgb, a):
        cx = x
        for ch in s.upper():
            g = FONT.get(ch, FONT["?"])
            for ry, bits in enumerate(g):
                for cxb in range(5):
                    if bits & (1 << (4 - cxb)):
                        self.rect(cx + cxb * size, y + ry * size, size, size, rgb, a)
            cx += 6 * size

    def bytes(self):
        return b"".join(self.rows)


def render_frame(scene: dict, t: float) -> Canvas:
    c = Canvas(scene["width"], scene["height"], hex_rgb(scene.get("background", "#000000")))
    for l in scene["layers"]:
        a = max(0.0, min(1.0, sample(l, "opacity", t, 1)))
        sc = sample(l, "scale", t, 1)
        rgb = hex_rgb(l.get("color", "#ffffff")); typ = l["type"]
        x, y = sample(l, "x", t, 0), sample(l, "y", t, 0)
        if typ == "circle":
            r = sample(l, "r", t, 20) * sc; c.circle(x, y, r, rgb, a)
        elif typ == "rect":
            w, h = sample(l, "w", t, 50) * sc, sample(l, "h", t, 50) * sc
            c.rect(x - (w - sample(l, "w", t, 50)) / 2, y - (h - sample(l, "h", t, 50)) / 2, w, h, rgb, a)
        else:
            size = max(1, int(round(float(l.get("size", 4)) * sc))); s = str(l.get("text", ""))
            c.text(x - (len(s) * 6 * size) / 2 if l.get("align") == "center" else x, y, s, size, rgb, a)
    return c


def write_png(path: str, canvas: Canvas):
    raw = b"".join(b"\x00" + bytes(r) for r in canvas.rows)
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", canvas.w, canvas.h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def render_mp4(scene: dict, out: str, scale_to: tuple[int, int] | None = None) -> dict:
    s = validate(scene)
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg is not installed")
    n = int(round(s["fps"] * s["duration"]))
    vf = ["format=yuv420p"] if not scale_to else [f"scale={scale_to[0]}:{scale_to[1]}:flags=lanczos", "format=yuv420p"]
    p = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{s['width']}x{s['height']}", "-r", str(s["fps"]), "-i", "-",
                          "-vf", ",".join(vf), "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-movflags", "+faststart", out], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for i in range(n):
            p.stdin.write(render_frame(s, i / s["fps"]).bytes())
        p.stdin.close()
    except BrokenPipeError:
        pass
    err = p.stderr.read().decode(errors="replace"); p.stderr.close(); p.wait()
    if p.returncode:
        raise RuntimeError("ffmpeg failed: " + err[-500:])
    return {"frames": n, "fps": s["fps"], "seconds": s["duration"], "size": scale_to or (s["width"], s["height"]), "path": out}
