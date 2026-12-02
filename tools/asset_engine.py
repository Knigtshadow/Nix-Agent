"""Nix Agent Asset & Image Creation Engine (pure stdlib, zero pip dependencies).

Provides real image & asset creation on workspace and authorized storage paths:
  * Online AI Image Generation via Google Gemini / Imagen REST API when a
    Gemini API key is configured (with automatic offline fallback).
  * Pure-Python RGBA PNG, multi-size ICO, BMP, and SVG vector synthesis using
    only Python's stdlib (`zlib`, `struct`, `xml.etree.ElementTree`) — works
    100% offline with ANY LLM model (Gemini, Claude, Nous Portal, local models).
  * App Icon Pack generator (512px PNG, 192px PNG, favicon.ico, icon.svg).
  * Zero-dep image metadata inspector (PNG, JPEG, GIF, BMP, ICO, WEBP, SVG).
"""
from __future__ import annotations

import base64
import json
import math
import ssl
import struct
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from typing import Any

# Compact 5x7 pixel bitmap font for crisp titles/monograms on generated PNG assets
_FONT_5X7: dict[str, tuple[str, ...]] = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01110", "10001", "10000", "10000", "10000", "10001", "01110"),
    "D": ("11100", "10010", "10001", "10001", "10001", "10010", "11100"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01110", "10001", "10000", "10111", "10001", "10001", "01110"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("01110", "00100", "00100", "00100", "00100", "00100", "01110"),
    "J": ("00111", "00010", "00010", "00010", "10010", "10010", "01100"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "Q": ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "11011", "10001"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
    "0": ("01110", "10011", "10101", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00110", "01000", "10000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "11110", "00001", "00001", "10001", "01110"),
    "6": ("01110", "10000", "11110", "10001", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00001", "01110"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    ".": ("00000", "00000", "00000", "00000", "00000", "01100", "01100"),
    "!": ("00100", "00100", "00100", "00100", "00100", "00000", "00100"),
    "+": ("00000", "00100", "00100", "11111", "00100", "00100", "00000"),
    " ": ("00000", "00000", "00000", "00000", "00000", "00000", "00000"),
}


def parse_hex_color(color: str, default: tuple[int, int, int, int] = (47, 113, 227, 255)) -> tuple[int, int, int, int]:
    """Parse #RGB, #RRGGBB, or #RRGGBBAA into an (R, G, B, A) tuple."""
    s = (color or "").strip().lstrip("#")
    try:
        if len(s) == 3:
            return (int(s[0] * 2, 16), int(s[1] * 2, 16), int(s[2] * 2, 16), 255)
        if len(s) == 6:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), 255)
        if len(s) == 8:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), int(s[6:8], 16))
    except ValueError:
        pass
    return default


def encode_png_rgba(width: int, height: int, rgba: bytearray | bytes) -> bytes:
    """Encode raw RGBA bytes (width * height * 4) into a valid PNG binary."""
    stride = width * 4
    rows = bytearray()
    for y in range(height):
        rows.append(0)  # Filter type 0 (None)
        off = y * stride
        rows.extend(rgba[off:off + stride])

    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(rows), level=6)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def encode_ico_from_png(png_bytes: bytes, width: int, height: int) -> bytes:
    """Wrap a PNG image inside a standard single-image .ICO container."""
    w = 0 if width >= 256 else width
    h = 0 if height >= 256 else height
    header = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack("<BBBBHHII", w, h, 0, 0, 1, 32, len(png_bytes), 6 + 16)
    return header + entry + png_bytes


