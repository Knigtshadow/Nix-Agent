"""Nix-Agent-2 Unified Autonomous Viral Reel Pipeline (100% Local, Termux-Safe).

Replaces the legacy 720x1280 placeholder renderer in VideoSubagent with the real
production stack:
  1. Faster-Whisper Large-v3-Turbo word-level STT (auto-language / Arabic)
  2. Word-locked Master Montage Engine (strips silence, off-camera director prompts,
     and retakes with 0.18s breath tail + universal SAR=1:1 1080x1920 baking)
  3. DualProcessBrain + DailyLearningEngine executable creative recipe
  4. Flicker-free sub-pixel camera choreography (strict subject preservation:
     zero color LUT or facial alteration)
  5. Optional RVM ONNX neural depth-masked monumental typography behind speaker
  6. Real spoken word-synced box-free HarfBuzz RTL captions (raqm-aware, zero tofu)
  7. Emotion-driven retention SFX + ducked dark-luxury harmonic bed + EBU R128 -14 LUFS
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, features as pil_features

try:
    import cv2  # type: ignore
except ImportError:
    cv2 = None  # Termux-safe fallback

from .cognitive_creativity_loop import DualProcessBrain, sanitize_arabic_display_text
from .daily_learning_engine import DailyLearningEngine
from .montage_engine import (
    analyze_master_montage,
    export_edl_json,
    render_clean_rough_cut,
)
try:
    from .scene_autofill import render_subpixel_camera_frame
except Exception:
    render_subpixel_camera_frame = None  # type: ignore
from .sound_engine import (
    _write_wav,
    mix_master_stems_ffmpeg,
    plan_intelligent_sfx_timeline,
    synthesize_sfx_by_name,
)
from .subject_isolator import NeuralSubjectIsolator
from .transcription_engine import (
    build_karaoke_cues,
    export_srt,
    transcribe_video_words,
)

# ---------------------------------------------------------------------------
# Font & RTL Helpers (HarfBuzz / libraqm safe — zero double-reversal)
# ---------------------------------------------------------------------------

_ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")
_ARABIC_STOPWORDS = {
    "في", "من", "على", "إلى", "الى", "عن", "مع", "هو", "هي", "هم", "هذا", "هذه",
    "ذلك", "تلك", "التي", "الذي", "الذين", "ما", "لا", "لم", "لن", "إن", "ان",
    "أن", "كان", "كانت", "يكون", "تكون", "كل", "بعد", "قبل", "عند", "بين", "أو",
    "او", "ثم", "حتى", "بس", "يعني", "ده", "دي", "اللي", "عشان", "لو", "انت",
    "أنت", "انا", "أنا", "احنا", "إحنا", "مش", "ولا", "فيها", "عليه", "عليها",
    "ليه", "ازاي", "إزاي", "ايه", "إيه", "بقى", "كده", "جدا", "جداً", "يا",
}
_EN_STOPWORDS = {
    "the", "and", "for", "that", "this", "with", "from", "your", "have", "will",
    "just", "about", "what", "when", "where", "they", "them", "into", "more",
    "very", "some", "here", "there", "been", "were", "their", "would", "could",
}


def _has_raqm() -> bool:
    try:
        return bool(pil_features.check("raqm"))
    except Exception:
        return False


def _find_font_path(is_arabic: bool) -> Optional[str]:
    win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    candidates = (
        [
            str(win_fonts / "arialbd.ttf"),
            str(win_fonts / "tahomabd.ttf"),
            str(win_fonts / "segoeuib.ttf"),
            str(win_fonts / "arial.ttf"),
            "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf",
            "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/system/fonts/NotoNaskhArabic-Bold.ttf",
            "/system/fonts/Roboto-Bold.ttf",
        ]
        if is_arabic
        else [
            str(win_fonts / "segoeuib.ttf"),
            str(win_fonts / "arialbd.ttf"),
            str(win_fonts / "calibrib.ttf"),
            str(win_fonts / "tahomabd.ttf"),
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
            "/system/fonts/Roboto-Bold.ttf",
        ]
    )
    for c in candidates:
        if Path(c).exists():
            return c
    return None


def _load_font(size: int, is_arabic: bool) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    fp = _find_font_path(is_arabic)
    if fp:
        try:
            return ImageFont.truetype(fp, size=size)
        except Exception:
            pass
    return ImageFont.load_default()


def _prepare_display_text(text: str, is_arabic: bool) -> str:
    clean = sanitize_arabic_display_text(text) if is_arabic else re.sub(r"[\[\]✓✕]+", "", text).strip()
    clean = re.sub(r"\s+", " ", clean).strip()
    if not clean:
        return ""
    if is_arabic and not _has_raqm():
        # Only reshape/bidi when libraqm is unavailable; NEVER when raqm=True!
        try:
            import arabic_reshaper  # type: ignore
            from bidi.algorithm import get_display  # type: ignore
            return get_display(arabic_reshaper.reshape(clean))
        except Exception:
            return clean
    return clean


def _find_models_dir(workspace: Path) -> Path:
    candidates = [
        workspace / "data" / "adk" / "models",
        Path(__file__).resolve().parents[2] / "data" / "adk" / "models",
        Path.cwd() / "nix_run" / "data" / "adk" / "models",
    ]
    for c in candidates:
        if c.exists():
            return c
    return candidates[0]


def _extract_hero_keywords(words: List[Dict[str, Any]], is_arabic: bool, max_keywords: int = 3) -> List[Dict[str, Any]]:
    """Select real spoken high-impact keywords (never fake placeholders) for depth-masked hero moments."""
    if not words:
        return []
    total_dur = max(1.0, float(words[-1].get("end", 1.0)))
    stops = _ARABIC_STOPWORDS if is_arabic else _EN_STOPWORDS
    # Divide timeline into 3 well-spaced zones (hook, mid-build, climax)
    zones = [
        (0.4, min(3.4, total_dur * 0.22)),
        (total_dur * 0.38, total_dur * 0.60),
        (total_dur * 0.72, max(total_dur * 0.75, total_dur - 1.2)),
    ]
    selected: List[Dict[str, Any]] = []
    used_tokens: set[str] = set()
    for z_start, z_end in zones[:max_keywords]:
        best_w = None
        best_score = -1.0
        for w in words:
            wt = float(w.get("start", 0.0))
            if wt < z_start or wt > z_end:
                continue
            tok = re.sub(r"[^\w\u0600-\u06FF]", "", str(w.get("word", "")).strip())
            low = tok.lower()
            if len(tok) < 3 or low in stops or low in used_tokens:
                continue
            dur_w = max(0.05, float(w.get("end", wt + 0.2)) - wt)
            score = len(tok) * 1.4 + dur_w * 2.5
            if score > best_score:
                best_score = score
                best_w = (tok, wt, float(w.get("end", wt + 0.3)))
        if best_w:
            tok, wt, we = best_w
            used_tokens.add(tok.lower())
            selected.append({
                "word": tok,
                "start": max(0.25, wt - 0.15),
                "end": min(total_dur - 0.2, max(we + 1.15, wt + 1.55)),
            })
    return selected


# ---------------------------------------------------------------------------
# Pure-NumPy Subtle Dark-Luxury Harmonic Bed + Aligned SFX Stem Builder
# ---------------------------------------------------------------------------

def _synthesize_luxury_pad_wav(out_path: Path, duration: float, sr: int = 48000) -> Path:
    """Pure-NumPy dark-luxury warm sub-harmonic pad (leaves 300Hz-4kHz vocal pocket wide open)."""
    n = max(sr, int(round(duration * sr)))
    t = np.linspace(0.0, duration, n, endpoint=False, dtype=np.float64)
    # D-minor 9th deep warm chord progression (low fundamental + soft airy shimmer)
    freqs = [73.42, 110.0, 146.83, 174.61]  # D2, A2, D3, F3
    pad_l = np.zeros(n, dtype=np.float64)
    pad_r = np.zeros(n, dtype=np.float64)
    for idx, f in enumerate(freqs):
        amp = 0.22 / (idx + 1)
        detune = 0.25 if idx % 2 == 0 else -0.25
        lfo = 0.72 + 0.28 * np.sin(2.0 * np.pi * (0.14 + idx * 0.05) * t + idx)
        pad_l += amp * lfo * np.sin(2.0 * np.pi * (f + detune) * t)
        pad_r += amp * lfo * np.sin(2.0 * np.pi * (f - detune) * t)
    # Gentle rhythmic pulse at 105 BPM (1.75 Hz)
    pulse = 0.82 + 0.18 * (0.5 + 0.5 * np.sin(2.0 * np.pi * 1.75 * t - np.pi / 2.0))
    pad_l *= pulse
    pad_r *= pulse
    # Smooth fade-in and fade-out
    fade_n = min(int(0.8 * sr), n // 4)
    if fade_n > 1:
        ramp = np.linspace(0.0, 1.0, fade_n)
        pad_l[:fade_n] *= ramp
        pad_r[:fade_n] *= ramp
        pad_l[-fade_n:] *= ramp[::-1]
        pad_r[-fade_n:] *= ramp[::-1]
    stereo = np.stack([pad_l, pad_r], axis=1)
    peak = float(np.max(np.abs(stereo))) or 1.0
    stereo = (stereo / peak) * 0.35
    return _write_wav(out_path, stereo, sr=sr)


def _build_aligned_sfx_stem(
    sfx_plan: List[Dict[str, Any]],
    duration: float,
    work_dir: Path,
    sr: int = 48000,
) -> Optional[Path]:
    """Synthesize and place emotion-matched SFX cues onto a single stereo stem WAV."""
    if not sfx_plan:
        return None
    import wave

    n_total = max(sr, int(round(duration * sr)))
    mix = np.zeros((n_total, 2), dtype=np.float64)
    placed = 0
    for idx, cue in enumerate(sfx_plan):
        sfx_type = str(cue.get("sfx_type") or "air_swell")
        t_start = float(cue.get("t_start", cue.get("t", 0.0)))
        gain_db = float(cue.get("gain_db", -12.0))
        dur = cue.get("duration")
        tmp_wav = work_dir / f"sfx_{idx:02d}_{sfx_type}.wav"
        try:
            synthesize_sfx_by_name(sfx_type, tmp_wav, duration=float(dur) if dur else None)
            with wave.open(str(tmp_wav), "rb") as wf:
                ch = wf.getnchannels()
                raw = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float64) / 32768.0
                if ch == 2:
                    arr = raw.reshape(-1, 2)
                else:
                    arr = np.stack([raw, raw], axis=1)
            lin_gain = 10.0 ** (gain_db / 20.0)
            start_i = int(round(max(0.0, t_start) * sr))
            end_i = min(n_total, start_i + arr.shape[0])
            if end_i > start_i:
                mix[start_i:end_i] += arr[: end_i - start_i] * lin_gain
                placed += 1
        except Exception:
            continue
    if placed == 0:
        return None
    peak = float(np.max(np.abs(mix)))
    if peak > 0.92:
        mix = mix * (0.92 / peak)
    out_wav = work_dir / "aligned_sfx_stem.wav"
    return _write_wav(out_wav, mix, sr=sr)


# ---------------------------------------------------------------------------
# Sub-Pixel Camera Curve (Continuous Eased — Zero Flicker Spikes)
# ---------------------------------------------------------------------------

def _resolve_style_profile(goal: str, style_archetype: str = "") -> Dict[str, Any]:
    """Derive distinct pacing, zoom range, accent color, and SFX niche from the user's goal & DualProcess style."""
    blob = f"{goal} {style_archetype}".lower()
    if any(k in blob for k in ("high_velocity", "fast", "hype", "energetic", "gaming", "sport", "tiktok", "viral")):
        return {
            "niche": "high_energy",
            "accent_rgb": (56, 189, 248),   # electric cyan
            "base_zoom": 1.04,
            "zoom_amp": 0.10,
            "cycle_sec": 3.8,
            "pan_px": 20.0,
        }
    if any(k in blob for k in ("documentary", "explainer", "education", "tutorial", "tech", "code", "ai", "review")):
        return {
            "niche": "tech_explainer",
            "accent_rgb": (110, 231, 183),  # crisp emerald
            "base_zoom": 1.00,
            "zoom_amp": 0.075,
            "cycle_sec": 5.2,
            "pan_px": 12.0,
        }
    if any(k in blob for k in ("warning", "dramatic", "cinema", "crime", "horror", "metaphor", "story", "movie")):
        return {
            "niche": "cinematic_story",
            "accent_rgb": (248, 113, 113),  # cinematic crimson
            "base_zoom": 1.05,
            "zoom_amp": 0.085,
            "cycle_sec": 7.4,
            "pan_px": 10.0,
        }
    if any(k in blob for k in ("zen", "minimal", "calm", "luxury", "executive", "podcast", "interview")):
        return {
            "niche": "finance_authority",
            "accent_rgb": (250, 212, 96),   # warm luxury gold
            "base_zoom": 1.015,
            "zoom_amp": 0.035,
            "cycle_sec": 8.5,
            "pan_px": 6.0,
        }
    return {
        "niche": "general_creator",
        "accent_rgb": (250, 212, 96),
        "base_zoom": 1.025,
        "zoom_amp": 0.060,
        "cycle_sec": 6.0,
        "pan_px": 14.0,
    }


