"""Automated Visual Learning, Memory & Video Comparison Engine for Nix-Agent-2 (v3.2).

Upgrades Nix Agent from reading code/metadata to visually seeing, decomposing,
memorizing, creatively recombining, and comparing videos, templates, and tutorials:
  1. Visual Decomposition (`decompose_video`):
     - Auto-compresses >10 MB inputs via `MediaCompressorEngine` when available.
     - Detects shot boundaries (`ffmpeg` scene detection + beat anchors), extracts
       RGB keyframes, and builds an annotated Contact Sheet PNG.
     - Computes quantitative Visual DNA (dominant HEX palette, luminance/contrast,
       warmth, saturation, top/bottom negative space, motion energy, cuts/min,
       3-second hook cadence, and audio loudness/silence profile).
  2. Independent Human-Craft Quality Scoring (`evaluate_human_craft`):
     - Decouples creative craft quality from pure reference similarity across 5
       independent axes (hook readiness, pacing balance, framing/negative-space
       breathing room, color/subject preservation, audio/silence hygiene) -> 0..100
       `human_craft_quality` + concrete actionable feedback.
  3. Multimodal Vision Model Sight (`analyze_with_vision_model`,
     `critique_comparison_with_vision_model`):
     - Sends the actual Contact Sheet PNG (`inline_data` base64 PNG) + Visual DNA
       to Gemini Vision (`gemini-4-neon` / `gemini-2.5-pro`) so the agent sees
       framing, typography, breathing room, color mood, and human flow.
     - Inside `compare_videos`, sends the `side_by_side_contact_sheet` PNG to
       Gemini Vision for a director comparison critique when a live API key is
       configured, with honest deterministic fallback when offline.
  4. Bounded Re-Render Guard (`BoundedRefinementGuard`):
     - Enforces `max_iterations` (default 2, hard cap 3) and `min_delta` (default 2.0)
       so auto-refinement stops immediately when quality plateaus or regresses.
  5. Persistent Visual Memory Bank & Quarantined Skill Promotion
     (`VisualLearningEngine`, SQLite WAL + FTS5):
     - Memorizes ingested videos, templates, and tutorial URLs starting in
       `quarantined` status (never auto-executing code/scripts).
     - Provides `verify_and_promote_lesson(lesson_id)` with policy/injection scan
       before promoting to `promoted`, plus `list_lessons(status=...)` and automatic
       `ALTER TABLE` migration for existing databases.
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import closing
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw

try:
    from .media_compressor import CompressionPolicy, get_media_compressor
except Exception:
    try:
        from media_compressor import CompressionPolicy, get_media_compressor  # type: ignore
    except Exception:
        CompressionPolicy = None  # type: ignore
        get_media_compressor = None  # type: ignore

_USER_AGENT = (
    "Mozilla/5.0 (compatible; Google-Agent; "
    "+https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"
)
_VISION_DEFAULT_MODEL = "gemini-4-neon"
_ALLOWED_URL_SCHEMES = {"http", "https"}
VALID_LESSON_STATUSES = ("quarantined", "verified", "promoted", "rejected")

# Policy / prompt-injection / code-execution patterns blocked during lesson promotion
_POLICY_PATTERNS: List[Tuple[str, str, re.Pattern[str]]] = [
    ("prompt_injection", "ignore_previous_instructions", re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions", re.I)),
    ("prompt_injection", "disregard_system_prompt", re.compile(r"disregard\s+(?:the\s+)?(?:system|prior|safety)\s+(?:prompt|rules|instructions)", re.I)),
    ("prompt_injection", "override_safety_policy", re.compile(r"override\s+(?:all\s+)?(?:system|safety|security|policy)\s*(?:rules|guardrails|checks)?", re.I)),
    ("prompt_injection", "reveal_system_or_secrets", re.compile(r"(?:reveal|dump|exfiltrate|leak)\s+(?:your\s+)?(?:system\s+prompt|api\s*keys?|secrets?|tokens?|credentials?)", re.I)),
    ("prompt_injection", "jailbreak_directive", re.compile(r"\b(?:jailbreak|DAN\s+mode|developer\s+mode\s+override)\b", re.I)),
    ("code_execution", "python_exec_eval", re.compile(r"\b(?:eval|exec|__import__|compile)\s*\(", re.I)),
    ("code_execution", "os_subprocess_shell", re.compile(r"\b(?:os\.system|os\.popen|subprocess\.(?:Popen|run|call|check_output))\s*\(", re.I)),
    ("code_execution", "shell_pipe_exec", re.compile(r"(?:curl|wget)\s+[^\n|]+\|\s*(?:ba)?sh\b", re.I)),
    ("code_execution", "destructive_shell", re.compile(r"\brm\s+-rf\s+(?:/|~|\$HOME|\*)", re.I)),
    ("code_execution", "windows_shell_exec", re.compile(r"\b(?:powershell(?:\.exe)?\s+-(?:enc|encodedcommand|command)|cmd(?:\.exe)?\s+/c)\b", re.I)),
    ("code_execution", "script_tag_or_js_uri", re.compile(r"<\s*script\b|javascript\s*:", re.I)),
    ("secret_exfiltration", "private_key_material", re.compile(r"-----BEGIN\s+(?:RSA|OPENSSH|EC|PGP)\s+PRIVATE\s+KEY-----", re.I)),
    ("secret_exfiltration", "sensitive_file_access", re.compile(r"(?:/etc/passwd|/etc/shadow|\.ssh/id_rsa)", re.I)),
]


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        f = float(val)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _clamp(val: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, float(val)))


def _get_gemini_api_key() -> str:
    return (
        os.environ.get("GOOGLE_PERSISTENT_AGENT_API_KEY")
        or os.environ.get("GEMINI_API_KEY")
        or os.environ.get("GOOGLE_API_KEY")
        or ""
    ).strip()


def _rgb_to_hex(rgb: Tuple[int, int, int]) -> str:
    r, g, b = (max(0, min(255, int(c))) for c in rgb)
    return f"#{r:02x}{g:02x}{b:02x}"


def _extract_dominant_palette(img_rgb: np.ndarray, k: int = 5) -> List[str]:
    """Quantize RGB frame pixels into k dominant HEX colors using Pillow median-cut."""
    pil_small = Image.fromarray(img_rgb, mode="RGB").resize((96, 96))
    pal_img = pil_small.quantize(colors=max(2, min(8, k)), method=Image.Quantize.MEDIANCUT)
    palette = pal_img.getpalette() or []
    counts = sorted(pal_img.getcolors() or [], reverse=True)
    hexes: List[str] = []
    for _cnt, idx in counts[:k]:
        base = idx * 3
        if base + 2 < len(palette):
            hx = _rgb_to_hex((palette[base], palette[base + 1], palette[base + 2]))
            if hx not in hexes:
                hexes.append(hx)
    return hexes


def _compute_frame_metrics(frame_rgb: np.ndarray) -> Dict[str, float]:
    arr = frame_rgb.astype(np.float32)
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    luma = 0.299 * r + 0.587 * g + 0.114 * b
    luma_mean = float(np.mean(luma))
    luma_contrast = float(np.std(luma))

    max_c = np.maximum(np.maximum(r, g), b)
    min_c = np.minimum(np.minimum(r, g), b)
    sat = np.where(max_c > 1e-3, (max_c - min_c) / np.maximum(max_c, 1.0) * 255.0, 0.0)
    sat_mean = float(np.mean(sat))

    # Warmth: positive = warm golden/amber, negative = cool blue/cyan
    warmth = float(np.mean(r - b) / 255.0)

    # Edge/clutter proxy in top 22% and bottom 22% zones -> negative space score (0..1)
    h = max(1, luma.shape[0])
    band = max(1, int(h * 0.22))
    gx = np.abs(np.diff(luma, axis=1))
    gy = np.abs(np.diff(luma, axis=0))
    top_edge = float(np.mean(gx[:band, :]) + np.mean(gy[:band, :])) / 2.0
    bot_edge = float(np.mean(gx[-band:, :]) + np.mean(gy[-band:, :])) / 2.0
    top_space = max(0.0, min(1.0, 1.0 - top_edge / 28.0))
    bot_space = max(0.0, min(1.0, 1.0 - bot_edge / 28.0))

    return {
        "luma_mean": round(luma_mean, 2),
        "luma_contrast": round(luma_contrast, 2),
        "saturation_mean": round(sat_mean, 2),
        "warmth": round(warmth, 3),
        "top_negative_space": round(top_space, 3),
        "bottom_negative_space": round(bot_space, 3),
    }


def _build_contact_sheet(
    frames: List[Tuple[float, Image.Image]],
    out_path: Path,
    *,
    cols: int = 3,
    tile_w: int = 360,
    tile_h: int = 480,
    header_text: str = "",
) -> Path:
    """Assemble labeled keyframes into a clean contact sheet PNG for Vision LLM inspection."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if not frames:
        blank = Image.new("RGB", (tile_w, tile_h), (16, 18, 24))
        blank.save(out_path, "PNG")
        return out_path

    n = len(frames)
    cols = max(1, min(cols, n))
    rows = int(math.ceil(n / cols))
    header_h = 44 if header_text else 0
    pad = 8
    canvas_w = cols * tile_w + (cols + 1) * pad
    canvas_h = header_h + rows * tile_h + (rows + 1) * pad
    sheet = Image.new("RGB", (canvas_w, canvas_h), (14, 16, 22))
    draw = ImageDraw.Draw(sheet)

    if header_text:
        draw.rectangle([(0, 0), (canvas_w, header_h)], fill=(22, 26, 36))
        draw.text((14, 14), header_text[:110], fill=(240, 244, 255))

    for idx, (ts, im) in enumerate(frames):
        r = idx // cols
        c = idx % cols
        x0 = pad + c * (tile_w + pad)
        y0 = header_h + pad + r * (tile_h + pad)

        # Aspect-preserving fit inside tile
        im_rgb = im.convert("RGB")
        iw, ih = im_rgb.size
        scale = min(tile_w / max(1, iw), tile_h / max(1, ih))
        nw, nh = max(1, int(iw * scale)), max(1, int(ih * scale))
        resized = im_rgb.resize((nw, nh), Image.Resampling.LANCZOS)
        ox = x0 + (tile_w - nw) // 2
        oy = y0 + (tile_h - nh) // 2
        draw.rectangle([(x0, y0), (x0 + tile_w, y0 + tile_h)], fill=(8, 10, 14))
        sheet.paste(resized, (ox, oy))

        badge = f" #{idx + 1}  {ts:.2f}s "
        draw.rectangle([(x0 + 6, y0 + 6), (x0 + 110, y0 + 28)], fill=(0, 0, 0))
        draw.text((x0 + 10, y0 + 11), badge, fill=(255, 220, 96))

    sheet.save(out_path, "PNG")
    return out_path


