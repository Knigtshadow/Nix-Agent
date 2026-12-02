"""High-Craft Programmatic Animation & Film Emulation Engine (2x SSAA Pillow + Spring Physics + NumPy + OpenCV)."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Tuple

try:
    import cv2  # type: ignore
except ImportError:
    cv2 = None  # type: ignore  # Termux-safe fallback
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

# ---------------------------------------------------------------------------
# 1. Physics-Based Easing Solvers (Remotion / After Effects Parity)
# ---------------------------------------------------------------------------

def spring_value(
    t_sec: float,
    stiffness: float = 210.0,
    damping: float = 19.0,
    mass: float = 1.0,
) -> float:
    """Analytical damped harmonic oscillator (0.0 -> 1.0) with natural overshoot & settle."""
    t = max(0.0, float(t_sec))
    w0 = math.sqrt(stiffness / mass)
    zeta = damping / (2.0 * math.sqrt(stiffness * mass))
    if zeta < 0.999:
        wd = w0 * math.sqrt(1.0 - zeta * zeta)
        return 1.0 - math.exp(-zeta * w0 * t) * (
            math.cos(wd * t) + (zeta / math.sqrt(1.0 - zeta * zeta)) * math.sin(wd * t)
        )
    if zeta <= 1.001:
        return 1.0 - math.exp(-w0 * t) * (1.0 + w0 * t)
    s = math.sqrt(zeta * zeta - 1.0)
    r1, r2 = -w0 * (zeta - s), -w0 * (zeta + s)
    return 1.0 - (r2 * math.exp(r1 * t) - r1 * math.exp(r2 * t)) / (r2 - r1)


def cubic_bezier_y(t: float, x1: float = 0.22, y1: float = 1.0, x2: float = 0.36, y2: float = 1.0) -> float:
    """Newton-Raphson solver for CSS cubic-bezier(x1, y1, x2, y2) at normalized time t in [0, 1]."""
    t = max(0.0, min(1.0, float(t)))
    u = t
    for _ in range(6):
        x = 3 * (1 - u) ** 2 * u * x1 + 3 * (1 - u) * u ** 2 * x2 + u ** 3
        dx = 3 * (1 - u) ** 2 * x1 + 6 * (1 - u) * u * (x2 - x1) + 3 * u ** 2 * (1 - x2)
        if abs(dx) < 1e-6:
            break
        u = max(0.0, min(1.0, u - (x - t) / dx))
    return 3 * (1 - u) ** 2 * u * y1 + 3 * (1 - u) * u ** 2 * y2 + u ** 3


def _pil_to_bgr_alpha(img_rgba: Image.Image) -> Tuple[np.ndarray, np.ndarray]:
    arr = np.asarray(img_rgba, dtype=np.uint8)
    bgr = arr[:, :, [2, 1, 0]]
    a = arr[:, :, 3:4].astype(np.float32) / 255.0
    return bgr, a


def alpha_composite_bgr(dst_bgr: np.ndarray, ov_rgba: Image.Image) -> np.ndarray:
    """Fast RGBA PIL overlay onto BGR NumPy frame."""
    ov_bgr, ov_a = _pil_to_bgr_alpha(ov_rgba)
    return np.clip(dst_bgr.astype(np.float32) * (1.0 - ov_a) + ov_bgr.astype(np.float32) * ov_a, 0, 255).astype(np.uint8)


# ---------------------------------------------------------------------------
# 2. Kodak 2383 / Teal & Gold Cinematic Film Emulation (Fast Per-Frame)
# ---------------------------------------------------------------------------

class CinemaFilmGrader:
    """Precomputes S-curve LUT and vignette mask once for fast, broadcast-grade cinema grading."""

    def __init__(self, width: int, height: int, vignette_strength: float = 0.28, grain_sigma: float = 4.2) -> None:
        self.w = width
        self.h = height
        self.grain_sigma = grain_sigma
        # Filmic S-curve 256-entry LUT (toe lift 0.025, shoulder 0.975)
        x = np.linspace(0.0, 1.0, 256, dtype=np.float32)
        s = 1.0 / (1.0 + np.exp(-5.2 * (x - 0.5)))
        s = (s - s.min()) / (s.max() - s.min() + 1e-6)
        y = np.clip(0.024 + 0.952 * (0.42 * s + 0.58 * x), 0.0, 1.0)
        # Split-tone per-channel LUTs (B, G, R): cool teal shadows + warm amber/gold highlights
        sh = np.clip((0.5 - x) / 0.5, 0.0, 1.0) ** 1.5
        hi = np.clip((x - 0.5) / 0.5, 0.0, 1.0) ** 1.5
        self.lut_b = np.clip((y + sh * 0.036 - hi * 0.028) * 255.0, 0, 255).astype(np.uint8)
        self.lut_g = np.clip((y + sh * 0.008 + hi * 0.008) * 255.0, 0, 255).astype(np.uint8)
        self.lut_r = np.clip((y - sh * 0.022 + hi * 0.034) * 255.0, 0, 255).astype(np.uint8)

        yy, xx = np.ogrid[:height, :width]
        r2 = ((xx - width / 2.0) / (width / 2.0)) ** 2 + ((yy - height / 2.0) / (height / 2.0)) ** 2
        self.vig = (1.0 - vignette_strength * np.clip(r2 / 2.0, 0.0, 1.0)).astype(np.float32)[:, :, None]
        self._rng = np.random.default_rng(42)

    def grade(self, frame_bgr: np.ndarray, add_grain: bool = True) -> np.ndarray:
        out = np.empty_like(frame_bgr)
        out[:, :, 0] = self.lut_b[frame_bgr[:, :, 0]]
        out[:, :, 1] = self.lut_g[frame_bgr[:, :, 1]]
        out[:, :, 2] = self.lut_r[frame_bgr[:, :, 2]]
        f = out.astype(np.float32) * self.vig
        if add_grain and self.grain_sigma > 0:
            # Fast luma-weighted midtone film grain
            noise = self._rng.normal(0.0, self.grain_sigma, (self.h // 2, self.w // 2, 1)).astype(np.float32)
            noise_full = cv2.resize(noise, (self.w, self.h), interpolation=cv2.INTER_LINEAR)[:, :, None]
            f += noise_full
        return np.clip(f, 0, 255).astype(np.uint8)


# ---------------------------------------------------------------------------
# 3. Staggered Spring Kinetic Headline + Gliding Word-by-Word Karaoke Captions
# ---------------------------------------------------------------------------

def render_staggered_kinetic_headline(
    width: int,
    height: int,
    text: str,
    t_local: float,
    font: ImageFont.FreeTypeFont,
    hud_text: str = "",
    hud_font: ImageFont.FreeTypeFont | None = None,
    accent_rgb: Tuple[int, int, int] = (255, 215, 55),
) -> Image.Image:
    """2x-clean staggered spring slide-up + fade-in headline + animated top HUD badge."""
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)

    # Animated top HUD pill (critically damped slide-in from top)
    if hud_text and hud_font is not None:
        p_hud = min(1.0, max(0.0, spring_value(t_local, stiffness=220.0, damping=26.0)))
        hb = d.textbbox((0, 0), hud_text, font=hud_font)
        hw = (hb[2] - hb[0]) + 40
        hx1 = (width - hw) // 2
        hy = int(38 - (1.0 - p_hud) * 28)
        alpha_hud = int(225 * min(1.0, t_local / 0.18))
        d.rounded_rectangle(
            [hx1, hy, hx1 + hw, hy + 40],
            radius=20,
            fill=(10, 14, 24, alpha_hud),
            outline=(*accent_rgb, int(alpha_hud * 0.85)),
            width=2,
        )
        d.text((hx1 + 20, hy + 8), hud_text, font=hud_font, fill=(*accent_rgb, min(255, alpha_hud + 30)))

    words = [w for w in text.strip().split() if w]
    if not words:
        return layer

    space_w = d.textbbox((0, 0), " ", font=font)[2] + 10
    word_widths = [d.textbbox((0, 0), w, font=font)[2] - d.textbbox((0, 0), w, font=font)[0] for w in words]
    total_w = sum(word_widths) + space_w * max(0, len(words) - 1)
    cursor_x = (width - total_w) // 2
    base_y = 98

    for idx, (w_txt, ww) in enumerate(zip(words, word_widths)):
        w_t = t_local - idx * 0.08
        if w_t <= 0:
            cursor_x += ww + space_w
            continue
        sp = spring_value(w_t, stiffness=240.0, damping=18.0)
        alpha = int(255 * min(1.0, w_t / 0.16))
        dy = int((1.0 - sp) * 34)
        # Soft drop shadow + luminous gold fill
        d.text((cursor_x + 4, base_y + dy + 6), w_txt, font=font, fill=(0, 0, 0, int(alpha * 0.72)))
        d.text((cursor_x, base_y + dy), w_txt, font=font, fill=(*accent_rgb, alpha))
        cursor_x += ww + space_w

    return layer


def render_gliding_karaoke_caption(
    width: int,
    height: int,
    caption: str,
    t_local: float,
    beat_duration: float,
    font: ImageFont.FreeTypeFont,
    accent_rgb: Tuple[int, int, int] = (255, 210, 48),
) -> Image.Image:
    """Word-by-word gliding spring karaoke pill inside the 9:16 safe zone (2-4 words/chunk)."""
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    words = [w for w in caption.strip().split() if w]
    if not words:
        return layer

    # Chunk into crisp 3-4 word phrases so viewers never scan wide paragraphs
    chunk_size = 4 if len(words) > 4 else len(words)
    chunks = [words[i : i + chunk_size] for i in range(0, len(words), chunk_size)]
    dur = max(0.8, beat_duration)
    frac = min(0.999, max(0.0, t_local / dur))
    chunk_idx = min(len(chunks) - 1, int(frac * len(chunks)))
    chunk = chunks[chunk_idx]

    chunk_dur = dur / len(chunks)
    chunk_local = max(0.0, t_local - chunk_idx * chunk_dur)
    word_dur = chunk_dur / max(1, len(chunk))
    active_idx = min(len(chunk) - 1, int(chunk_local / max(0.05, word_dur)))
    word_local = max(0.0, chunk_local - active_idx * word_dur)

    d = ImageDraw.Draw(layer)
    pad_x, pad_y = 14, 9
    gap = 12
    boxes: List[Tuple[int, int]] = []
    for w in chunk:
        bb = d.textbbox((0, 0), w, font=font)
        boxes.append((bb[2] - bb[0], bb[3] - bb[1]))

    row_w = sum(bw for bw, _ in boxes) + gap * max(0, len(chunk) - 1)
    max_h = max(bh for _, bh in boxes)
    start_x = (width - row_w) // 2
    # Universal safe zone: ~79% height (clear of IG/TikTok bottom chrome)
    cy = int(height * 0.795)

    # Dark translucent backing bar
    bg_x1 = max(28, start_x - 24)
    bg_x2 = min(width - 28, start_x + row_w + 24)
    d.rounded_rectangle(
        [bg_x1, cy - 14, bg_x2, cy + max_h + 22],
        radius=18,
        fill=(10, 12, 20, 214),
        outline=(255, 255, 255, 42),
        width=1,
    )

    # Compute word x positions
    xs: List[int] = []
    cx = start_x
    for bw, _ in boxes:
        xs.append(cx)
        cx += bw + gap

    # Spring-glide the active highlight pill from previous word to active word
    prev_idx = max(0, active_idx - 1)
    sp = min(1.08, max(0.0, spring_value(word_local, stiffness=280.0, damping=22.0)))
    pill_x = xs[prev_idx] + (xs[active_idx] - xs[prev_idx]) * sp
    pill_w = boxes[prev_idx][0] + (boxes[active_idx][0] - boxes[prev_idx][0]) * sp
    d.rounded_rectangle(
        [int(pill_x - pad_x * 0.7), cy - pad_y + 2, int(pill_x + pill_w + pad_x * 0.7), cy + max_h + pad_y + 6],
        radius=12,
        fill=(*accent_rgb, 242),
    )

    # Draw words (dark crisp ink on active pill, clean soft white on inactive words)
    for i, (w, x0) in enumerate(zip(chunk, xs)):
        fill = (14, 16, 24, 255) if i == active_idx else (242, 246, 255, 215)
        d.text((x0, cy + 2), w, font=font, fill=fill)

    return layer


# ---------------------------------------------------------------------------
# 4. High-Craft B-Roll Motion Scenes (Replacing Basic Circle + 5 Bars)
# ---------------------------------------------------------------------------

def render_bezier_chart_scene(
    width: int,
    height: int,
    t_local: float,
    title: str,
    subtitle: str,
    stat_badge: str,
    f_title: ImageFont.FreeTypeFont,
    f_sub: ImageFont.FreeTypeFont,
    f_stat: ImageFont.FreeTypeFont,
) -> np.ndarray:
    """Animated smooth Catmull-Rom spline line/area chart + glowing cursor orb + floating bokeh."""
    # Deep atmospheric dark-slate radial gradient backdrop
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    dist = np.sqrt(((xx - width * 0.5) / (width * 0.65)) ** 2 + ((yy - height * 0.42) / (height * 0.55)) ** 2)
    glow = np.clip(1.0 - dist, 0.0, 1.0)
    frame = np.zeros((height, width, 3), dtype=np.uint8)
    frame[:, :, 0] = np.clip(18 + glow * 34, 0, 255).astype(np.uint8)  # B
    frame[:, :, 1] = np.clip(14 + glow * 22, 0, 255).astype(np.uint8)  # G
    frame[:, :, 2] = np.clip(10 + glow * 16, 0, 255).astype(np.uint8)  # R

    # Subtle drifting golden bokeh orbs
    for bi in range(7):
        bx = int((width * (0.12 + 0.14 * bi) + math.sin(t_local * 0.9 + bi) * 24) % width)
        by = int((height * (0.18 + 0.11 * bi) - t_local * (18 + bi * 4)) % height)
        cv2.circle(frame, (bx, by), 5 + (bi % 4) * 3, (35, 130, 195), -1, cv2.LINE_AA)

    # Frosted chart card backdrop
    cx1, cy1, cx2, cy2 = 46, int(height * 0.36), width - 46, int(height * 0.69)
    card_bg = cv2.GaussianBlur(frame[cy1:cy2, cx1:cx2], (25, 25), 0)
    frame[cy1:cy2, cx1:cx2] = np.clip(card_bg * 0.65 + np.array([28, 22, 18], dtype=np.float32), 0, 255).astype(np.uint8)
    cv2.rectangle(frame, (cx1, cy1), (cx2, cy2), (70, 95, 130), 1, cv2.LINE_AA)

    # Subtle horizontal gridlines
    for gi in range(1, 5):
        gy = int(cy1 + (cy2 - cy1) * (gi / 5.0))
        cv2.line(frame, (cx1 + 18, gy), (cx2 - 18, gy), (44, 48, 62), 1, cv2.LINE_AA)

    # Smooth spline curve points (Catmull-Rom / cosine interpolated)
    raw_vals = [0.16, 0.24, 0.21, 0.38, 0.45, 0.41, 0.64, 0.72, 0.89]
    n_samples = 140
    xs_norm = np.linspace(0, len(raw_vals) - 1, n_samples)
    ys_norm = np.interp(xs_norm, np.arange(len(raw_vals)), raw_vals)
    # Smooth with a small moving window for silky bezier look
    kern = np.ones(9) / 9.0
    ys_smooth = np.convolve(np.pad(ys_norm, (4, 4), mode="edge"), kern, mode="valid")

    prog = cubic_bezier_y(min(1.0, t_local / 1.35))
    k_show = max(2, int(prog * n_samples))
    pts = []
    chart_l, chart_r = cx1 + 26, cx2 - 26
    chart_b, chart_t = cy2 - 34, cy1 + 42
    for i in range(k_show):
        px = int(chart_l + (chart_r - chart_l) * (i / (n_samples - 1)))
        py = int(chart_b - (chart_b - chart_t) * ys_smooth[i])
        pts.append((px, py))

    # Gradient area fill beneath revealed curve
    poly = np.array(pts + [(pts[-1][0], chart_b), (pts[0][0], chart_b)], dtype=np.int32)
    fill_ov = frame.copy()
    cv2.fillPoly(fill_ov, [poly], (30, 145, 210))
    frame = cv2.addWeighted(frame, 0.78, fill_ov, 0.22, 0)

    # Crisp glowing gold curve + leading cursor orb
    pts_arr = np.array(pts, dtype=np.int32).reshape((-1, 1, 2))
    cv2.polylines(frame, [pts_arr], False, (40, 175, 255), 8, cv2.LINE_AA)
    cv2.polylines(frame, [pts_arr], False, (105, 230, 255), 3, cv2.LINE_AA)
    tip = pts[-1]
    cv2.circle(frame, tip, 18, (45, 195, 255), 2, cv2.LINE_AA)
    cv2.circle(frame, tip, 9, (255, 255, 255), -1, cv2.LINE_AA)

    # 2x-crisp PIL title + subtitle + spring-animated stat pill
    ov = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    sp = spring_value(t_local, stiffness=210.0, damping=19.0)
    dy = int((1.0 - sp) * 28)

    tb = d.textbbox((0, 0), title, font=f_title)
    d.text(((width - (tb[2] - tb[0])) // 2, 165 + dy), title, font=f_title, fill=(255, 255, 255, 255))
    sb = d.textbbox((0, 0), subtitle, font=f_sub)
    d.text(((width - (sb[2] - sb[0])) // 2, 232 + dy), subtitle, font=f_sub, fill=(175, 205, 255, 235))

    stb = d.textbbox((0, 0), stat_badge, font=f_stat)
    sw = (stb[2] - stb[0]) + 46
    sx1 = (width - sw) // 2
    sy1 = 285 + int((1.0 - spring_value(max(0.0, t_local - 0.12), stiffness=240.0, damping=18.0)) * 22)
    d.rounded_rectangle([sx1, sy1, sx1 + sw, sy1 + 54], radius=16, fill=(255, 215, 55, 245))
    d.text((sx1 + 23, sy1 + 11), stat_badge, font=f_stat, fill=(14, 16, 22, 255))

    return alpha_composite_bgr(frame, ov)


def render_glass_kpi_3d_scene(
    width: int,
    height: int,
    t_local: float,
    title: str,
    subtitle: str,
    stat_badge: str,
    f_title: ImageFont.FreeTypeFont,
    f_sub: ImageFont.FreeTypeFont,
    f_stat: ImageFont.FreeTypeFont,
) -> np.ndarray:
    """3D perspective-tilted glassmorphic proof card with elevation shadow, specular rim & animated progress ring."""
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    dist = np.sqrt(((xx - width * 0.5) / (width * 0.6)) ** 2 + ((yy - height * 0.48) / (height * 0.5)) ** 2)
    glow = np.clip(1.0 - dist, 0.0, 1.0)
    frame = np.zeros((height, width, 3), dtype=np.uint8)
    frame[:, :, 0] = np.clip(24 + glow * 42, 0, 255).astype(np.uint8)
    frame[:, :, 1] = np.clip(18 + glow * 26, 0, 255).astype(np.uint8)
    frame[:, :, 2] = np.clip(12 + glow * 14, 0, 255).astype(np.uint8)

    # Render supersampled glassmorphic card on its own RGBA canvas, then apply subtle 3D perspective tilt
    cw, ch = 580, 420
    card = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    cd = ImageDraw.Draw(card)
    cd.rounded_rectangle([4, 4, cw - 4, ch - 4], radius=32, fill=(22, 30, 48, 228), outline=(255, 215, 80, 195), width=3)
    # Top specular rim highlight
    cd.line([(36, 6), (cw - 36, 6)], fill=(255, 255, 255, 145), width=2)

    tb = cd.textbbox((0, 0), title, font=f_title)
    cd.text(((cw - (tb[2] - tb[0])) // 2, 42), title, font=f_title, fill=(255, 255, 255, 255))
    sb = cd.textbbox((0, 0), subtitle, font=f_sub)
    cd.text(((cw - (sb[2] - sb[0])) // 2, 112), subtitle, font=f_sub, fill=(170, 204, 255, 235))

    # Animated stat pill inside card
    stb = cd.textbbox((0, 0), stat_badge, font=f_stat)
    sw = (stb[2] - stb[0]) + 46
    sx1 = (cw - sw) // 2
    cd.rounded_rectangle([sx1, 175, sx1 + sw, 232], radius=16, fill=(255, 215, 55, 245))
    cd.text((sx1 + 23, 187), stat_badge, font=f_stat, fill=(14, 16, 22, 255))

    # Animated precision progress gauge bar inside card
    prog = cubic_bezier_y(min(1.0, t_local / 1.15))
    bx1, by1, bx2, by2 = 64, 290, cw - 64, 314
    cd.rounded_rectangle([bx1, by1, bx2, by2], radius=12, fill=(45, 55, 78, 220))
    fill_x = bx1 + max(24, int((bx2 - bx1) * prog))
    cd.rounded_rectangle([bx1, by1, fill_x, by2], radius=12, fill=(56, 189, 248, 245))
    cd.text((bx1, 336), f"VERIFIED SCORE  {int(round(prog * 98))}%", font=f_sub, fill=(255, 225, 110, 240))

    # Apply subtle 3D perspective tilt that gently breathes with time
    sp = spring_value(t_local, stiffness=180.0, damping=18.0)
    tilt = math.sin(t_local * 1.4) * 14.0 + (1.0 - sp) * 34.0
    card_np = np.asarray(card, dtype=np.uint8)
    src_pts = np.float32([[0, 0], [cw, 0], [cw, ch], [0, ch]])
    dst_pts = np.float32([
        [max(0.0, tilt), max(0.0, tilt * 0.4)],
        [cw - max(0.0, -tilt), max(0.0, -tilt * 0.4)],
        [cw - max(0.0, tilt * 0.6), ch - max(0.0, -tilt * 0.3)],
        [max(0.0, -tilt * 0.6), ch - max(0.0, tilt * 0.3)],
    ])
    M = cv2.getPerspectiveTransform(src_pts, dst_pts)
    warped = cv2.warpPerspective(card_np, M, (cw, ch), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
    warped_img = Image.fromarray(warped, mode="RGBA")

    # Elevation drop shadow + composite centered
    ov = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    ox = (width - cw) // 2
    oy = int(height * 0.25 + (1.0 - sp) * 48)
    shadow_alpha = warped_img.split()[3].point(lambda p: int(p * 0.45))
    shadow = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    shadow.putalpha(shadow_alpha)
    shadow = shadow.filter(ImageFilter.GaussianBlur(18))
    ov.alpha_composite(shadow, (ox, oy + 22))
    ov.alpha_composite(warped_img, (ox, oy))
    return alpha_composite_bgr(frame, ov)