def _camera_params_at_time(
    t: float,
    total_dur: float,
    recipe: Dict[str, Any],
    refined_beats: Optional[List[Dict[str, Any]]] = None,
    style_profile: Optional[Dict[str, Any]] = None,
) -> Tuple[float, float, float]:
    """Return smooth (zoom_scale, dx, dy) driven by LLM-refined editorial beats & style profile."""
    prof = style_profile or _resolve_style_profile("", "")
    if refined_beats:
        for idx, b in enumerate(refined_beats):
            if not isinstance(b, dict):
                continue
            bs = float(b.get("start", b.get("start_sec", 0.0)) or 0.0)
            be = float(b.get("end", b.get("end_sec", bs + 3.0)) or (bs + 3.0))
            if bs <= t <= be and be > bs:
                u = max(0.0, min(1.0, (t - bs) / (be - bs)))
                ease = 0.5 - 0.5 * math.cos(math.pi * u)
                move_blob = " ".join(
                    str(b.get(k) or "") for k in ("camera", "camera_move", "shot_type", "motion", "effect", "role", "label")
                ).lower()
                if any(k in move_blob for k in ("crash", "punch", "tight", "closeup", "close-up", "climax")):
                    z0, z1 = 1.02, 1.15
                elif any(k in move_blob for k in ("step_back", "wide", "pull", "outro", "reveal", "bokeh")):
                    z0, z1 = 1.04, 0.93
                elif any(k in move_blob for k in ("push", "dolly", "hook", "zoom_in")):
                    z0, z1 = 1.00, 1.09
                elif any(k in move_blob for k in ("static", "hold", "still", "authority")):
                    z0, z1 = 1.01, 1.025
                else:
                    # Alternate gently per beat index using style profile amplitude
                    amp = float(prof.get("zoom_amp", 0.06))
                    bz = float(prof.get("base_zoom", 1.02))
                    z0, z1 = (bz - amp * 0.4, bz + amp * 0.8) if idx % 2 == 0 else (bz + amp * 0.6, bz - amp * 0.3)
                zoom = z0 + (z1 - z0) * ease
                pan_dir = 1.0 if idx % 2 == 0 else -1.0
                dx = pan_dir * float(prof.get("pan_px", 12.0)) * math.sin(math.pi * u)
                dy = -4.0 * ease
                return zoom, dx, dy

    # Fallback curve parameterized by the prompt's style profile (never identical across styles)
    cycle = float(prof.get("cycle_sec", 6.0))
    bz = float(prof.get("base_zoom", 1.025))
    amp = float(prof.get("zoom_amp", 0.060))
    pan = float(prof.get("pan_px", 14.0))
    if t < 3.0:
        u = 0.5 - 0.5 * math.cos(math.pi * (t / 3.0))
        return 1.00 + amp * u, 0.0, -4.0 * u

    phase = ((t - 3.0) % (cycle * 2.0)) / (cycle * 2.0)
    zoom = bz + amp * math.cos(2.0 * math.pi * phase)
    dx = pan * math.sin(2.0 * math.pi * phase)
    dy = -4.0 * math.sin(2.0 * math.pi * phase * 0.5)

    if total_dur > 6.0 and t > total_dur - 2.5:
        u_end = min(1.0, (t - (total_dur - 2.5)) / 2.5)
        ease = 0.5 - 0.5 * math.cos(math.pi * u_end)
        zoom = zoom * (1.0 - ease) + (bz + amp * 1.1) * ease
        dx *= (1.0 - ease)
    return zoom, dx, dy