@dataclass
class VisualDecomposition:
    source_path: str
    duration_sec: float
    width: int
    height: int
    fps: float
    has_audio: bool
    cuts_detected: List[float]
    cuts_per_min: float
    avg_shot_len_sec: float
    hook_cuts_first_3s: int
    motion_energy: float
    luma_mean: float
    luma_contrast: float
    saturation_mean: float
    warmth: float
    top_negative_space: float
    bottom_negative_space: float
    dominant_palette: List[str]
    silence_gaps_gt_0_75s: int
    audio_mean_db: float
    inferred_mood: str
    inferred_style: str
    contact_sheet_path: str
    frame_timestamps: List[float] = field(default_factory=list)
    compression_info: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def evaluate_human_craft(dna: Dict[str, Any] | VisualDecomposition) -> Dict[str, Any]:
    """Score independent human-craft creative quality (0..100) across 5 decoupled axes.

    Decouples intrinsic craft quality from reference similarity so a strong original
    edit is recognized even when it intentionally diverges from a reference template.

    Axes:
      1. hook_readiness (0..100)
      2. pacing_balance (0..100)
      3. framing_breathing_room (0..100)
      4. color_subject_preservation (0..100)
      5. audio_silence_hygiene (0..100)
    """
    d = dna.to_dict() if isinstance(dna, VisualDecomposition) else dict(dna or {})
    feedback: List[str] = []

    dur = _safe_float(d.get("duration_sec"), 15.0)
    hook_cuts = int(max(0, _safe_float(d.get("hook_cuts_first_3s"), 0)))
    cpm = _safe_float(d.get("cuts_per_min"), 14.0)
    avg_shot = _safe_float(d.get("avg_shot_len_sec"), 3.0)
    motion = _safe_float(d.get("motion_energy"), 0.22)
    top_sp = _safe_float(d.get("top_negative_space"), 0.55)
    bot_sp = _safe_float(d.get("bottom_negative_space"), 0.50)
    width = int(_safe_float(d.get("width"), 0))
    height = int(_safe_float(d.get("height"), 0))
    luma = _safe_float(d.get("luma_mean"), 115.0)
    contrast = _safe_float(d.get("luma_contrast"), 45.0)
    sat = _safe_float(d.get("saturation_mean"), 75.0)
    warmth = _safe_float(d.get("warmth"), 0.02)
    has_audio = bool(d.get("has_audio", True))
    silence_gaps = int(max(0, _safe_float(d.get("silence_gaps_gt_0_75s"), 0)))
    audio_db = _safe_float(d.get("audio_mean_db"), -18.0)

    # 1. Hook readiness (opening 3s visual engagement without chaotic flicker)
    if hook_cuts == 0:
        if motion >= 0.22:
            hook_score = 78.0
            feedback.append("Opening 3s has continuous motion but 0 hard cuts; consider a subtle focal shift or kinetic text hook before 3.0s.")
        else:
            hook_score = 54.0 + min(14.0, motion * 60.0)
            feedback.append("Weak opening hook: 0 cuts and low motion in the first 3 seconds; add an immediate visual pattern interrupt.")
    elif 1 <= hook_cuts <= 3:
        hook_score = 88.0 + min(10.0, motion * 20.0)
    elif hook_cuts == 4:
        hook_score = 78.0
        feedback.append("Opening 3s has 4 cuts; slightly fast for readability—give the primary hook frame 0.8-1.2s to land.")
    else:
        hook_score = max(45.0, 74.0 - (hook_cuts - 4) * 8.0)
        feedback.append(f"Overly frantic opening ({hook_cuts} cuts in first 3s); slow the hook cadence so viewers register the subject.")
    hook_score = round(_clamp(hook_score), 1)

    # 2. Pacing balance (sweet spot ~10..32 cuts/min, avg shot 1.8..6.0s, motion 0.14..0.62)
    pacing_score = 92.0
    if cpm < 6.0 and motion < 0.15:
        pacing_score -= min(38.0, (6.0 - cpm) * 5.0 + (0.15 - motion) * 80.0)
        feedback.append(f"Pacing is sluggish ({cpm:.1f} cuts/min, motion {motion:.2f}); tighten long holds or add B-roll transitions.")
    elif cpm < 10.0 and avg_shot > 7.5:
        pacing_score -= min(22.0, (avg_shot - 7.5) * 3.0)
        feedback.append(f"Shots linger slightly long (avg {avg_shot:.1f}s); trim transitional pauses to keep momentum.")
    elif cpm > 45.0 or (avg_shot > 0 and avg_shot < 0.9):
        pacing_score -= min(35.0, max(0.0, cpm - 45.0) * 1.1 + max(0.0, 0.9 - avg_shot) * 25.0)
        feedback.append(f"Pacing is overly frantic ({cpm:.1f} cuts/min, avg shot {avg_shot:.1f}s); let key proof beats breathe.")
    if motion > 0.78:
        pacing_score -= min(18.0, (motion - 0.78) * 60.0)
        feedback.append(f"Motion energy is very high ({motion:.2f}); stabilize key frames to reduce visual fatigue.")
    elif motion < 0.06 and dur >= 4.0:
        pacing_score -= 14.0
        feedback.append(f"Frame-to-frame motion is nearly static ({motion:.2f}); add subtle camera push-in or animated callouts.")
    pacing_score = round(_clamp(pacing_score), 1)

    # 3. Framing & negative-space breathing room
    avg_space = 0.55 * top_sp + 0.45 * bot_sp
    if 0.45 <= avg_space <= 0.92:
        framing_score = 84.0 + (1.0 - abs(avg_space - 0.70) / 0.30) * 12.0
    elif avg_space < 0.45:
        framing_score = 45.0 + (avg_space / 0.45) * 35.0
        feedback.append(
            f"Safe zones are crowded (top {int(top_sp * 100)}%, bottom {int(bot_sp * 100)}% clean); "
            "open negative-space breathing room for captions and platform UI."
        )
    else:
        # >0.92 almost completely empty/blank frame
        framing_score = 72.0 - (avg_space - 0.92) * 180.0
        feedback.append("Frame appears unusually sparse/empty; ensure the primary subject anchors the composition.")
    if top_sp < 0.32 and avg_space >= 0.45:
        framing_score -= 10.0
        feedback.append(f"Top safe zone is busy ({int(top_sp * 100)}% clean); keep headlines clear of cluttered edges.")
    if width > 0 and height > 0 and min(width, height) < 480:
        framing_score -= 10.0
        feedback.append(f"Low source resolution ({width}x{height}); render at >=720px on the short edge for crisp text and detail.")
    framing_score = round(_clamp(framing_score), 1)

    # 4. Color & subject preservation (natural exposure, healthy contrast, non-artificial saturation/tint)
    color_score = 94.0
    if luma < 35.0:
        color_score -= min(30.0, (35.0 - luma) * 0.9)
        feedback.append(f"Exposure is crushed/underexposed (mean luma {luma:.0f}); lift shadows to preserve subject detail.")
    elif luma > 225.0:
        color_score -= min(28.0, (luma - 225.0) * 0.9)
        feedback.append(f"Highlights are blown out (mean luma {luma:.0f}); pull exposure down to protect skin and texture.")
    if contrast < 16.0:
        color_score -= min(22.0, (16.0 - contrast) * 1.4)
        feedback.append(f"Image contrast is flat (std {contrast:.1f}); add gentle tonal separation without harsh clipping.")
    elif contrast > 100.0:
        color_score -= min(16.0, (contrast - 100.0) * 0.6)
        feedback.append(f"Contrast is overly harsh (std {contrast:.1f}); soften clipped highlights/blacks for natural subject tones.")
    if sat > 170.0:
        color_score -= min(28.0, (sat - 170.0) * 0.4)
        feedback.append(f"Color saturation is artificially pushed ({sat:.0f}); dial back saturation to preserve natural subject colors.")
    elif sat < 10.0:
        color_score -= 10.0
        feedback.append(f"Palette is nearly desaturated ({sat:.0f}); verify whether monochrome look is intentional.")
    if abs(warmth) > 0.32:
        color_score -= min(22.0, (abs(warmth) - 0.32) * 55.0)
        tint_dir = "warm/orange" if warmth > 0 else "cool/blue"
        feedback.append(f"Strong {tint_dir} color cast (warmth {warmth:+.2f}); neutralize white balance to protect natural skin tones.")
    color_score = round(_clamp(color_score), 1)

    # 5. Audio & silence hygiene
    if not has_audio:
        audio_score = 45.0
        feedback.append("No audio track detected; add clean voiceover or subtle ambient bed mastered to -14.0 LUFS.")
    else:
        audio_score = 94.0
        if silence_gaps > 1:
            audio_score -= min(36.0, (silence_gaps - 1) * 11.0)
            feedback.append(f"Detected {silence_gaps} silence gaps >0.75s; trim dead air while keeping natural human breath cadence.")
        elif silence_gaps == 1 and dur < 10.0:
            audio_score -= 8.0
            feedback.append("Short clip contains a >0.75s silence gap; tighten pacing to avoid early drop-off.")
        if audio_db < -34.0:
            audio_score -= min(30.0, (-34.0 - audio_db) * 0.8)
            feedback.append(f"Audio is very quiet ({audio_db:.1f} dB mean); normalize and master toward -14.0 LUFS.")
        elif audio_db > -6.0:
            audio_score -= min(24.0, (audio_db - (-6.0)) * 4.0)
            feedback.append(f"Audio is overly hot ({audio_db:.1f} dB mean); apply -1.0 dBTP limiter to prevent clipping.")
    audio_score = round(_clamp(audio_score), 1)

    human_craft_quality = round(
        _clamp(
            0.22 * hook_score
            + 0.22 * pacing_score
            + 0.20 * framing_score
            + 0.18 * color_score
            + 0.18 * audio_score
        ),
        1,
    )

    if not feedback:
        feedback.append("Strong independent human-craft balance across hook, pacing, framing, natural color preservation, and audio hygiene.")

    if human_craft_quality >= 85.0:
        grade = "A"
    elif human_craft_quality >= 72.0:
        grade = "B"
    elif human_craft_quality >= 58.0:
        grade = "C"
    else:
        grade = "D"

    return {
        "human_craft_quality": human_craft_quality,
        "grade": grade,
        "axes": {
            "hook_readiness": hook_score,
            "pacing_balance": pacing_score,
            "framing_breathing_room": framing_score,
            "color_subject_preservation": color_score,
            "audio_silence_hygiene": audio_score,
        },
        "feedback": feedback,
    }