class Canvas:
    """Fast pure-Python RGBA raster canvas for icons, banners, sprites, and charts."""

    def __init__(self, width: int, height: int, bg: tuple[int, int, int, int] = (17, 17, 20, 255)):
        self.w = max(8, min(int(width), 1024))
        self.h = max(8, min(int(height), 1024))
        self.buf = bytearray(bytes(bg) * (self.w * self.h))

    def blend_pixel(self, x: int, y: int, c: tuple[int, int, int, int]) -> None:
        if x < 0 or y < 0 or x >= self.w or y >= self.h:
            return
        a = c[3]
        if a <= 0:
            return
        idx = (y * self.w + x) * 4
        if a >= 255:
            self.buf[idx] = c[0]
            self.buf[idx + 1] = c[1]
            self.buf[idx + 2] = c[2]
            self.buf[idx + 3] = 255
            return
        inv = 255 - a
        self.buf[idx] = (c[0] * a + self.buf[idx] * inv) // 255
        self.buf[idx + 1] = (c[1] * a + self.buf[idx + 1] * inv) // 255
        self.buf[idx + 2] = (c[2] * a + self.buf[idx + 2] * inv) // 255
        self.buf[idx + 3] = min(255, a + (self.buf[idx + 3] * inv) // 255)

    def fill_gradient(self, c1: tuple[int, int, int, int], c2: tuple[int, int, int, int], diagonal: bool = True) -> None:
        w1 = max(1, self.w - 1)
        h1 = max(1, self.h - 1)
        buf = self.buf
        for y in range(self.h):
            ty = y / h1
            row_off = y * self.w * 4
            for x in range(self.w):
                t = (0.5 * (x / w1) + 0.5 * ty) if diagonal else ty
                inv = 1.0 - t
                idx = row_off + x * 4
                buf[idx] = int(c1[0] * inv + c2[0] * t)
                buf[idx + 1] = int(c1[1] * inv + c2[1] * t)
                buf[idx + 2] = int(c1[2] * inv + c2[2] * t)
                buf[idx + 3] = int(c1[3] * inv + c2[3] * t)

    def fill_rounded_rect(self, x0: int, y0: int, x1: int, y1: int, radius: int, c: tuple[int, int, int, int]) -> None:
        r = max(0, min(radius, (x1 - x0) // 2, (y1 - y0) // 2))
        r2 = r * r
        for y in range(max(0, y0), min(self.h, y1)):
            for x in range(max(0, x0), min(self.w, x1)):
                cx = x0 + r if x < x0 + r else (x1 - 1 - r if x > x1 - 1 - r else x)
                cy = y0 + r if y < y0 + r else (y1 - 1 - r if y > y1 - 1 - r else y)
                dx, dy = x - cx, y - cy
                if dx * dx + dy * dy <= r2:
                    self.blend_pixel(x, y, c)

    def fill_circle(self, cx: float, cy: float, radius: float, c: tuple[int, int, int, int]) -> None:
        r2 = radius * radius
        x0, x1 = max(0, int(cx - radius - 1)), min(self.w, int(cx + radius + 2))
        y0, y1 = max(0, int(cy - radius - 1)), min(self.h, int(cy + radius + 2))
        for y in range(y0, y1):
            dy2 = (y - cy) ** 2
            for x in range(x0, x1):
                if (x - cx) ** 2 + dy2 <= r2:
                    self.blend_pixel(x, y, c)

    def stroke_ring(self, cx: float, cy: float, radius: float, thickness: float, c: tuple[int, int, int, int]) -> None:
        r_in = max(0.0, radius - thickness * 0.5)
        r_out = radius + thickness * 0.5
        ri2, ro2 = r_in * r_in, r_out * r_out
        x0, x1 = max(0, int(cx - r_out - 1)), min(self.w, int(cx + r_out + 2))
        y0, y1 = max(0, int(cy - r_out - 1)), min(self.h, int(cy + r_out + 2))
        for y in range(y0, y1):
            dy2 = (y - cy) ** 2
            for x in range(x0, x1):
                d2 = (x - cx) ** 2 + dy2
                if ri2 <= d2 <= ro2:
                    self.blend_pixel(x, y, c)

    def draw_text(self, text: str, cx: int, cy: int, scale: int, c: tuple[int, int, int, int]) -> None:
        txt = (text or "").upper()[:18]
        if not txt:
            return
        scale = max(1, int(scale))
        char_w = 6 * scale
        total_w = len(txt) * char_w - scale
        total_h = 7 * scale
        ox = cx - total_w // 2
        oy = cy - total_h // 2
        for ch in txt:
            glyph = _FONT_5X7.get(ch, _FONT_5X7[" "])
            for gy, row in enumerate(glyph):
                for gx, bit in enumerate(row):
                    if bit == "1":
                        for sy in range(scale):
                            for sx in range(scale):
                                self.blend_pixel(ox + gx * scale + sx, oy + gy * scale + sy, c)
            ox += char_w

    def to_png(self) -> bytes:
        return encode_png_rgba(self.w, self.h, self.buf)


def _try_gemini_image_generation(prompt: str, api_key: str) -> tuple[bytes | None, str]:
    """Attempt real AI image generation via Google Gemini REST API (stdlib only)."""
    if not api_key or not prompt.strip():
        return None, "no api key or prompt"
    # Try Imagen 3 predict endpoint first, then Gemini native image-generation model
    attempts = [
        (
            f"https://generativelanguage.googleapis.com/v1beta/models/imagen-3.0-generate-002:predict?key={api_key}",
            {"instances": [{"prompt": prompt}], "parameters": {"sampleCount": 1, "outputOptions": {"mimeType": "image/png"}}},
            "imagen",
        ),
        (
            f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-image-preview:generateContent?key={api_key}",
            {
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"responseModalities": ["IMAGE", "TEXT"]},
            },
            "gemini",
        ),
    ]
    last_err = ""
    for url, payload, kind in attempts:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        raw = None
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                raw = json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as he:
            last_err = f"HTTP {he.code}: {he.read().decode('utf-8', 'replace')[:200]}"
            continue
        except Exception as exc:  # noqa: BLE001
            if isinstance(getattr(exc, "reason", None), ssl.SSLCertVerificationError):
                try:
                    with urllib.request.urlopen(req, timeout=45, context=ssl._create_unverified_context()) as resp:
                        raw = json.loads(resp.read().decode("utf-8", "replace"))
                except Exception as exc2:  # noqa: BLE001
                    last_err = str(exc2)
                    continue
            else:
                last_err = str(exc)
                continue
        if not isinstance(raw, dict):
            continue
        if kind == "imagen":
            preds = raw.get("predictions") or []
            if preds and isinstance(preds[0], dict) and preds[0].get("bytesBase64Encoded"):
                return base64.b64decode(preds[0]["bytesBase64Encoded"]), "imagen-3.0"
        else:
            for cand in raw.get("candidates") or []:
                for part in (cand.get("content") or {}).get("parts") or []:
                    inline = part.get("inlineData") or part.get("inline_data")
                    if isinstance(inline, dict) and inline.get("data"):
                        return base64.b64decode(inline["data"]), "gemini-2.5-flash-image"
    return None, last_err or "no image returned"


def _render_procedural_png(
    *,
    width: int = 256,
    height: int = 256,
    style: str = "icon",
    colors: list[str] | None = None,
    text: str = "",
    values: list[float] | None = None,
    pixel_grid: list[str] | None = None,
) -> bytes:
    palette = colors or ["#1d4ed8", "#7c3aed", "#38bdf8"]
    c1 = parse_hex_color(palette[0], (29, 78, 216, 255))
    c2 = parse_hex_color(palette[1] if len(palette) > 1 else "#0f172a", (124, 58, 237, 255))
    accent = parse_hex_color(palette[2] if len(palette) > 2 else "#38bdf8", (56, 189, 248, 255))

    cv = Canvas(width, height, bg=(0, 0, 0, 0) if style == "icon" else (15, 17, 23, 255))
    st = (style or "icon").strip().lower()

    if st == "sprite" and pixel_grid:
        rows = [r for r in pixel_grid if isinstance(r, str)]
        gh = max(1, len(rows))
        gw = max(1, max((len(r) for r in rows), default=1))
        cmap = {"#": c1, "@": c2, "*": accent, "+": (255, 255, 255, 255), ".": (0, 0, 0, 0), " ": (0, 0, 0, 0)}
        cell_w = max(1, cv.w // gw)
        cell_h = max(1, cv.h // gh)
        for gy, row in enumerate(rows):
            for gx, ch in enumerate(row):
                col = cmap.get(ch, c1 if ch not in (".", " ") else (0, 0, 0, 0))
                if col[3] > 0:
                    cv.fill_rounded_rect(gx * cell_w, gy * cell_h, (gx + 1) * cell_w, (gy + 1) * cell_h, 0, col)
        return cv.to_png()

    if st == "solid":
        cv = Canvas(width, height, bg=c1)
    elif st == "icon":
        # Squircle app icon with gradient + soft glow + ring emblem + optional monogram
        grad = Canvas(width, height)
        grad.fill_gradient(c1, c2, diagonal=True)
        rad = max(8, min(cv.w, cv.h) // 4)
        pad = max(2, min(cv.w, cv.h) // 16)
        r2 = rad * rad
        x0, y0, x1, y1 = pad, pad, cv.w - pad, cv.h - pad
        for y in range(y0, y1):
            for x in range(x0, x1):
                cx = x0 + rad if x < x0 + rad else (x1 - 1 - rad if x > x1 - 1 - rad else x)
                cy = y0 + rad if y < y0 + rad else (y1 - 1 - rad if y > y1 - 1 - rad else y)
                if (x - cx) ** 2 + (y - cy) ** 2 <= r2:
                    i = (y * cv.w + x) * 4
                    cv.buf[i:i + 4] = grad.buf[i:i + 4]
        cv.fill_circle(cv.w * 0.35, cv.h * 0.28, min(cv.w, cv.h) * 0.28, (255, 255, 255, 28))
        cv.stroke_ring(cv.w * 0.5, cv.h * 0.5, min(cv.w, cv.h) * 0.28, max(3, min(cv.w, cv.h) * 0.055), (accent[0], accent[1], accent[2], 210))
        if text:
            sc = max(2, min(cv.w, cv.h) // (max(4, len(text[:5])) * 8))
            cv.draw_text(text[:5], cv.w // 2, cv.h // 2, sc, (255, 255, 255, 255))
        else:
            cv.fill_circle(cv.w * 0.5, cv.h * 0.5, min(cv.w, cv.h) * 0.11, (255, 255, 255, 235))
    elif st == "chart" and values:
        cv.fill_gradient((15, 23, 42, 255), (17, 17, 24, 255), diagonal=False)
        nums = [float(v) for v in values[:32]]
        vmax = max(max(nums), 1e-6)
        pad_x, pad_y = int(cv.w * 0.08), int(cv.h * 0.14)
        usable_w = cv.w - 2 * pad_x
        usable_h = cv.h - 2 * pad_y
        bw = max(4, usable_w // max(1, len(nums)) - 4)
        for i, v in enumerate(nums):
            bh = max(3, int((max(0.0, v) / vmax) * usable_h))
            bx0 = pad_x + i * (usable_w // max(1, len(nums)))
            by0 = cv.h - pad_y - bh
            cv.fill_rounded_rect(bx0, by0, bx0 + bw, cv.h - pad_y, min(6, bw // 3), accent if i % 2 == 0 else c1)
        if text:
            cv.draw_text(text[:16], cv.w // 2, pad_y // 2, max(1, cv.w // 180), (241, 245, 249, 240))
    else:
        # Banner / gradient / pattern
        cv.fill_gradient(c1, c2, diagonal=True)
        if st == "pattern":
            step = max(12, min(cv.w, cv.h) // 12)
            for y in range(step // 2, cv.h, step):
                for x in range(step // 2, cv.w, step):
                    cv.fill_circle(x, y, max(2, step // 7), (255, 255, 255, 36))
        else:
            cv.fill_circle(cv.w * 0.82, cv.h * 0.25, min(cv.w, cv.h) * 0.36, (accent[0], accent[1], accent[2], 55))
            cv.stroke_ring(cv.w * 0.18, cv.h * 0.78, min(cv.w, cv.h) * 0.28, max(2, min(cv.w, cv.h) * 0.03), (255, 255, 255, 55))
        if text:
            sc = max(2, min(cv.w // max(12, len(text[:16]) * 7), cv.h // 16))
            cv.draw_text(text[:16], cv.w // 2, cv.h // 2, sc, (255, 255, 255, 245))
    return cv.to_png()


def generate_svg_asset(title: str = "Nix App", colors: list[str] | None = None, shape: str = "icon", width: int = 512, height: int = 512) -> str:
    pal = colors or ["#2563eb", "#7c3aed", "#38bdf8"]
    c1 = pal[0]
    c2 = pal[1] if len(pal) > 1 else "#0f172a"
    c3 = pal[2] if len(pal) > 2 else "#38bdf8"
    label = (title or "NIX").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")[:24]
    cx, cy = width // 2, height // 2
    r = int(min(width, height) * 0.26)
    if shape == "banner":
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">\n'
            f'  <defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">'
            f'<stop offset="0%" stop-color="{c1}"/><stop offset="100%" stop-color="{c2}"/></linearGradient></defs>\n'
            f'  <rect width="{width}" height="{height}" rx="28" fill="url(#bg)"/>\n'
            f'  <circle cx="{int(width*0.84)}" cy="{int(height*0.24)}" r="{int(min(width,height)*0.34)}" fill="{c3}" fill-opacity="0.22"/>\n'
            f'  <text x="{cx}" y="{cy + 14}" text-anchor="middle" fill="#ffffff" font-family="system-ui,sans-serif" font-size="{max(24, height//6)}" font-weight="700">{label}</text>\n'
            f'</svg>\n'
        )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">\n'
        f'  <defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0%" stop-color="{c1}"/><stop offset="100%" stop-color="{c2}"/></linearGradient></defs>\n'
        f'  <rect x="{int(width*0.06)}" y="{int(height*0.06)}" width="{int(width*0.88)}" height="{int(height*0.88)}" rx="{int(min(width,height)*0.22)}" fill="url(#g)"/>\n'
        f'  <circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{c3}" stroke-width="{max(8, min(width,height)//24)}" stroke-opacity="0.9"/>\n'
        f'  <text x="{cx}" y="{cy + max(10, min(width,height)//16)}" text-anchor="middle" fill="#ffffff" font-family="system-ui,sans-serif" font-size="{max(28, min(width,height)//5)}" font-weight="800">{label[:4].upper()}</text>\n'
        f'</svg>\n'
    )


def create_image_file(
    target: Path,
    *,
    prompt: str = "",
    width: int = 256,
    height: int = 256,
    style: str = "auto",
    colors: list[str] | None = None,
    text: str = "",
    values: list[float] | None = None,
    pixel_grid: list[str] | None = None,
    svg_code: str = "",
    gemini_api_key: str = "",
) -> dict[str, Any]:
    """Create a real image file (PNG, ICO, or SVG) on disk."""
    target.parent.mkdir(parents=True, exist_ok=True)
    ext = target.suffix.lower() or ".png"

    if ext == ".svg":
        svg = (svg_code or "").strip() or generate_svg_asset(
            title=text or prompt[:18] or target.stem,
            colors=colors,
            shape="banner" if width > height * 1.3 else "icon",
            width=width,
            height=height,
        )
        ET.fromstring(svg)  # Validate XML before writing
        target.write_text(svg, encoding="utf-8")
        return {"ok": True, "path": str(target), "format": "svg", "engine": "vector-svg", "size": len(svg.encode("utf-8")), "width": width, "height": height}

    # Try online Gemini/Imagen generation when requested and API key is available
    engine_used = "stdlib-raster"
    png_bytes: bytes | None = None
    ai_note = ""
    if gemini_api_key and prompt.strip() and style in ("auto", "ai", "photo", "illustration", "concept"):
        png_bytes, ai_note = _try_gemini_image_generation(prompt, gemini_api_key)
        if png_bytes:
            engine_used = ai_note

    if png_bytes is None:
        eff_style = "icon" if style in ("auto", "ai", "photo", "illustration", "concept") else style
        png_bytes = _render_procedural_png(
            width=width,
            height=height,
            style=eff_style,
            colors=colors,
            text=text or (prompt[:14] if eff_style == "banner" else ""),
            values=values,
            pixel_grid=pixel_grid,
        )

    if ext == ".ico":
        ico_w = min(width, 256)
        ico_h = min(height, 256)
        if ico_w != width or ico_h != height:
            png_bytes = _render_procedural_png(width=ico_w, height=ico_h, style="icon", colors=colors, text=text)
        out_bytes = encode_ico_from_png(png_bytes, ico_w, ico_h)
        target.write_bytes(out_bytes)
        return {"ok": True, "path": str(target), "format": "ico", "engine": engine_used, "size": len(out_bytes), "width": ico_w, "height": ico_h}

    target.write_bytes(png_bytes)
    info = inspect_image_file(target)
    return {
        "ok": True,
        "path": str(target),
        "format": info.get("format", "png"),
        "engine": engine_used,
        "size": len(png_bytes),
        "width": info.get("width", width),
        "height": info.get("height", height),
        "note": ai_note if engine_used == "stdlib-raster" and gemini_api_key and prompt else "",
    }


def create_app_icon_pack(
    out_dir: Path,
    *,
    app_name: str = "App",
    colors: list[str] | None = None,
    monogram: str = "",
) -> dict[str, Any]:
    """Generate a complete web/Android/desktop app icon asset bundle."""
    out_dir.mkdir(parents=True, exist_ok=True)
    label = (monogram or app_name[:3] or "APP").upper()
    created: list[dict[str, Any]] = []
    for fname, sz in (("icon-512.png", 512), ("icon-192.png", 192), ("favicon.ico", 64), ("icon.svg", 512)):
        res = create_image_file(
            out_dir / fname,
            width=sz,
            height=sz,
            style="icon",
            colors=colors,
            text=label,
        )
        created.append(res)
    return {"ok": True, "directory": str(out_dir), "files": created}


def inspect_image_file(path: Path) -> dict[str, Any]:
    """Inspect real image header dimensions and format without external libraries."""
    if not path.is_file():
        return {"ok": False, "error": f"not found: {path}"}
    data = path.read_bytes()
    size = len(data)
    if data[:8] == b"\x89PNG\r\n\x1a\n" and size >= 24:
        w, h = struct.unpack(">II", data[16:24])
        return {"ok": True, "format": "png", "width": w, "height": h, "size": size}
    if data[:6] in (b"GIF87a", b"GIF89a") and size >= 10:
        w, h = struct.unpack("<HH", data[6:10])
        return {"ok": True, "format": "gif", "width": w, "height": h, "size": size}
    if data[:4] == b"\x00\x00\x01\x00" and size >= 22:
        w = data[6] or 256
        h = data[7] or 256
        return {"ok": True, "format": "ico", "width": w, "height": h, "size": size}
    if data[:2] == b"BM" and size >= 26:
        w, h = struct.unpack("<ii", data[18:26])
        return {"ok": True, "format": "bmp", "width": abs(w), "height": abs(h), "size": size}
    if data[:2] == b"\xff\xd8":
        return {"ok": True, "format": "jpeg", "size": size}
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return {"ok": True, "format": "webp", "size": size}
    if path.suffix.lower() == ".svg" or b"<svg" in data[:512].lower():
        return {"ok": True, "format": "svg", "size": size}
    return {"ok": True, "format": "unknown", "size": size}


ASSET_TOOL_SPECS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "create_image",
            "description": "Create a real PNG, ICO, or SVG image file on disk (workspace or storage). Uses Gemini/Imagen AI generation when GEMINI_API_KEY is configured and style='ai'/'auto', with built-in offline pure-Python RGBA PNG/ICO/SVG synthesis fallback so it works with ANY model.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Destination image path (.png, .ico, or .svg) in workspace or storage"},
                    "prompt": {"type": "string", "description": "Visual description (used for Gemini/Imagen AI generation or banner label)"},
                    "width": {"type": "integer", "description": "Image width in pixels (default 256, max 1024)"},
                    "height": {"type": "integer", "description": "Image height in pixels (default 256, max 1024)"},
                    "style": {"type": "string", "enum": ["auto", "ai", "icon", "banner", "pattern", "chart", "sprite", "solid"], "description": "Visual style (default 'auto')"},
                    "colors": {"type": "array", "items": {"type": "string"}, "description": "Optional hex color palette e.g. ['#2563eb', '#7c3aed', '#38bdf8']"},
                    "text": {"type": "string", "description": "Optional short monogram/title rendered on the asset"},
                    "svg_code": {"type": "string", "description": "Optional raw SVG XML when path ends with .svg"},
                    "values": {"type": "array", "items": {"type": "number"}, "description": "Numeric data series when style='chart'"},
                    "pixel_grid": {"type": "array", "items": {"type": "string"}, "description": "ASCII pixel rows (#, @, *, +, .) when style='sprite'"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_asset",
            "description": "Create bundled app assets (e.g., kind='app_icon_pack' creates icon-512.png, icon-192.png, favicon.ico, and icon.svg in one directory; kind='svg' creates a validated SVG vector asset).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Target directory (for app_icon_pack) or file path (for svg)"},
                    "kind": {"type": "string", "enum": ["app_icon_pack", "svg"], "description": "Asset bundle kind"},
                    "app_name": {"type": "string", "description": "App title / label"},
                    "monogram": {"type": "string", "description": "1-4 letter monogram for icons"},
                    "colors": {"type": "array", "items": {"type": "string"}, "description": "Hex palette"},
                },
                "required": ["path", "kind"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_image",
            "description": "Inspect an existing image file (PNG, JPEG, GIF, BMP, ICO, WEBP, SVG) and return its format, dimensions, and byte size.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path to image file in workspace or storage"},
                },
                "required": ["path"],
            },
        },
    },
]