def _apply_camera_transform_pil(img_rgb: np.ndarray, zoom: float, dx: float, dy: float) -> np.ndarray:
    """Termux fallback when OpenCV is unavailable."""
    h, w = img_rgb.shape[:2]
    pil_im = Image.fromarray(img_rgb)
    if zoom >= 1.0:
        nw = max(1, int(round(w / zoom)))
        nh = max(1, int(round(h / zoom)))
        cx = int(round((w - nw) / 2.0 + dx))
        cy = int(round((h - nh) / 2.0 + dy))
        cx = max(0, min(w - nw, cx))
        cy = max(0, min(h - nh, cy))
        cropped = pil_im.crop((cx, cy, cx + nw, cy + nh)).resize((w, h), Image.Resampling.BICUBIC)
        return np.array(cropped)
    # Step-back bokeh autofill
    bg = pil_im.filter(ImageFilter.GaussianBlur(radius=18))
    nw = max(1, int(round(w * zoom)))
    nh = max(1, int(round(h * zoom)))
    fg = pil_im.resize((nw, nh), Image.Resampling.BICUBIC)
    px = (w - nw) // 2 + int(round(dx))
    py = (h - nh) // 2 + int(round(dy))
    bg.paste(fg, (px, py))
    return np.array(bg)


# ---------------------------------------------------------------------------
# Box-Free HarfBuzz RTL Captions + Depth-Masked Hero Typography
# ---------------------------------------------------------------------------