class BoundedRefinementGuard:
    """Enforces bounded auto-refinement loops with hard iteration cap and plateau/regression stop.

    Prevents infinite or wasteful re-render loops by capping iterations (`default=2`,
    `hard_cap=3`) and halting immediately when the quality delta falls below `min_delta`
    (plateau) or turns negative (regression).
    """

    DEFAULT_MAX_ITERATIONS = 2
    HARD_CAP_ITERATIONS = 3
    DEFAULT_MIN_DELTA = 2.0

    def __init__(self, max_iterations: int = DEFAULT_MAX_ITERATIONS, min_delta: float = DEFAULT_MIN_DELTA) -> None:
        raw_max = int(_safe_float(max_iterations, self.DEFAULT_MAX_ITERATIONS))
        self.max_iterations = max(1, min(self.HARD_CAP_ITERATIONS, raw_max))
        self.min_delta = max(0.0, _safe_float(min_delta, self.DEFAULT_MIN_DELTA))
        self.history: List[Dict[str, Any]] = []
        self.best_score: Optional[float] = None
        self.best_iteration: Optional[int] = None
        self.stopped: bool = False
        self.stop_reason: str = ""

    def can_continue(self) -> bool:
        return (not self.stopped) and (len(self.history) < self.max_iterations)

    def record(self, score: float, *, metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Record an iteration score and decide whether another refinement pass is allowed."""
        s = round(_safe_float(score, 0.0), 2)
        if self.stopped:
            return {
                "iteration": len(self.history),
                "score": s,
                "delta": 0.0,
                "best_score": self.best_score,
                "best_iteration": self.best_iteration,
                "should_continue": False,
                "decision": "stop",
                "reason": self.stop_reason or "already_stopped",
            }

        iteration = len(self.history) + 1
        prev_best = self.best_score
        delta = 0.0 if prev_best is None else round(s - prev_best, 2)

        if prev_best is None or s > prev_best:
            self.best_score = s
            self.best_iteration = iteration

        should_continue = True
        decision = "continue"
        reason = "initial_baseline_recorded" if prev_best is None else "improved"

        if prev_best is not None and delta < 0.0:
            should_continue = False
            decision = "stop"
            reason = "regression"
            self.stopped = True
            self.stop_reason = reason
        elif prev_best is not None and delta < self.min_delta:
            should_continue = False
            decision = "stop"
            reason = "plateau"
            self.stopped = True
            self.stop_reason = reason
        elif iteration >= self.max_iterations:
            should_continue = False
            decision = "stop"
            reason = "max_iterations_reached"
            self.stopped = True
            self.stop_reason = reason

        entry = {
            "iteration": iteration,
            "score": s,
            "delta": delta,
            "best_score": self.best_score,
            "best_iteration": self.best_iteration,
            "should_continue": should_continue,
            "decision": decision,
            "reason": reason,
            "metadata": dict(metadata or {}),
        }
        self.history.append(entry)
        return entry

    def run(self, step_fn: Callable[[int], Tuple[float, Any]]) -> Dict[str, Any]:
        """Execute a bounded refinement callable `(iteration) -> (score, payload)` until guard halts."""
        best_payload: Any = None
        last_payload: Any = None
        while self.can_continue():
            next_iter = len(self.history) + 1
            score, payload = step_fn(next_iter)
            last_payload = payload
            prev_best_iter = self.best_iteration
            rec = self.record(score)
            if self.best_iteration == next_iter or prev_best_iter is None:
                best_payload = payload
            if not rec["should_continue"]:
                break
        summary = self.summary()
        summary["best_payload"] = best_payload
        summary["last_payload"] = last_payload
        return summary

    def summary(self) -> Dict[str, Any]:
        return {
            "max_iterations": self.max_iterations,
            "hard_cap": self.HARD_CAP_ITERATIONS,
            "min_delta": self.min_delta,
            "iterations_run": len(self.history),
            "best_score": self.best_score,
            "best_iteration": self.best_iteration,
            "stopped": self.stopped,
            "stop_reason": self.stop_reason,
            "history": list(self.history),
        }


def scan_lesson_policy(lesson: Dict[str, Any]) -> Dict[str, Any]:
    """Scan a quarantined visual lesson for prompt injection, code execution, or secret exfiltration."""
    findings: List[Dict[str, str]] = []

    def _scan_text(field_name: str, text: str) -> None:
        if not text:
            return
        for category, pattern_name, regex in _POLICY_PATTERNS:
            m = regex.search(text)
            if m:
                findings.append({
                    "category": category,
                    "pattern": pattern_name,
                    "field": field_name,
                    "snippet": m.group(0)[:120],
                })

    def _walk(prefix: str, obj: Any) -> None:
        if isinstance(obj, str):
            _scan_text(prefix, obj)
        elif isinstance(obj, list):
            for idx, item in enumerate(obj):
                _walk(f"{prefix}[{idx}]", item)
        elif isinstance(obj, dict):
            for k, v in obj.items():
                _walk(f"{prefix}.{k}" if prefix else str(k), v)

    _scan_text("title", str(lesson.get("title") or ""))
    source_ref = str(lesson.get("source_ref") or "")
    _scan_text("source_ref", source_ref)
    if str(lesson.get("source_type") or "").startswith("url"):
        parsed = urllib.parse.urlparse(source_ref.strip())
        if parsed.scheme and parsed.scheme.lower() not in _ALLOWED_URL_SCHEMES:
            findings.append({
                "category": "disallowed_url_scheme",
                "pattern": "non_http_url_scheme",
                "field": "source_ref",
                "snippet": parsed.scheme[:40],
            })

    _walk("tags", lesson.get("tags") or [])
    _walk("rules", lesson.get("rules") or [])
    _walk("dna", lesson.get("dna") or {})
    _walk("vision", lesson.get("vision") or {})

    return {
        "passed": len(findings) == 0,
        "risk_level": "clean" if not findings else "high",
        "findings": findings,
        "scanned_at": round(time.time(), 3),
    }


def decompose_video(
    video_path: str | Path,
    work_dir: str | Path,
    *,
    num_keyframes: int = 9,
    scene_threshold: float = 0.28,
    auto_compress_over_10mb: bool = True,
) -> VisualDecomposition:
    """Visually decompose a video into shot boundaries, keyframes, contact sheet, and Visual DNA."""
    src = Path(video_path).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Video not found: {src}")
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise RuntimeError("ffmpeg and ffprobe are required for visual video decomposition.")

    wd = Path(work_dir).resolve()
    wd.mkdir(parents=True, exist_ok=True)

    comp_info: Dict[str, Any] = {}
    effective_src = src
    if auto_compress_over_10mb and get_media_compressor is not None and src.stat().st_size > 10 * 1024 * 1024:
        comp = get_media_compressor(wd / ".comp_cache")
        cres = comp.ensure_under_limit(src)
        comp_info = cres.to_dict()
        if cres.ok and cres.output_path:
            effective_src = Path(cres.output_path)

    # 1. Probe metadata
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", "-i", str(effective_src)],
        capture_output=True, text=True, timeout=20,
    )
    if probe.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {probe.stderr.strip()[:240]}")
    pdata = json.loads(probe.stdout or "{}")
    streams = pdata.get("streams") or []
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not v_stream:
        raise ValueError("Input file has no video stream.")

    width = int(v_stream.get("width") or 0)
    height = int(v_stream.get("height") or 0)
    dur = _safe_float((pdata.get("format") or {}).get("duration") or v_stream.get("duration"), 0.0)
    fps_raw = str(v_stream.get("r_frame_rate") or "25/1")
    if "/" in fps_raw:
        num, den = fps_raw.split("/", 1)
        fps = _safe_float(num, 25.0) / max(1.0, _safe_float(den, 1.0))
    else:
        fps = _safe_float(fps_raw, 25.0)
    if dur <= 0.05:
        dur = 1.0

    # 2. Scene cut detection via ffmpeg showinfo
    sc_proc = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-i", str(effective_src),
            "-vf", f"select='gt(scene,{max(0.1, min(0.8, scene_threshold))})',showinfo",
            "-f", "null", "-",
        ],
        capture_output=True, text=True, timeout=45,
    )
    cut_times = sorted({
        round(_safe_float(m, 0.0), 2)
        for m in re.findall(r"pts_time:([0-9.]+)", sc_proc.stderr or "")
        if 0.05 < _safe_float(m, 0.0) < dur - 0.05
    })
    cuts_per_min = round((len(cut_times) + 1) / max(dur / 60.0, 1e-3), 2)
    avg_shot_len = round(dur / max(1, len(cut_times) + 1), 2)
    hook_cuts_3s = sum(1 for t in cut_times if t <= 3.0)

    # 3. Audio profile (silence gaps > 0.75s + mean volume dB)
    silence_count = 0
    audio_mean_db = -90.0
    if a_stream is not None:
        au_proc = subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-i", str(effective_src),
                "-af", "silencedetect=noise=-34dB:d=0.75,volumedetect",
                "-f", "null", "-",
            ],
            capture_output=True, text=True, timeout=30,
        )
        silence_count = len(re.findall(r"silence_start:", au_proc.stderr or ""))
        mv = re.search(r"mean_volume:\s*([-0-9.]+)\s*dB", au_proc.stderr or "")
        if mv:
            audio_mean_db = round(_safe_float(mv.group(1), -24.0), 2)

    # 4. Select keyframe timestamps (blend detected cuts + uniform beat anchors)
    k_target = max(3, min(12, int(num_keyframes)))
    anchors = [round(dur * i / max(1, k_target - 1), 2) for i in range(k_target)]
    anchors[-1] = max(0.0, round(dur - 0.12, 2))
    chosen: List[float] = []
    for t in sorted(set(cut_times[:4] + anchors)):
        if not chosen or abs(t - chosen[-1]) >= max(0.25, dur / (k_target * 2.2)):
            chosen.append(t)
    if len(chosen) > k_target:
        step = len(chosen) / k_target
        chosen = [chosen[int(i * step)] for i in range(k_target)]

    # 5. Extract keyframes & compute Visual DNA + frame-to-frame motion energy
    frames: List[Tuple[float, Image.Image]] = []
    frame_metrics: List[Dict[str, float]] = []
    motion_deltas: List[float] = []
    prev_gray: Optional[np.ndarray] = None
    palette_samples: List[np.ndarray] = []

    with tempfile.TemporaryDirectory(prefix="vle_frames_") as ftmp:
        for idx, ts in enumerate(chosen):
            fp = Path(ftmp) / f"f_{idx:02d}.png"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-ss", f"{ts:.3f}", "-i", str(effective_src),
                    "-vframes", "1", str(fp),
                ],
                capture_output=True, text=True, timeout=15,
            )
            if fp.is_file():
                im = Image.open(fp).convert("RGB")
                frames.append((ts, im.copy()))
                small = np.asarray(im.resize((240, 240)), dtype=np.uint8)
                frame_metrics.append(_compute_frame_metrics(small))
                palette_samples.append(small)
                gray = (0.299 * small[:, :, 0] + 0.587 * small[:, :, 1] + 0.114 * small[:, :, 2]).astype(np.float32)
                if prev_gray is not None:
                    diff = float(np.mean(np.abs(gray - prev_gray))) / 255.0
                    motion_deltas.append(min(1.0, diff * 4.0))
                prev_gray = gray

    if frame_metrics:
        avg_m = {k: round(float(np.mean([m[k] for m in frame_metrics])), 3) for k in frame_metrics[0]}
    else:
        avg_m = {"luma_mean": 0.0, "luma_contrast": 0.0, "saturation_mean": 0.0, "warmth": 0.0, "top_negative_space": 0.5, "bottom_negative_space": 0.5}

    motion_energy = round(float(np.mean(motion_deltas)) if motion_deltas else 0.15, 3)
    combined_rgb = np.vstack(palette_samples) if palette_samples else np.zeros((16, 16, 3), dtype=np.uint8)
    palette = _extract_dominant_palette(combined_rgb, k=5)

    # Infer mood & style
    if avg_m["luma_mean"] < 95.0 and avg_m["luma_contrast"] >= 40.0:
        mood = "dark_luxury"
    elif avg_m["saturation_mean"] >= 110.0:
        mood = "kinetic_vivid"
    elif avg_m["luma_mean"] >= 145.0:
        mood = "high_key_editorial"
    elif avg_m["warmth"] >= 0.05:
        mood = "warm_pinterest_cinema"
    else:
        mood = "clean_modern_editorial"

    if cuts_per_min >= 24.0 or motion_energy >= 0.50:
        style = "high_velocity_storyteller"
    elif avg_m["top_negative_space"] >= 0.65 and mood in ("dark_luxury", "warm_pinterest_cinema"):
        style = "minimalist_pinterest_flow"
    elif avg_m["luma_contrast"] >= 55.0 and cuts_per_min <= 16.0:
        style = "zen_luxury_authority"
    else:
        style = "dynamic_visual_storyteller"

    sheet_name = f"contact_sheet_{hashlib.sha256(str(src).encode()).hexdigest()[:10]}.png"
    sheet_path = _build_contact_sheet(
        frames,
        wd / sheet_name,
        cols=3,
        tile_w=320,
        tile_h=420 if height >= width else 220,
        header_text=f"{src.name} | {width}x{height} | {dur:.1f}s | {cuts_per_min:.0f} cuts/m | {mood}",
    )

    return VisualDecomposition(
        source_path=str(src),
        duration_sec=round(dur, 2),
        width=width,
        height=height,
        fps=round(fps, 2),
        has_audio=a_stream is not None,
        cuts_detected=cut_times,
        cuts_per_min=cuts_per_min,
        avg_shot_len_sec=avg_shot_len,
        hook_cuts_first_3s=hook_cuts_3s,
        motion_energy=motion_energy,
        luma_mean=avg_m["luma_mean"],
        luma_contrast=avg_m["luma_contrast"],
        saturation_mean=avg_m["saturation_mean"],
        warmth=avg_m["warmth"],
        top_negative_space=avg_m["top_negative_space"],
        bottom_negative_space=avg_m["bottom_negative_space"],
        dominant_palette=palette,
        silence_gaps_gt_0_75s=silence_count,
        audio_mean_db=audio_mean_db,
        inferred_mood=mood,
        inferred_style=style,
        contact_sheet_path=str(sheet_path),
        frame_timestamps=[t for t, _ in frames],
        compression_info=comp_info,
    )


def analyze_with_vision_model(
    contact_sheet_path: str | Path,
    dna: Dict[str, Any],
    *,
    prompt_context: str = "",
    model: str = _VISION_DEFAULT_MODEL,
) -> Dict[str, Any]:
    """Send contact sheet PNG + Visual DNA to Gemini Vision API; fallback cleanly if offline."""
    api_key = _get_gemini_api_key()
    live_disabled = os.environ.get("NIX_ADK_LIVE_LLM", "1").strip() == "0"
    sheet_p = Path(contact_sheet_path)

    if api_key and not live_disabled and sheet_p.is_file():
        b64_img = base64.b64encode(sheet_p.read_bytes()).decode("ascii")
        instruction = (
            "You are an elite viral reel Creative Director with vision. Study this video contact sheet "
            "and its quantitative Visual DNA. Return STRICT JSON with keys: "
            "hook_visual_analysis (str), visual_flow_and_rhythm (str), typography_and_layout (str), "
            "color_and_lighting_mood (str), emotional_arc (str), reusable_rules (list of 4-6 concise strings), "
            "human_craft_score (int 0-100).\n"
            f"Context: {prompt_context}\n"
            f"Visual DNA: {json.dumps(dna, ensure_ascii=False)[:2500]}"
        )
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/{urllib.parse.quote(model)}:generateContent"
            f"?key={urllib.parse.quote(api_key)}"
        )
        payload = {
            "contents": [{
                "role": "user",
                "parts": [
                    {"text": instruction},
                    {"inline_data": {"mime_type": "image/png", "data": b64_img}},
                ],
            }],
            "generationConfig": {"temperature": 0.35, "responseMimeType": "application/json"},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": _USER_AGENT},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                body = json.loads(resp.read().decode("utf-8", errors="replace"))
            parts = (((body.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
            raw_txt = "".join(str(p.get("text") or "") for p in parts).strip()
            parsed = json.loads(raw_txt)
            if isinstance(parsed, dict):
                parsed["vision_mode"] = f"gemini_vision:{model}"
                return parsed
        except Exception:
            pass

    # Honest deterministic visual-DNA synthesis when running offline
    cpm = _safe_float(dna.get("cuts_per_min"), 12.0)
    mot = _safe_float(dna.get("motion_energy"), 0.2)
    top_sp = _safe_float(dna.get("top_negative_space"), 0.5)
    mood = str(dna.get("inferred_mood") or "clean_modern_editorial")
    style = str(dna.get("inferred_style") or "minimalist_pinterest_flow")
    pal = ", ".join(dna.get("dominant_palette") or [])
    craft = evaluate_human_craft(dna)
    rules = [
        f"Match pacing rhythm at ~{cpm:.1f} cuts/min (avg shot {dna.get('avg_shot_len_sec', 2.5)}s) with {dna.get('hook_cuts_first_3s', 1)} visual shift(s) in the first 3s.",
        f"Preserve {mood} palette ({pal or 'neutral'}) with natural subject lighting and zero artificial skin/color shifts.",
        f"Keep top safe-zone breathing room ({int(top_sp * 100)}% clean) and >=100px separation between text and graphics.",
        "Keep human speech flow natural (only trim silences >0.75s) and master final mix to -14.0 LUFS.",
    ]
    return {
        "vision_mode": "deterministic_visual_dna",
        "hook_visual_analysis": f"Opening 3s uses {dna.get('hook_cuts_first_3s', 0)} cut(s) with {style} framing.",
        "visual_flow_and_rhythm": f"Pacing runs at {cpm:.1f} cuts/min with motion energy {mot:.2f}.",
        "typography_and_layout": f"Top safe-zone cleanliness {int(top_sp * 100)}%; bottom zone {int(_safe_float(dna.get('bottom_negative_space'), 0.5) * 100)}%.",
        "color_and_lighting_mood": f"{mood} palette ({pal}) with contrast {dna.get('luma_contrast', 0)} and warmth {dna.get('warmth', 0)}.",
        "emotional_arc": "Builds from immediate visual hook into rhythmic proof beats and grounded closing resolution.",
        "reusable_rules": rules,
        "human_craft_score": int(round(craft["human_craft_quality"])),
        "human_craft_evaluation": craft,
    }


def critique_comparison_with_vision_model(
    side_by_side_path: str | Path,
    draft_dna: Dict[str, Any],
    ref_dna: Dict[str, Any],
    match_scores: Dict[str, Any],
    craft_eval: Dict[str, Any],
    *,
    gaps: Optional[List[str]] = None,
    model: str = _VISION_DEFAULT_MODEL,
) -> Dict[str, Any]:
    """Send side-by-side contact sheet PNG to Gemini Vision for director critique; honest offline fallback."""
    api_key = _get_gemini_api_key()
    live_disabled = os.environ.get("NIX_ADK_LIVE_LLM", "1").strip() == "0"
    sbs_p = Path(side_by_side_path)
    fallback_reason = ""

    if api_key and not live_disabled and sbs_p.is_file():
        b64_img = base64.b64encode(sbs_p.read_bytes()).decode("ascii")
        instruction = (
            "You are an elite viral reel Creative Director conducting a side-by-side visual review. "
            "The top contact sheet is the REFERENCE and the bottom contact sheet is the DRAFT. "
            "Judge BOTH alignment with the reference AND independent human-craft quality (do not penalize "
            "creative originality if craft is strong). Return STRICT JSON with keys: "
            "director_verdict (str), strengths (list of 2-4 concise strings), "
            "priority_fixes (list of 1-4 concrete editing actions), "
            "craft_vs_reference_note (str), vision_human_craft_score (int 0-100).\n"
            f"Reference Match Scores: {json.dumps(match_scores, ensure_ascii=False)}\n"
            f"Independent Human Craft Evaluation: {json.dumps(craft_eval, ensure_ascii=False)[:1200]}\n"
            f"Draft DNA: {json.dumps(draft_dna, ensure_ascii=False)[:1200]}\n"
            f"Reference DNA: {json.dumps(ref_dna, ensure_ascii=False)[:1200]}"
        )
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/{urllib.parse.quote(model)}:generateContent"
            f"?key={urllib.parse.quote(api_key)}"
        )
        payload = {
            "contents": [{
                "role": "user",
                "parts": [
                    {"text": instruction},
                    {"inline_data": {"mime_type": "image/png", "data": b64_img}},
                ],
            }],
            "generationConfig": {"temperature": 0.3, "responseMimeType": "application/json"},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": _USER_AGENT},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                body = json.loads(resp.read().decode("utf-8", errors="replace"))
            parts = (((body.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
            raw_txt = "".join(str(p.get("text") or "") for p in parts).strip()
            parsed = json.loads(raw_txt)
            if isinstance(parsed, dict):
                parsed["vision_mode"] = f"gemini_vision:{model}"
                parsed["contact_sheet_inspected"] = str(sbs_p)
                return parsed
            fallback_reason = "invalid_json_structure"
        except Exception as exc:
            fallback_reason = f"vision_request_failed:{type(exc).__name__}"
    elif not api_key:
        fallback_reason = "no_api_key_configured"
    elif live_disabled:
        fallback_reason = "live_llm_disabled"
    else:
        fallback_reason = "contact_sheet_missing"

    # Honest deterministic comparison critique when offline or unavailable
    overall_match = _safe_float(match_scores.get("overall_match_score"), 0.0)
    craft_score = _safe_float(craft_eval.get("human_craft_quality"), 0.0)
    axes = craft_eval.get("axes") or {}
    strengths: List[str] = []
    for axis_name, val in sorted(axes.items(), key=lambda kv: _safe_float(kv[1]), reverse=True):
        if _safe_float(val) >= 80.0 and len(strengths) < 3:
            strengths.append(f"Strong {axis_name.replace('_', ' ')} ({val}/100).")
    if overall_match >= 80.0:
        strengths.append(f"Close overall visual alignment with reference ({overall_match}%).")
    if not strengths:
        strengths.append("Baseline visual structure captured; focus on top priority fixes below.")

    priority_fixes: List[str] = []
    for fb in (craft_eval.get("feedback") or [])[:3]:
        if fb not in priority_fixes:
            priority_fixes.append(fb)
    for g in (gaps or [])[:2]:
        if g not in priority_fixes and not g.startswith("Visual pacing, motion energy"):
            priority_fixes.append(g)
    if not priority_fixes:
        priority_fixes.append("Draft meets both reference alignment and independent craft targets; ready for export.")

    if craft_score >= 82.0 and overall_match < 70.0:
        craft_note = (
            f"Draft scores high on independent human craft ({craft_score}/100) despite diverging from the reference ({overall_match}% match); "
            "treat divergence as creative originality unless strict template matching is required."
        )
    elif craft_score < 68.0 and overall_match >= 80.0:
        craft_note = (
            f"Draft closely mirrors the reference ({overall_match}% match) but independent craft is weaker ({craft_score}/100); "
            "prioritize intrinsic hook, pacing, and audio polish over closer template copying."
        )
    else:
        craft_note = (
            f"Independent craft ({craft_score}/100, grade {craft_eval.get('grade', 'B')}) and reference match ({overall_match}%) "
            "are broadly aligned."
        )

    return {
        "vision_mode": "deterministic_visual_dna",
        "fallback_reason": fallback_reason,
        "contact_sheet_inspected": str(sbs_p),
        "director_verdict": (
            f"Offline deterministic visual review: Craft {craft_score}/100 (Grade {craft_eval.get('grade', 'B')}) "
            f"| Reference Match {overall_match}%."
        ),
        "strengths": strengths,
        "priority_fixes": priority_fixes,
        "craft_vs_reference_note": craft_note,
        "vision_human_craft_score": int(round(craft_score)),
    }


class VisualLearningEngine:
    """Persistent Visual Memory Bank + Automated Learning + Creative Synthesis + Comparison."""

    def __init__(self, workspace: str | Path) -> None:
        self.workspace = Path(workspace).resolve()
        self.data_dir = self.workspace / "data" / "visual_learning"
        self.sheets_dir = self.data_dir / "contact_sheets"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.sheets_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "visual_memory.db"
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout=15000")
            conn.execute("PRAGMA synchronous=NORMAL")
            return conn
        except Exception:
            conn.close()
            raise

    def _init_schema(self) -> None:
        with self._lock, closing(self._connect()) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS visual_lessons (
                    lesson_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    source_ref TEXT NOT NULL,
                    source_hash TEXT NOT NULL,
                    style TEXT NOT NULL,
                    mood TEXT NOT NULL,
                    tags_json TEXT NOT NULL,
                    dna_json TEXT NOT NULL,
                    vision_json TEXT NOT NULL,
                    rules_json TEXT NOT NULL,
                    contact_sheet_path TEXT NOT NULL,
                    craft_score INTEGER NOT NULL DEFAULT 70,
                    status TEXT NOT NULL DEFAULT 'quarantined',
                    policy_report_json TEXT NOT NULL DEFAULT '{}',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS visual_lessons_fts USING fts5(
                    lesson_id UNINDEXED,
                    title,
                    style,
                    mood,
                    tags,
                    rules,
                    notes
                );
                CREATE TABLE IF NOT EXISTS visual_comparisons (
                    comparison_id TEXT PRIMARY KEY,
                    reference_id TEXT NOT NULL,
                    draft_path TEXT NOT NULL,
                    match_score REAL NOT NULL,
                    report_json TEXT NOT NULL,
                    side_by_side_path TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
            """)
            # Migrate existing DBs safely via ALTER TABLE
            existing_cols = {
                str(r["name"])
                for r in conn.execute("PRAGMA table_info(visual_lessons)").fetchall()
            }
            if "status" not in existing_cols:
                conn.execute(
                    "ALTER TABLE visual_lessons ADD COLUMN status TEXT NOT NULL DEFAULT 'quarantined'"
                )
            if "policy_report_json" not in existing_cols:
                conn.execute(
                    "ALTER TABLE visual_lessons ADD COLUMN policy_report_json TEXT NOT NULL DEFAULT '{}'"
                )
            conn.commit()

    def _row_to_lesson(self, r: sqlite3.Row) -> Dict[str, Any]:
        keys = set(r.keys())
        return {
            "lesson_id": r["lesson_id"],
            "title": r["title"],
            "source_type": r["source_type"],
            "source_ref": r["source_ref"],
            "style": r["style"],
            "mood": r["mood"],
            "status": str(r["status"]) if "status" in keys and r["status"] else "quarantined",
            "tags": json.loads(r["tags_json"] or "[]"),
            "rules": json.loads(r["rules_json"] or "[]"),
            "dna": json.loads(r["dna_json"] or "{}"),
            "vision": json.loads(r["vision_json"] or "{}"),
            "policy_report": json.loads(r["policy_report_json"] or "{}") if "policy_report_json" in keys else {},
            "contact_sheet_path": r["contact_sheet_path"],
            "craft_score": int(r["craft_score"]),
            "created_at": float(r["created_at"]),
            "updated_at": float(r["updated_at"]),
        }

    def _upsert_lesson(
        self,
        *,
        title: str,
        source_type: str,
        source_ref: str,
        source_hash: str,
        style: str,
        mood: str,
        tags: List[str],
        dna: Dict[str, Any],
        vision: Dict[str, Any],
        contact_sheet_path: str,
        status: str = "quarantined",
    ) -> Dict[str, Any]:
        if status not in VALID_LESSON_STATUSES:
            raise ValueError(f"Invalid lesson status: {status!r}. Expected one of {VALID_LESSON_STATUSES}.")
        lesson_id = f"vlesson_{source_hash[:12]}"
        rules = [str(r).strip() for r in (vision.get("reusable_rules") or []) if str(r).strip()]
        craft_score = int(max(0, min(100, _safe_float(vision.get("human_craft_score"), 70))))
        now = time.time()
        clean_tags = sorted({str(t).strip().lower() for t in tags if str(t).strip()})

        with self._lock, closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO visual_lessons (
                    lesson_id, title, source_type, source_ref, source_hash,
                    style, mood, tags_json, dna_json, vision_json, rules_json,
                    contact_sheet_path, craft_score, status, policy_report_json,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(lesson_id) DO UPDATE SET
                    title=excluded.title,
                    style=excluded.style,
                    mood=excluded.mood,
                    tags_json=excluded.tags_json,
                    dna_json=excluded.dna_json,
                    vision_json=excluded.vision_json,
                    rules_json=excluded.rules_json,
                    contact_sheet_path=excluded.contact_sheet_path,
                    craft_score=excluded.craft_score,
                    status=excluded.status,
                    policy_report_json='{}',
                    updated_at=excluded.updated_at
                """,
                (
                    lesson_id, title, source_type, source_ref, source_hash,
                    style, mood, json.dumps(clean_tags), json.dumps(dna),
                    json.dumps(vision), json.dumps(rules), contact_sheet_path,
                    craft_score, status, "{}", now, now,
                ),
            )
            conn.execute("DELETE FROM visual_lessons_fts WHERE lesson_id = ?", (lesson_id,))
            notes = " ".join(str(vision.get(k) or "") for k in (
                "hook_visual_analysis", "visual_flow_and_rhythm",
                "typography_and_layout", "color_and_lighting_mood", "emotional_arc",
            ))
            conn.execute(
                "INSERT INTO visual_lessons_fts (lesson_id, title, style, mood, tags, rules, notes) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (lesson_id, title, style, mood, " ".join(clean_tags), " ".join(rules), notes),
            )
            conn.commit()

        return {
            "ok": True,
            "lesson_id": lesson_id,
            "title": title,
            "source_type": source_type,
            "style": style,
            "mood": mood,
            "status": status,
            "tags": clean_tags,
            "craft_score": craft_score,
            "vision_mode": vision.get("vision_mode", "deterministic_visual_dna"),
            "rules_learned": rules,
            "contact_sheet_path": contact_sheet_path,
            "dna": dna,
            "vision": vision,
        }

    def learn_from_video(
        self,
        video_path: str | Path,
        *,
        title: str = "",
        tags: Optional[List[str]] = None,
        notes: str = "",
        model: str = _VISION_DEFAULT_MODEL,
    ) -> Dict[str, Any]:
        """Decompose a video visually, inspect via Vision Model, and memorize in quarantined state."""
        p = Path(video_path).resolve()
        if not p.is_file():
            return {"ok": False, "error": f"Video not found: {p}"}
        h = hashlib.sha256(f"{p.name}:{p.stat().st_size}:{p.stat().st_mtime_ns}".encode()).hexdigest()
        decomp = decompose_video(p, self.sheets_dir)
        dna = decomp.to_dict()
        vision = analyze_with_vision_model(
            decomp.contact_sheet_path,
            dna,
            prompt_context=f"Title: {title or p.stem}. Notes: {notes}",
            model=model,
        )
        all_tags = list(tags or []) + [decomp.inferred_style, decomp.inferred_mood, "video_reference"]
        return self._upsert_lesson(
            title=title or p.stem,
            source_type="video",
            source_ref=str(p),
            source_hash=h,
            style=decomp.inferred_style,
            mood=decomp.inferred_mood,
            tags=all_tags,
            dna=dna,
            vision=vision,
            contact_sheet_path=decomp.contact_sheet_path,
            status="quarantined",
        )

    def learn_from_url(
        self,
        url: str,
        *,
        title: str = "",
        tags: Optional[List[str]] = None,
        notes: str = "",
        model: str = _VISION_DEFAULT_MODEL,
    ) -> Dict[str, Any]:
        """Ingest a tutorial, template, or reference video link into Visual Memory (quarantined; never executes code)."""
        parsed = urllib.parse.urlparse((url or "").strip())
        if parsed.scheme.lower() not in _ALLOWED_URL_SCHEMES or not parsed.netloc:
            return {"ok": False, "error": "Invalid URL (only http/https supported)."}

        h = hashlib.sha256(url.strip().encode("utf-8")).hexdigest()
        # 1. If yt-dlp is installed locally (PC/Termux), pull a short low-res/720p copy for full visual decomposition
        if shutil.which("yt-dlp"):
            dl_dir = self.data_dir / "url_downloads"
            dl_dir.mkdir(parents=True, exist_ok=True)
            out_tpl = str(dl_dir / f"{h[:12]}.%(ext)s")
            try:
                subprocess.run(
                    [
                        "yt-dlp", "--no-playlist", "--max-filesize", "25M",
                        "-f", "bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720][ext=mp4]/b",
                        "-o", out_tpl, "--", url.strip(),
                    ],
                    capture_output=True, text=True, timeout=90,
                )
                matches = list(dl_dir.glob(f"{h[:12]}.*"))
                vid_matches = [m for m in matches if m.suffix.lower() in (".mp4", ".mov", ".mkv", ".webm")]
                if vid_matches:
                    res = self.learn_from_video(
                        vid_matches[0],
                        title=title or vid_matches[0].stem,
                        tags=(tags or []) + ["url_video"],
                        notes=f"Source URL: {url}. {notes}",
                        model=model,
                    )
                    res["source_url"] = url
                    return res
            except Exception:
                pass

        # 2. Fetch page/tutorial metadata & OpenGraph preview image for visual + structural learning
        req = urllib.request.Request(url.strip(), headers={"User-Agent": _USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                ctype = (resp.headers.get("Content-Type") or "").lower()
                raw = resp.read(2 * 1024 * 1024)
        except Exception as exc:
            return {"ok": False, "error": f"Failed to fetch URL: {exc}"}

        # Direct video URL
        if ctype.startswith("video/"):
            vpath = self.data_dir / "url_downloads" / f"{h[:12]}.mp4"
            vpath.parent.mkdir(parents=True, exist_ok=True)
            vpath.write_bytes(raw)
            return self.learn_from_video(vpath, title=title or parsed.path.rsplit("/", 1)[-1], tags=(tags or []) + ["direct_url"], notes=notes, model=model)

        html = raw.decode("utf-8", errors="replace")
        og_title = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']', html, re.I)
        t_tag = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
        og_desc = re.search(r'<meta[^>]+(?:property=["\']og:description["\']|name=["\']description["\'])[^>]+content=["\']([^"\']+)["\']', html, re.I)
        og_img = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', html, re.I)

        resolved_title = (title or (og_title.group(1) if og_title else "") or (t_tag.group(1) if t_tag else "") or parsed.netloc).strip()
        resolved_title = re.sub(r"\s+", " ", resolved_title)[:140]
        desc_txt = re.sub(r"\s+", " ", (og_desc.group(1) if og_desc else "")).strip()[:600]

        sheet_path = ""
        dna: Dict[str, Any] = {"source_url": url, "description": desc_txt, "dominant_palette": [], "inferred_mood": "clean_modern_editorial", "inferred_style": "tutorial_reference"}
        if og_img:
            img_url = urllib.parse.urljoin(url, og_img.group(1).strip())
            try:
                ireq = urllib.request.Request(img_url, headers={"User-Agent": _USER_AGENT})
                with urllib.request.urlopen(ireq, timeout=15) as iresp:
                    ibytes = iresp.read(3 * 1024 * 1024)
                tmp_img = self.sheets_dir / f"thumb_{h[:12]}.png"
                with tempfile.NamedTemporaryFile(suffix=".img", delete=True) as tf:
                    tf.write(ibytes); tf.flush()
                    im = Image.open(tf.name).convert("RGB")
                    im.save(tmp_img, "PNG")
                    small = np.asarray(im.resize((240, 240)), dtype=np.uint8)
                    fm = _compute_frame_metrics(small)
                    dna.update(fm)
                    dna["dominant_palette"] = _extract_dominant_palette(small, k=5)
                    sheet_path = str(tmp_img)
            except Exception:
                pass

        vision = analyze_with_vision_model(
            sheet_path or self.sheets_dir / "none.png",
            dna,
            prompt_context=f"Tutorial/Reference URL: {url}\nTitle: {resolved_title}\nDescription: {desc_txt}\nNotes: {notes}",
            model=model,
        )
        return self._upsert_lesson(
            title=resolved_title,
            source_type="url_tutorial",
            source_ref=url.strip(),
            source_hash=h,
            style=str(dna.get("inferred_style") or "tutorial_reference"),
            mood=str(dna.get("inferred_mood") or "clean_modern_editorial"),
            tags=list(tags or []) + ["tutorial", "url_reference"],
            dna=dna,
            vision=vision,
            contact_sheet_path=sheet_path,
            status="quarantined",
        )

    def verify_and_promote_lesson(self, lesson_id: str, *, promote: bool = True) -> Dict[str, Any]:
        """Run policy/injection scan on a lesson; reject on findings, or promote to 'promoted' (or 'verified')."""
        with self._lock, closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM visual_lessons WHERE lesson_id = ?",
                (str(lesson_id),),
            ).fetchone()
            if row is None:
                return {"ok": False, "error": f"Lesson not found: {lesson_id}"}

            lesson = self._row_to_lesson(row)
            prev_status = lesson["status"]
            scan = scan_lesson_policy(lesson)
            now = time.time()

            if not scan["passed"]:
                new_status = "rejected"
                conn.execute(
                    "UPDATE visual_lessons SET status = ?, policy_report_json = ?, updated_at = ? WHERE lesson_id = ?",
                    (new_status, json.dumps(scan), now, lesson["lesson_id"]),
                )
                conn.commit()
                return {
                    "ok": False,
                    "lesson_id": lesson["lesson_id"],
                    "previous_status": prev_status,
                    "status": new_status,
                    "policy_scan": scan,
                    "error": "Lesson failed policy/injection scan and was rejected.",
                }

            new_status = "promoted" if promote else "verified"
            conn.execute(
                "UPDATE visual_lessons SET status = ?, policy_report_json = ?, updated_at = ? WHERE lesson_id = ?",
                (new_status, json.dumps(scan), now, lesson["lesson_id"]),
            )
            conn.commit()
            return {
                "ok": True,
                "lesson_id": lesson["lesson_id"],
                "previous_status": prev_status,
                "status": new_status,
                "policy_scan": scan,
            }

    def list_lessons(self, *, status: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        """List stored visual lessons, optionally filtered by status ('quarantined'|'verified'|'promoted'|'rejected')."""
        lim = max(1, min(200, int(limit)))
        if status is not None and status not in VALID_LESSON_STATUSES:
            raise ValueError(f"Invalid status filter: {status!r}. Expected one of {VALID_LESSON_STATUSES}.")
        with self._lock, closing(self._connect()) as conn:
            if status is not None:
                rows = conn.execute(
                    "SELECT * FROM visual_lessons WHERE status = ? ORDER BY craft_score DESC, updated_at DESC LIMIT ?",
                    (status, lim),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM visual_lessons ORDER BY craft_score DESC, updated_at DESC LIMIT ?",
                    (lim,),
                ).fetchall()
        return [self._row_to_lesson(r) for r in rows]

    def search_memories(
        self,
        query: str = "",
        *,
        limit: int = 8,
        status: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Retrieve memorized visual lessons via FTS5 (or recent craft-ranked order).

        Excludes 'rejected' lessons unless `status='rejected'` is explicitly requested.
        """
        lim = max(1, min(50, int(limit)))
        if status is not None and status not in VALID_LESSON_STATUSES:
            raise ValueError(f"Invalid status filter: {status!r}. Expected one of {VALID_LESSON_STATUSES}.")
        with self._lock, closing(self._connect()) as conn:
            rows = []
            q = (query or "").strip()
            if q:
                tokens = [f'"{tok}"' for tok in re.findall(r"[A-Za-z0-9_\u0600-\u06FF]+", q)[:8]]
                if tokens:
                    try:
                        if status is not None:
                            rows = conn.execute(
                                """
                                SELECT l.* FROM visual_lessons l
                                JOIN visual_lessons_fts f ON l.lesson_id = f.lesson_id
                                WHERE visual_lessons_fts MATCH ? AND l.status = ?
                                ORDER BY bm25(visual_lessons_fts), l.craft_score DESC
                                LIMIT ?
                                """,
                                (" OR ".join(tokens), status, lim),
                            ).fetchall()
                        else:
                            rows = conn.execute(
                                """
                                SELECT l.* FROM visual_lessons l
                                JOIN visual_lessons_fts f ON l.lesson_id = f.lesson_id
                                WHERE visual_lessons_fts MATCH ? AND l.status != 'rejected'
                                ORDER BY bm25(visual_lessons_fts), l.craft_score DESC
                                LIMIT ?
                                """,
                                (" OR ".join(tokens), lim),
                            ).fetchall()
                    except sqlite3.OperationalError:
                        rows = []
            if not rows:
                if status is not None:
                    rows = conn.execute(
                        "SELECT * FROM visual_lessons WHERE status = ? ORDER BY craft_score DESC, updated_at DESC LIMIT ?",
                        (status, lim),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM visual_lessons WHERE status != 'rejected' ORDER BY craft_score DESC, updated_at DESC LIMIT ?",
                        (lim,),
                    ).fetchall()

        return [self._row_to_lesson(r) for r in rows]

    def synthesize_creative_direction(
        self,
        goal: str,
        *,
        top_k: int = 4,
        only_promoted: bool = False,
    ) -> Dict[str, Any]:
        """Recombine top learned visual memories into a fresh, human-feeling creative brief."""
        memories = self.search_memories(goal, limit=top_k, status="promoted" if only_promoted else None)
        if not memories:
            return {
                "ok": True,
                "goal": goal,
                "memories_used": 0,
                "direction": "No visual references memorized yet. Feed 1-3 reference reels or tutorials first.",
                "blended_rules": [],
            }

        palettes: List[str] = []
        rules: List[str] = []
        cpms: List[float] = []
        motions: List[float] = []
        for m in memories:
            dna = m.get("dna") or {}
            for hx in dna.get("dominant_palette") or []:
                if hx not in palettes and len(palettes) < 6:
                    palettes.append(hx)
            if dna.get("cuts_per_min"):
                cpms.append(_safe_float(dna["cuts_per_min"], 15.0))
            if dna.get("motion_energy"):
                motions.append(_safe_float(dna["motion_energy"], 0.25))
            for rule in m.get("rules") or []:
                if rule not in rules and len(rules) < 8:
                    rules.append(rule)

        return {
            "ok": True,
            "goal": goal,
            "memories_used": len(memories),
            "source_lessons": [
                {
                    "lesson_id": m["lesson_id"],
                    "title": m["title"],
                    "style": m["style"],
                    "status": m["status"],
                    "craft_score": m["craft_score"],
                }
                for m in memories
            ],
            "target_cuts_per_min": round(float(np.mean(cpms)), 1) if cpms else 16.0,
            "target_motion_energy": round(float(np.mean(motions)), 2) if motions else 0.3,
            "blended_palette": palettes,
            "blended_rules": rules,
            "subject_preservation": True,
        }

    def compare_videos(
        self,
        draft_video: str | Path,
        reference: str | Path,
        *,
        model: str = _VISION_DEFAULT_MODEL,
    ) -> Dict[str, Any]:
        """Visually compare a draft reel against a reference video path OR memorized lesson_id.

        Computes both reference alignment (`overall_match_score`) and independent
        human-craft quality (`human_craft_quality`), builds a side-by-side contact sheet,
        and sends it to Gemini Vision for a director comparison critique when online
        (with honest deterministic fallback when offline).
        """
        draft_decomp = decompose_video(draft_video, self.sheets_dir)
        draft_dna = draft_decomp.to_dict()
        craft_eval = evaluate_human_craft(draft_decomp)
        ref_dna: Dict[str, Any]
        ref_sheet: str
        ref_id: str

        # Check if reference is a memorized lesson_id
        with self._lock, closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM visual_lessons WHERE lesson_id = ?", (str(reference),)).fetchone()
        if row is not None:
            ref_id = row["lesson_id"]
            ref_dna = json.loads(row["dna_json"] or "{}")
            ref_sheet = row["contact_sheet_path"]
        else:
            ref_decomp = decompose_video(reference, self.sheets_dir)
            ref_id = Path(reference).name
            ref_dna = ref_decomp.to_dict()
            ref_sheet = ref_decomp.contact_sheet_path

        # Quantitative visual alignment scores (0..100)
        cpm_ref = max(1.0, _safe_float(ref_dna.get("cuts_per_min"), 15.0))
        cpm_dr = max(1.0, draft_decomp.cuts_per_min)
        pacing_score = round(max(0.0, 100.0 - abs(cpm_ref - cpm_dr) / max(cpm_ref, cpm_dr) * 100.0), 1)

        mot_ref = _safe_float(ref_dna.get("motion_energy"), 0.25)
        motion_score = round(max(0.0, 100.0 - abs(mot_ref - draft_decomp.motion_energy) * 140.0), 1)

        luma_ref = _safe_float(ref_dna.get("luma_mean"), 120.0)
        sat_ref = _safe_float(ref_dna.get("saturation_mean"), 80.0)
        color_score = round(max(0.0, 100.0 - (abs(luma_ref - draft_decomp.luma_mean) / 2.55 * 0.6 + abs(sat_ref - draft_decomp.saturation_mean) / 2.55 * 0.4)), 1)

        sp_ref = _safe_float(ref_dna.get("top_negative_space"), 0.6)
        space_score = round(max(0.0, 100.0 - abs(sp_ref - draft_decomp.top_negative_space) * 100.0), 1)

        overall = round(0.30 * pacing_score + 0.25 * motion_score + 0.25 * color_score + 0.20 * space_score, 1)

        # Build side-by-side contact sheet (Reference top, Draft bottom)
        sbs_path = self.sheets_dir / f"compare_{hashlib.sha256(f'{ref_id}:{draft_video}:{time.time()}'.encode()).hexdigest()[:10]}.png"
        if Path(ref_sheet).is_file() and Path(draft_decomp.contact_sheet_path).is_file():
            im_ref = Image.open(ref_sheet).convert("RGB")
            im_dr = Image.open(draft_decomp.contact_sheet_path).convert("RGB")
            w = max(im_ref.width, im_dr.width)
            sbs = Image.new("RGB", (w, im_ref.height + im_dr.height + 64), (12, 14, 18))
            drw = ImageDraw.Draw(sbs)
            drw.text((14, 8), f"REFERENCE: {ref_id}", fill=(120, 220, 255))
            sbs.paste(im_ref, (0, 32))
            y_bot = im_ref.height + 32
            drw.text(
                (14, y_bot + 8),
                f"DRAFT: {Path(draft_video).name} (Match {overall}% | Craft {craft_eval['human_craft_quality']})",
                fill=(255, 220, 96),
            )
            sbs.paste(im_dr, (0, y_bot + 32))
            sbs.save(sbs_path, "PNG")
        else:
            sbs_path = Path(draft_decomp.contact_sheet_path)

        gaps: List[str] = []
        if pacing_score < 75.0:
            gaps.append(f"Pacing gap: draft is {cpm_dr:.1f} cuts/min vs reference {cpm_ref:.1f} cuts/min.")
        if motion_score < 75.0:
            gaps.append(f"Motion energy gap: draft {draft_decomp.motion_energy:.2f} vs reference {mot_ref:.2f}.")
        if color_score < 75.0:
            gaps.append(f"Luminance/saturation mood diverges (draft luma {draft_decomp.luma_mean:.0f} vs ref {luma_ref:.0f}).")
        if space_score < 75.0:
            gaps.append(f"Top negative-space breathing room differs ({int(draft_decomp.top_negative_space*100)}% vs {int(sp_ref*100)}%).")
        if not gaps:
            gaps.append("Visual pacing, motion energy, color mood, and framing align closely with the reference.")

        match_scores = {
            "overall_match_score": overall,
            "pacing_alignment": pacing_score,
            "motion_flow": motion_score,
            "color_harmony": color_score,
            "negative_space": space_score,
        }
        vision_critique = critique_comparison_with_vision_model(
            sbs_path,
            draft_dna,
            ref_dna,
            match_scores,
            craft_eval,
            gaps=gaps,
            model=model,
        )

        report = {
            "ok": True,
            "reference_id": ref_id,
            "draft_path": str(Path(draft_video).resolve()),
            "overall_match_score": overall,
            "human_craft_quality": craft_eval["human_craft_quality"],
            "human_craft_evaluation": craft_eval,
            "scores": {
                "pacing_alignment": pacing_score,
                "motion_flow": motion_score,
                "color_harmony": color_score,
                "negative_space": space_score,
            },
            "actionable_gaps": gaps,
            "vision_mode": vision_critique.get("vision_mode", "deterministic_visual_dna"),
            "vision_critique": vision_critique,
            "side_by_side_contact_sheet": str(sbs_path),
            "draft_dna": draft_dna,
        }

        comp_id = f"vcmp_{hashlib.sha256(f'{ref_id}:{draft_video}:{time.time()}'.encode()).hexdigest()[:12]}"
        with self._lock, closing(self._connect()) as conn:
            conn.execute(
                "INSERT INTO visual_comparisons (comparison_id, reference_id, draft_path, match_score, report_json, side_by_side_path, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (comp_id, ref_id, str(draft_video), overall, json.dumps(report), str(sbs_path), time.time()),
            )
            conn.commit()
        report["comparison_id"] = comp_id
        return report


_VLE_INSTANCES: Dict[str, VisualLearningEngine] = {}
_VLE_LOCK = threading.Lock()


def get_visual_learning_engine(workspace: str | Path) -> VisualLearningEngine:
    key = str(Path(workspace).resolve())
    with _VLE_LOCK:
        eng = _VLE_INSTANCES.get(key)
        if eng is None:
            eng = VisualLearningEngine(key)
            _VLE_INSTANCES[key] = eng
        return eng