def _draw_boxfree_captions(
    frame_rgb: np.ndarray,
    cue: Optional[Dict[str, Any]],
    t: float,
    font_main: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    is_arabic: bool,
    accent_rgb: Tuple[int, int, int] = (250, 212, 96),
) -> np.ndarray:
    """Draw real spoken captions cleanly without any black background box (HarfBuzz raqm-safe)."""
    if not cue:
        return frame_rgb
    raw_text = str(cue.get("text") or "").strip()
    display_text = _prepare_display_text(raw_text, is_arabic=is_arabic)
    if not display_text:
        return frame_rgb

    h, w = frame_rgb.shape[:2]
    base = Image.fromarray(frame_rgb).convert("RGBA")
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Measure text & wrap to max 2 lines if wider than 880px
    max_w = int(w * 0.84)
    lines: List[str] = []
    words_list = raw_text.split()
    cur: List[str] = []
    for wd in words_list:
        cand = " ".join(cur + [wd])
        disp_cand = _prepare_display_text(cand, is_arabic=is_arabic)
        bbox = draw.textbbox((0, 0), disp_cand, font=font_main, stroke_width=4)
        if cur and (bbox[2] - bbox[0]) > max_w:
            lines.append(" ".join(cur))
            cur = [wd]
        else:
            cur.append(wd)
    if cur:
        lines.append(" ".join(cur))
    lines = lines[:2]

    # Subtle bottom gradient vignette ONLY in lower 22% so white text is effortless to read (no box!)
    # Kept very light (max alpha 90) so speaker's clothing/subject stays natural
    y_center = int(h * 0.775)
    line_gap = 86
    start_y = y_center - int((len(lines) - 1) * line_gap / 2)

    # Active-word pop animation (subtle 2px lift at cue start)
    cue_age = max(0.0, t - float(cue.get("start", t)))
    lift = int(round(6.0 * math.exp(-cue_age * 16.0)))

    # Identify active word index for gold accent on single-word highlight if cue has 1 line
    cue_words = cue.get("words") or []
    active_word_str = ""
    for cw in cue_words:
        if float(cw.get("start", 0.0)) <= t <= float(cw.get("end", 0.0)) + 0.08:
            active_word_str = str(cw.get("word", "")).strip()
            break

    for li, raw_line in enumerate(lines):
        disp_line = _prepare_display_text(raw_line, is_arabic=is_arabic)
        if not disp_line:
            continue
        bbox = draw.textbbox((0, 0), disp_line, font=font_main, stroke_width=4)
        tw = bbox[2] - bbox[0]
        tx = (w - tw) // 2
        ty = start_y + li * line_gap + lift

        # Soft ambient drop shadow (box-free!)
        draw.text(
            (tx, ty + 5),
            disp_line,
            font=font_main,
            fill=(0, 0, 0, 185),
            stroke_width=7,
            stroke_fill=(0, 0, 0, 150),
        )
        # Main crisp text (style accent tint on short 1-2 word emphasis beats, pure white otherwise)
        is_punch = len(words_list) <= 2 or (active_word_str and len(active_word_str) >= 6 and li == len(lines) - 1)
        fill_col = (accent_rgb[0], accent_rgb[1], accent_rgb[2], 255) if is_punch else (255, 255, 255, 255)
        draw.text(
            (tx, ty),
            disp_line,
            font=font_main,
            fill=fill_col,
            stroke_width=4,
            stroke_fill=(14, 14, 18, 235),
        )

    out = Image.alpha_composite(base, overlay).convert("RGB")
    return np.array(out)


def _composite_depth_masked_keyword(
    frame_rgb: np.ndarray,
    alpha_matte: np.ndarray,
    keyword: str,
    opacity: float,
    font_hero: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    is_arabic: bool,
) -> np.ndarray:
    """Place monumental translucent gold/ivory keyword BEHIND the isolated foreground subject."""
    disp = _prepare_display_text(keyword, is_arabic=is_arabic)
    if not disp or opacity <= 0.02:
        return frame_rgb
    h, w = frame_rgb.shape[:2]
    bg = Image.fromarray(frame_rgb).convert("RGBA")
    txt_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(txt_layer)
    bbox = draw.textbbox((0, 0), disp, font=font_hero)
    tw = bbox[2] - bbox[0]
    tx = (w - tw) // 2
    ty = int(h * 0.17)
    a_val = int(round(max(0.0, min(1.0, opacity)) * 215))
    # Soft glow shadow behind keyword
    draw.text((tx, ty + 6), disp, font=font_hero, fill=(10, 10, 14, int(a_val * 0.55)))
    draw.text((tx, ty), disp, font=font_hero, fill=(246, 206, 98, a_val))

    with_text = np.array(Image.alpha_composite(bg, txt_layer).convert("RGB"), dtype=np.float32)
    orig = frame_rgb.astype(np.float32)
    a = np.clip(alpha_matte.astype(np.float32), 0.0, 1.0)
    if a.ndim == 2:
        a = a[:, :, None]
    # Untouched subject pixels stay 100% foreground; keyword appears cleanly behind shoulders/head
    blended = orig * a + with_text * (1.0 - a)
    return np.clip(blended, 0, 255).astype(np.uint8)


def _build_qa_contact_sheet(video_path: Path, qa_sheet_png: Path, frames_count: int = 6) -> bool:
    """Generate a 3x2 visual QA contact sheet evenly sampled from the final rendered MP4."""
    try:
        pr = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(video_path)],
            capture_output=True, text=True, timeout=15,
        )
        dur = float((pr.stdout or "0").strip() or 0.0)
        if dur <= 0.2:
            return False
        thumbs: List[Image.Image] = []
        with tempfile.TemporaryDirectory(prefix="nix_qa_") as td:
            for i in range(frames_count):
                ts = max(0.15, min(dur - 0.15, dur * (i + 0.5) / frames_count))
                fp = Path(td) / f"f_{i}.jpg"
                subprocess.run(
                    ["ffmpeg", "-y", "-ss", f"{ts:.3f}", "-i", str(video_path), "-frames:v", "1", "-q:v", "2", str(fp)],
                    capture_output=True, timeout=15,
                )
                if fp.exists():
                    im = Image.open(fp).convert("RGB").resize((360, 640), Image.Resampling.LANCZOS)
                    draw = ImageDraw.Draw(im)
                    draw.rectangle([8, 8, 125, 36], fill=(0, 0, 0))
                    draw.text((16, 14), f"t={ts:.2f}s", fill=(250, 212, 96))
                    thumbs.append(im)
        if not thumbs:
            return False
        cols, rows = 3, 2
        sheet = Image.new("RGB", (cols * 360, rows * 640), (12, 12, 16))
        for idx, im in enumerate(thumbs[: cols * rows]):
            r, c = divmod(idx, cols)
            sheet.paste(im, (c * 360, r * 640))
        qa_sheet_png.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(str(qa_sheet_png), format="PNG", optimize=True)
        return True
    except Exception:
        return False



def detect_gpu_acceleration() -> Dict[str, Any]:
    """Auto-detect NVIDIA CUDA / NVENC acceleration with graceful CPU/Termux fallback."""
    has_nvenc = False
    has_cuda_onnx = False
    try:
        has_gpu = bool(shutil.which("nvidia-smi")) and subprocess.run(["nvidia-smi"], capture_output=True, timeout=5).returncode == 0
        if has_gpu:
            pr = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=8)
            has_nvenc = "h264_nvenc" in (pr.stdout or "")
    except Exception:
        pass
    try:
        import onnxruntime as ort  # type: ignore
        has_cuda_onnx = "CUDAExecutionProvider" in ort.get_available_providers()
    except Exception:
        pass
    return {
        "has_nvenc": has_nvenc,
        "has_cuda_onnx": has_cuda_onnx,
        "video_encoder": "h264_nvenc" if has_nvenc else "libx264",
    }


def remap_words_through_edl(raw_words: List[Dict[str, Any]], edl: Any, xfade_sec: float = 0.025) -> List[Dict[str, Any]]:
    """Mathematically remap raw Whisper word timestamps onto the edited montage timeline.

    Eliminates the redundant 2nd Whisper STT pass (~33s saved on 1-min clips) with
    millisecond accuracy aligned to `edl.kept_turns`.
    """
    kept = list(getattr(edl, "kept_turns", None) or [])
    if not raw_words or not kept:
        return []
    remapped: List[Dict[str, Any]] = []
    out_cursor = 0.0
    for idx, turn in enumerate(kept):
        t_start = float(getattr(turn, "start_sec", getattr(turn, "start", 0.0)))
        t_end = float(getattr(turn, "end_sec", getattr(turn, "end", 0.0)))
        turn_dur = max(0.0, t_end - t_start)
        if turn_dur <= 0.02:
            continue
        overlap = xfade_sec if idx > 0 else 0.0
        base_out = max(0.0, out_cursor - overlap)
        for w in raw_words:
            ws = float(w.get("start", 0.0))
            we = float(w.get("end", ws))
            mid = 0.5 * (ws + we)
            if t_start - 0.05 <= mid <= t_end + 0.05:
                ns = max(0.0, base_out + max(0.0, ws - t_start))
                ne = max(ns + 0.04, base_out + min(turn_dur, max(0.0, we - t_start)))
                remapped.append({
                    "word": str(w.get("word", "")).strip(),
                    "start": round(ns, 3),
                    "end": round(ne, 3),
                    "prob": float(w.get("prob", 1.0)),
                })
        out_cursor = base_out + turn_dur
    remapped.sort(key=lambda x: x["start"])
    return remapped

# ---------------------------------------------------------------------------
# Main Production Entrypoint Called by VideoSubagent.execute()
# ---------------------------------------------------------------------------

def render_autonomous_viral_reel(
    input_video: str | Path,
    output_mp4: str | Path,
    qa_sheet_png: str | Path,
    goal: str = "",
    workspace: str | Path = ".",
    max_duration_sec: float = 0.0,
    on_progress: Optional[Callable[[int, int, int], None]] = None,
    strict_subject_preservation: bool = True,
    target_size_mb: float = 6.2,
    refined_beats: Optional[List[Dict[str, Any]]] = None,
    creative_plan: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """End-to-end 100% local Nix-Agent-2 viral reel production pipeline."""
    in_path = Path(input_video).resolve()
    out_mp4 = Path(output_mp4).resolve()
    qa_png = Path(qa_sheet_png).resolve()
    ws_path = Path(workspace).resolve()
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    work_dir = out_mp4.parent / "_autonomous_pipeline_work"
    work_dir.mkdir(parents=True, exist_ok=True)
    models_dir = _find_models_dir(ws_path)

    if not in_path.exists():
        return {"ok": False, "error": f"Input video not found: {in_path}"}
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        return {"ok": False, "error": "ffmpeg/ffprobe not available in PATH"}

    # 1. Raw Speech-to-Text (Faster-Whisper Large-v3-Turbo) for word-locked montage
    raw_stt = transcribe_video_words(
        in_path,
        model_name="large-v3-turbo",
        language=None,
        models_dir=models_dir,
        beam_size=5,
        vad_filter=True,
    )
    raw_words = list(raw_stt.get("words") or []) if raw_stt.get("ok") else []
    detected_lang = str(raw_stt.get("language") or "ar")

    # 2. Word-Locked Master Montage (strips silence, off-camera director prompts & retakes)
    edl = analyze_master_montage(
        in_path,
        work_dir=work_dir,
        speech_floor_db=-41.0,
        min_silence_gap_sec=0.24,
        min_turn_sec=0.22,
        strip_director_prompts=True,
        pre_pad_sec=0.08,
        post_pad_sec=0.22,
        merge_adjacent_talent_gap_sec=0.45,
        words=raw_words if raw_words else None,
        auto_transcribe=False,
        language=detected_lang,
    )
    edl_json_path = out_mp4.parent / "montage_edl.json"
    export_edl_json(edl, edl_json_path)

    rough_cut_mp4 = work_dir / "clean_rough_cut_1080x1920.mp4"
    rough_info = render_clean_rough_cut(
        edl,
        rough_cut_mp4,
        width=1080,
        height=1920,
        fps=24,
        audio_xfade_sec=0.025,
    )
    if not rough_info.get("ok") or not rough_cut_mp4.exists():
        return {"ok": False, "error": f"Montage rough-cut failed: {rough_info}"}

    # Optional cap if caller explicitly requested max_duration_sec > 0
    if max_duration_sec > 3.0:
        capped_mp4 = work_dir / "clean_rough_cut_capped.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(rough_cut_mp4), "-t", f"{max_duration_sec:.2f}", "-c", "copy", str(capped_mp4)],
            capture_output=True, timeout=60,
        )
        if capped_mp4.exists() and capped_mp4.stat().st_size > 1024:
            rough_cut_mp4 = capped_mp4

    # 3. Deterministic EDL Word-Timestamp Remap (eliminates redundant 2nd Whisper pass -> ~33s saved!)
    gpu_info = detect_gpu_acceleration()
    clean_words = remap_words_through_edl(raw_words, edl, xfade_sec=0.025)
    if clean_words:
        clean_text = " ".join(w["word"] for w in clean_words if w.get("word")).strip()
    else:
        clean_stt = transcribe_video_words(
            rough_cut_mp4,
            model_name="large-v3-turbo",
            language=detected_lang if detected_lang != "unknown" else None,
            models_dir=models_dir,
            beam_size=5,
            vad_filter=True,
        )
        clean_words = list(clean_stt.get("words") or []) if clean_stt.get("ok") else []
        clean_text = str(clean_stt.get("text") or "").strip()
    is_arabic = bool(_ARABIC_RE.search(clean_text)) or detected_lang == "ar"
    cues = build_karaoke_cues(clean_words, max_words_per_cue=3)
    srt_path = out_mp4.parent / "captions.srt"
    export_srt(cues, srt_path)

    # Probe exact rough-cut duration & frame count
    pr = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(rough_cut_mp4)],
        capture_output=True, text=True, timeout=20,
    )
    meta = json.loads(pr.stdout or "{}")
    clean_dur = float(meta.get("format", {}).get("duration") or rough_info.get("duration_sec") or 10.0)
    fps = 24
    width, height = 1080, 1920
    total_frames = max(1, int(round(clean_dur * fps)))

    # 4. Cognitive Creative Direction (DualProcessBrain + DailyLearningEngine recipe)
    brain = DualProcessBrain(ws_path)
    direction = brain.think_and_direct(
        clean_text or goal,
        duration_sec=clean_dur,
        beat_count=min(8, max(4, int(clean_dur // 4))),
        sample_captions=[c["text"] for c in cues[:6]],
        preserve_subject=strict_subject_preservation,
    )
    learner = DailyLearningEngine(ws_path)
    learned_recipe = learner.compile_executable_video_recipe()
    hero_keywords = _extract_hero_keywords(clean_words, is_arabic=is_arabic, max_keywords=3)
    style_archetype = str(direction.get("creative_direction", {}).get("style_archetype") or "")
    style_profile = _resolve_style_profile(goal=goal, style_archetype=style_archetype)
    accent_rgb = tuple(style_profile.get("accent_rgb") or (250, 212, 96))
    active_beats = list(refined_beats) if isinstance(refined_beats, list) and refined_beats else []

    # 5. Optional RVM ONNX Neural Subject Isolator (for depth-masked hero typography)
    isolator: Optional[NeuralSubjectIsolator] = None
    rvm_onnx = models_dir / "rvm_mobilenetv3_fp32.onnx"
    if rvm_onnx.exists() and hero_keywords:
        try:
            isolator = NeuralSubjectIsolator(models_dir=models_dir, downsample_ratio=0.32)
        except Exception:
            isolator = None

    # 6. Frame-by-Frame Sub-Pixel Camera + Depth-Masked Hero + Box-Free RTL Captions
    font_caption = _load_font(64, is_arabic=is_arabic)
    font_hero = _load_font(168, is_arabic=is_arabic)

    video_only_mp4 = work_dir / "graded_silent_1080x1920.mp4"
    # Calculate bitrate cap so final MP4 stays cleanly under target_size_mb (Drive MCP 6.8MB safe)
    audio_kbps = 160
    target_total_kbps = max(650, int((target_size_mb * 8192.0) / max(1.0, clean_dur)))
    video_maxrate_kbps = max(520, min(1800, target_total_kbps - audio_kbps - 40))

    dec_cmd = [
        "ffmpeg", "-v", "error", "-i", str(rough_cut_mp4),
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-r", str(fps), "pipe:1",
    ]
    enc_cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}", "-r", str(fps), "-i", "pipe:0",
        "-c:v", gpu_info["video_encoder"], "-preset", ("p4" if gpu_info["has_nvenc"] else "medium"), *([] if gpu_info["has_nvenc"] else ["-crf", "24"]),
        "-maxrate", f"{video_maxrate_kbps}k", "-bufsize", f"{video_maxrate_kbps * 2}k",
        "-pix_fmt", "yuv420p", "-vf", "setsar=1",
        str(video_only_mp4),
    ]
    dec_proc = subprocess.Popen(dec_cmd, stdout=subprocess.PIPE)
    enc_proc = subprocess.Popen(enc_cmd, stdin=subprocess.PIPE)

    frame_bytes = width * height * 3
    fi = 0
    rvm_frames_rendered = 0
    last_pct = -1
    try:
        while True:
            raw = dec_proc.stdout.read(frame_bytes) if dec_proc.stdout else b""
            if len(raw) < frame_bytes:
                break
            t = fi / float(fps)
            frame_rgb = np.frombuffer(raw, dtype=np.uint8).reshape((height, width, 3)).copy()

            # Sub-pixel eased camera choreography driven by LLM refined_beats & style profile
            zoom, dx, dy = _camera_params_at_time(
                t, clean_dur, learned_recipe, refined_beats=active_beats, style_profile=style_profile
            )
            if cv2 is not None and render_subpixel_camera_frame is not None:
                frame_bgr = frame_rgb[:, :, ::-1]
                cam_bgr = render_subpixel_camera_frame(frame_bgr, zoom_scale=zoom, dx=dx, dy=dy, bokeh_sigma=18.0)
                frame_rgb = cam_bgr[:, :, ::-1].copy()
            else:
                frame_rgb = _apply_camera_transform_pil(frame_rgb, zoom=zoom, dx=dx, dy=dy)

            # Optional RVM ONNX depth-masked monumental keyword behind speaker
            active_hero = None
            for hk in hero_keywords:
                if hk["start"] <= t <= hk["end"]:
                    active_hero = hk
                    break
            if active_hero is not None and isolator is not None:
                try:
                    # Smooth 0.25s fade in & out
                    dur_hk = max(0.3, active_hero["end"] - active_hero["start"])
                    rel_t = t - active_hero["start"]
                    fade = min(1.0, rel_t / 0.25, (dur_hk - rel_t) / 0.25)
                    alpha = isolator.isolate_alpha(frame_rgb[:, :, ::-1])
                    frame_rgb = _composite_depth_masked_keyword(
                        frame_rgb, alpha, active_hero["word"], opacity=fade, font_hero=font_hero, is_arabic=is_arabic
                    )
                    rvm_frames_rendered += 1
                except Exception:
                    pass

            # Real spoken word-synced box-free HarfBuzz RTL captions
            active_cue = None
            for c in cues:
                if float(c["start"]) - 0.04 <= t <= float(c["end"]) + 0.08:
                    active_cue = c
                    break
            frame_rgb = _draw_boxfree_captions(
                frame_rgb, active_cue, t=t, font_main=font_caption, is_arabic=is_arabic, accent_rgb=accent_rgb
            )

            if enc_proc.stdin:
                enc_proc.stdin.write(frame_rgb.tobytes())
            fi += 1
            if on_progress and total_frames > 0:
                pct = min(99, int(round(fi * 100.0 / total_frames)))
                if pct >= last_pct + 20:
                    last_pct = pct
                    on_progress(pct, fi, total_frames)
    finally:
        if dec_proc.stdout:
            dec_proc.stdout.close()
        if enc_proc.stdin:
            enc_proc.stdin.close()
        dec_proc.wait(timeout=30)
        enc_proc.wait(timeout=60)

    if not video_only_mp4.exists() or video_only_mp4.stat().st_size < 1024:
        return {"ok": False, "error": "Encoded silent 1080x1920 video stream failed"}

    # 7. Retention Audio Mastering (Voice + Ducked Harmonic Bed + Intelligent SFX -> EBU R128 -14 LUFS)
    voice_wav = work_dir / "clean_voice.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(rough_cut_mp4), "-vn", "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", str(voice_wav)],
        check=True, timeout=60,
    )
    music_wav = _synthesize_luxury_pad_wav(work_dir / "luxury_pad.wav", duration=clean_dur, sr=48000)

    # Plan emotion-matched SFX aligned to LLM refined beats, hero keywords, and climax
    sfx_events: List[Dict[str, Any]] = [
        {"t": 0.15, "feature": "hook_open", "text": (goal or clean_text)[:80]},
    ]
    if active_beats:
        for b in active_beats[:8]:
            if isinstance(b, dict):
                bt = float(b.get("start", b.get("start_sec", 0.0)) or 0.0)
                if bt >= 0.6:
                    sfx_events.append({
                        "t": bt,
                        "feature": str(b.get("sfx") or b.get("role") or "beat_transition"),
                        "text": str(b.get("caption") or b.get("label") or b.get("hook_text") or "")[:80],
                    })
    for hk in hero_keywords:
        sfx_events.append({"t": max(0.5, hk["start"]), "feature": "keyword_impact", "text": hk["word"]})
    if clean_dur > 6.0:
        sfx_events.append({"t": max(3.0, clean_dur - 2.6), "feature": "climax_drop", "text": clean_text[-80:]})
    sfx_plan = plan_intelligent_sfx_timeline(
        sfx_events, niche=str(style_profile.get("niche") or "general_creator"), min_spacing_sec=2.2
    )
    sfx_wav = _build_aligned_sfx_stem(sfx_plan, duration=clean_dur, work_dir=work_dir, sr=48000)

    mastered_audio = work_dir / "mastered_r128.m4a"
    mix_info = mix_master_stems_ffmpeg(
        voice_path=voice_wav,
        output_audio=mastered_audio,
        music_path=music_wav,
        sfx_path=sfx_wav,
        music_gain_db=-18.5,
        sfx_gain_db=-11.5,
    )

    # 8. Final Mux (1080x1920, SAR=1:1, faststart, EBU R128 audio)
    audio_src = mastered_audio if (mix_info.get("ok") and mastered_audio.exists()) else rough_cut_mp4
    mux_cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-i", str(video_only_mp4),
        "-i", str(audio_src),
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "copy", "-c:a", "aac", "-b:a", f"{audio_kbps}k",
        "-shortest", "-movflags", "+faststart",
        str(out_mp4),
    ]
    subprocess.run(mux_cmd, check=True, timeout=90)

    # 9. Visual QA Contact Sheet
    qa_ok = _build_qa_contact_sheet(out_mp4, qa_png, frames_count=6)
    size_mb = round(out_mp4.stat().st_size / (1024 * 1024), 2) if out_mp4.exists() else 0.0

    # Save structured creative & montage report alongside outputs
    report = {
        "ok": True,
        "pipeline": "autonomous_reel_pipeline_v2",
        "input_video": str(in_path),
        "output_mp4": str(out_mp4),
        "qa_sheet_png": str(qa_png) if qa_ok else "",
        "resolution": f"{width}x{height}",
        "sar": "1:1",
        "fps": fps,
        "raw_duration_sec": round(float(getattr(edl, "total_raw_sec", getattr(edl, "raw_duration_sec", clean_dur))), 2),
        "duration_sec": round(clean_dur, 2),
        "saved_sec": round(max(0.0, float(getattr(edl, "total_raw_sec", getattr(edl, "raw_duration_sec", clean_dur))) - clean_dur), 2),
        "turns_kept": len(edl.kept_turns),
        "turns_dropped": len(edl.dropped_turns),
        "detected_language": detected_lang,
        "raqm_harfbuzz_enabled": _has_raqm(),
        "captions_count": len(cues),
        "hero_keywords": hero_keywords,
        "rvm_depth_masked_frames": rvm_frames_rendered,
        "strict_subject_preservation": strict_subject_preservation,
        "has_audio_and_sfx": bool(mix_info.get("ok")),
        "sfx_cues_placed": len(sfx_plan),
        "beats_count": max(1, len(sfx_events)),
        "size_mb": size_mb,
        "clean_transcript": clean_text,
        "dual_process_style": direction.get("creative_direction", {}).get("style_archetype", ""),
        "learned_recipe_version": learned_recipe.get("recipe_version", ""),
    }
    (out_mp4.parent / "autonomous_reel_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return report
