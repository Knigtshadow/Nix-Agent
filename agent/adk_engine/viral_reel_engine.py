"""Viral Reel & Video Montage Intelligence Engine (Debugged, Hardened & Compressor-Integrated).

Combines Google Gemini's production video-agent patterns with Orion ADK's local media stack:
- Automatic >10 MB pre-compression via `MediaCompressorEngine.ensure_under_limit` with strict
  subject preservation (`1080x1920`, `-14.0 LUFS`, `0.75s` silence threshold, `100px+` spatial separation)
- Hardened path validation, ffprobe/ffmpeg error reporting, NaN/Inf/zero-division guards,
  strict ES3 ExtendScript escaping, and deterministic temp-file cleanup
- 9:16 high-retention A-Roll / B-Roll timeline blueprints with top-anchored punch-ins & safe zones
- Dual cutout pipeline: Neural RVM/BiRefNet when downloaded, automatic CIE LAB border-connected
  flood-fill + 7x7 Gaussian feather + temporal EMA (0.65 / 0.35) fallback when offline
- Strict ES3 After Effects & Premiere Pro ExtendScript generators + downloadable ZIP bundle
"""

from __future__ import annotations

import importlib.util
import json
import math
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    from .model_downloader import OfflineModelManager  # type: ignore
except ImportError:
    try:
        from model_downloader import OfflineModelManager  # type: ignore
    except ImportError:
        class OfflineModelManager:  # type: ignore[no-redef]
            """Graceful offline fallback when model_downloader is not packaged alongside this module."""

            _DEFAULTS: Dict[str, Dict[str, Any]] = {
                "character_cutout": {"id": "opencv_lab_floodfill_ema", "installed": False},
                "high_quality_cutout": {"id": "opencv_lab_floodfill_ema", "installed": False},
                "object_tracking": {"id": "opencv_klt_fallback", "installed": False},
                "word_captions": {"id": "faster_whisper_base", "installed": False},
            }

            def __init__(self, workspace: str = "") -> None:
                self.workspace = workspace

            def select_best_for_role(self, role: str) -> Dict[str, Any]:
                return dict(self._DEFAULTS.get(role, {"id": f"fallback_{role}", "installed": False}))

try:
    from .media_compressor import (
        CompressionPolicy,
        CompressionResult,
        DEFAULT_MAX_BYTES,
        MediaCompressorEngine,
        get_media_compressor,
    )
except ImportError:
    from media_compressor import (
        CompressionPolicy,
        CompressionResult,
        DEFAULT_MAX_BYTES,
        MediaCompressorEngine,
        get_media_compressor,
    )


# ---------------------------------------------------------------------------
# Hardened Validation, Numeric, Path & ES3 Escaping Helpers
# ---------------------------------------------------------------------------

DEFAULT_OUT_W = 1080
DEFAULT_OUT_H = 1920
DEFAULT_SILENCE_THRESHOLD_DB = -34.0
DEFAULT_SILENCE_MIN_SEC = 0.75
DEFAULT_AUDIO_LUFS = -14.0
DEFAULT_AUDIO_TP_DBTP = -1.0
DEFAULT_MIN_SPATIAL_SEP_PX = 100


def _safe_finite(
    val: Any,
    default: float,
    min_val: Optional[float] = None,
    max_val: Optional[float] = None,
) -> float:
    """Convert to float, rejecting NaN/Inf/None/invalid values and clamping to optional bounds."""
    try:
        f = float(val)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(f):
        return default
    if min_val is not None and f < min_val:
        f = min_val
    if max_val is not None and f > max_val:
        f = max_val
    return f


def _safe_int(
    val: Any,
    default: int = 0,
    min_val: Optional[int] = None,
    max_val: Optional[int] = None,
) -> int:
    """Convert to int safely, rejecting NaN/Inf/N/A."""
    try:
        f = float(val)
        if not math.isfinite(f):
            return default
        i = int(round(f))
    except (TypeError, ValueError):
        return default
    if min_val is not None and i < min_val:
        i = min_val
    if max_val is not None and i > max_val:
        i = max_val
    return i


def _safe_div(num: float, den: float, default: float = 0.0) -> float:
    """Safe division guarding against zero, NaN, and Inf."""
    if not (math.isfinite(num) and math.isfinite(den)) or abs(den) <= 1e-12:
        return default
    res = num / den
    return res if math.isfinite(res) else default


def _validate_input_file(path_like: str | Path) -> Tuple[Optional[Path], str]:
    """Validate an input file path: reject empty, null bytes, traversal anomalies, or directories."""
    if path_like is None:
        return None, "Empty input path"
    raw = str(path_like).strip()
    if not raw:
        return None, "Empty input path"
    if "\x00" in raw:
        return None, "Invalid null byte in path"
    try:
        p = Path(raw).expanduser().resolve()
    except Exception as exc:
        return None, f"Invalid path '{raw}': {exc}"
    if not p.exists():
        return None, f"File not found: {p}"
    if not p.is_file():
        return None, f"Path is not a regular file: {p}"
    return p, ""


def _safe_filename_stem(name: str, fallback: str = "clip") -> str:
    """Sanitize a filename stem for safe temp/segment file creation."""
    stem = Path(str(name or fallback)).stem
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", stem).strip("._")
    if not cleaned or cleaned in (".", ".."):
        return fallback
    return cleaned[:48]


def _escape_concat_path(p: Path) -> str:
    """Escape a file path for FFmpeg concat demuxer `file '...'` syntax."""
    return p.resolve().as_posix().replace("'", "'\\''")


def _escape_es3_comment(text: Any, max_len: int = 100) -> str:
    """Sanitize text for a single-line // ExtendScript comment (prevents newline code injection)."""
    s = str(text or "")
    s = re.sub(r"[\r\n\u2028\u2029]+", " ", s).strip()
    return s[:max_len]


def _escape_es3_string(text: Any, max_len: int = 120) -> str:
    """Encode a Python value as an ASCII-safe ES3 string literal (escapes quotes, \\n, \\u2028, \\u2029)."""
    s = str(text or "")[:max_len]
    return json.dumps(s, ensure_ascii=True)


def _parse_silencedetect_stderr(stderr_text: str, default_min_dur: float = DEFAULT_SILENCE_MIN_SEC) -> List[Dict[str, float]]:
    """Pair silence_start and silence_end line-by-line without index desynchronization."""
    silences: List[Dict[str, float]] = []
    pending_start: Optional[float] = None
    for line in (stderr_text or "").splitlines():
        if "silence_start:" in line:
            m = re.search(r"silence_start:\s*([-+]?[0-9]*\.?[0-9]+)", line)
            if m:
                st = _safe_finite(m.group(1), -1.0, min_val=0.0)
                if st >= 0.0:
                    pending_start = st
        elif "silence_end:" in line and pending_start is not None:
            m = re.search(r"silence_end:\s*([-+]?[0-9]*\.?[0-9]+)", line)
            if m:
                en = _safe_finite(m.group(1), pending_start + default_min_dur, min_val=pending_start)
                silences.append({"start": round(pending_start, 3), "end": round(en, 3)})
            pending_start = None
    if pending_start is not None:
        silences.append({"start": round(pending_start, 3), "end": round(pending_start + default_min_dur, 3)})
    return silences


def prepare_input_video(
    input_video: str | Path,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    cache_dir: Optional[str | Path] = None,
    auto_compress: bool = True,
    on_event: Optional[Callable[[str, Dict[str, Any]], None]] = None,
) -> Tuple[Optional[Path], Dict[str, Any]]:
    """Validate input video and auto-compress via MediaCompressorEngine if > max_bytes (10 MB default).

    Strict subject preservation is enforced (`preserve_subject=True`, `yuv420p`, original aspect ratio).
    """
    src, err = _validate_input_file(input_video)
    if src is None:
        return None, {"ok": False, "error": err, "compressed": False}

    safe_max_bytes = _safe_int(max_bytes, DEFAULT_MAX_BYTES)
    if safe_max_bytes <= 0:
        safe_max_bytes = DEFAULT_MAX_BYTES
    else:
        safe_max_bytes = max(1024, safe_max_bytes)

    try:
        size_bytes = src.stat().st_size
    except OSError as exc:
        return None, {"ok": False, "error": f"Cannot stat input video: {exc}", "compressed": False}

    if size_bytes <= 0:
        return None, {"ok": False, "error": f"Input video is empty (0 bytes): {src}", "compressed": False}

    if not auto_compress or size_bytes <= safe_max_bytes:
        return src, {
            "ok": True,
            "source_path": str(src),
            "output_path": str(src),
            "compressed": False,
            "original_bytes": size_bytes,
            "output_bytes": size_bytes,
        }

    try:
        resolved_cache = Path(cache_dir).resolve() if cache_dir else (src.parent / ".compressed_cache")
        engine = get_media_compressor(cache_dir=resolved_cache)
        policy = CompressionPolicy(
            max_bytes=safe_max_bytes,
            target_ratio=0.88,
            preserve_subject=True,
        )
        res: CompressionResult = engine.ensure_under_limit(
            src,
            policy=policy,
            on_event=on_event,
        )
        info = res.to_dict()
    except Exception as exc:
        return None, {"ok": False, "error": f"Compression failed: {exc}", "compressed": False}
    if not res.ok or not res.output_path:
        return None, info
    out_p = Path(res.output_path)
    if not out_p.is_file():
        info["ok"] = False
        info["error"] = f"Compressed file missing: {out_p}"
        return None, info
    return out_p, info


# ---------------------------------------------------------------------------
# Environment Probing & Blueprint Planning
# ---------------------------------------------------------------------------

def probe_media_environment(
    input_video: str = "",
    *,
    auto_compress_over_10mb: bool = False,
    max_input_bytes: int = DEFAULT_MAX_BYTES,
    cache_dir: Optional[str | Path] = None,
    silence_threshold_db: float = DEFAULT_SILENCE_THRESHOLD_DB,
    silence_min_sec: float = DEFAULT_SILENCE_MIN_SEC,
) -> Dict[str, Any]:
    """Probe CLI media tools, Python vision/RTL libraries, and optional input video metadata."""
    has_ffmpeg = bool(shutil.which("ffmpeg"))
    has_ffprobe = bool(shutil.which("ffprobe"))

    def _has_mod(name: str) -> bool:
        try:
            return importlib.util.find_spec(name) is not None
        except Exception:
            return False

    py_libs = {
        "cv2": _has_mod("cv2"),
        "PIL": _has_mod("PIL"),
        "numpy": _has_mod("numpy"),
        "scipy": _has_mod("scipy"),
        "moviepy": _has_mod("moviepy"),
        "rembg": _has_mod("rembg"),
        "mediapipe": _has_mod("mediapipe"),
        "faster_whisper": _has_mod("faster_whisper"),
    }

    rtl_shaping = {"raqm": False, "fribidi": False, "harfbuzz": False}
    if py_libs["PIL"]:
        try:
            from PIL import features as pil_features
            for feat in ("raqm", "fribidi", "harfbuzz"):
                rtl_shaping[feat] = bool(pil_features.check(feat))
        except Exception:
            pass

    video_meta: Dict[str, Any] = {}
    silences: List[Dict[str, float]] = []
    probe_errors: List[str] = []
    compression_info: Optional[Dict[str, Any]] = None

    if input_video:
        if auto_compress_over_10mb:
            src_path, compression_info = prepare_input_video(
                input_video,
                max_bytes=max_input_bytes,
                cache_dir=cache_dir,
                auto_compress=True,
            )
            if src_path is None:
                probe_errors.append(str((compression_info or {}).get("error") or "compression failed"))
        else:
            src_path, path_err = _validate_input_file(input_video)
            if src_path is None:
                probe_errors.append(path_err)

        if src_path is not None:
            if has_ffprobe:
                try:
                    p = subprocess.run(
                        [
                            "ffprobe", "-v", "error", "-print_format", "json",
                            "-show_format", "-show_streams", str(src_path),
                        ],
                        capture_output=True, text=True, timeout=15,
                    )
                    if p.returncode == 0 and p.stdout.strip():
                        data = json.loads(p.stdout)
                        streams = data.get("streams") or []
                        v_stream = next((s for s in streams if s.get("codec_type") == "video"), {})
                        a_stream = next((s for s in streams if s.get("codec_type") == "audio"), {})
                        dur = _safe_finite((data.get("format") or {}).get("duration") or v_stream.get("duration"), 0.0, min_val=0.0)
                        video_meta = {
                            "path": str(src_path),
                            "size_bytes": src_path.stat().st_size,
                            "width": _safe_int(v_stream.get("width"), 0, min_val=0),
                            "height": _safe_int(v_stream.get("height"), 0, min_val=0),
                            "sample_aspect_ratio": str(v_stream.get("sample_aspect_ratio") or "1:1"),
                            "display_aspect_ratio": str(v_stream.get("display_aspect_ratio") or ""),
                            "codec": str(v_stream.get("codec_name") or ""),
                            "fps": str(v_stream.get("r_frame_rate") or ""),
                            "duration_sec": dur,
                            "audio_codec": str(a_stream.get("codec_name") or ""),
                            "audio_sample_rate": _safe_int(a_stream.get("sample_rate"), 0, min_val=0),
                        }
                    else:
                        probe_errors.append((p.stderr or "ffprobe failed").strip()[:240])
                except Exception as exc:
                    probe_errors.append(f"ffprobe error: {exc}")
            if has_ffmpeg:
                try:
                    s_db = _safe_finite(silence_threshold_db, DEFAULT_SILENCE_THRESHOLD_DB, min_val=-90.0, max_val=0.0)
                    s_min = _safe_finite(silence_min_sec, DEFAULT_SILENCE_MIN_SEC, min_val=0.1, max_val=10.0)
                    p = subprocess.run(
                        [
                            "ffmpeg", "-i", str(src_path),
                            "-af", f"silencedetect=noise={s_db:.1f}dB:d={s_min:.2f}",
                            "-f", "null", "-",
                        ],
                        capture_output=True, text=True, timeout=20,
                    )
                    silences = _parse_silencedetect_stderr(p.stderr, default_min_dur=s_min)
                except Exception as exc:
                    probe_errors.append(f"silencedetect error: {exc}")

    out: Dict[str, Any] = {
        "ffmpeg": has_ffmpeg,
        "ffprobe": has_ffprobe,
        "python_libs": py_libs,
        "rtl_shaping": rtl_shaping,
        "video_meta": video_meta,
        "silences_gt_0_75s": silences,
        "preserve_full_speech": len(silences) == 0,
        "errors": probe_errors,
    }
    if compression_info is not None:
        out["input_compression"] = compression_info
    return out


def build_viral_reel_plan(
    goal: str,
    workspace: str,
    duration_sec: int = 30,
    input_video: str = "",
) -> Dict[str, Any]:
    """Generate a high-retention 9:16 viral reel montage blueprint with A/B-roll & cutout routing."""
    dur_safe = _safe_finite(duration_sec, 30.0, min_val=5.0, max_val=600.0)
    mgr = OfflineModelManager(workspace)
    cutout_model = mgr.select_best_for_role("character_cutout")
    hq_cutout = mgr.select_best_for_role("high_quality_cutout")
    tracker = mgr.select_best_for_role("object_tracking")
    captions_model = mgr.select_best_for_role("word_captions")
    env_probe = probe_media_environment(input_video=input_video, auto_compress_over_10mb=bool(input_video))

    active_cutout_strategy = (
        f"neural:{cutout_model['id']}"
        if cutout_model.get("installed")
        else "opencv_lab_floodfill_ema_0.65_0.35"
    )

    timeline: List[Dict[str, Any]] = [
        {
            "segment": 1,
            "start_sec": 0.0,
            "end_sec": 3.0,
            "track": "A-ROLL",
            "purpose": "Scroll-Stopping Hook",
            "camera_motion": "top_anchored_punch_in_1.00x_to_1.16x (y1=0)",
            "cutout_layer": {
                "enabled": True,
                "z_stack": [
                    "background_graded_plate",
                    "kinetic_215px_headline_behind_subject_ease_out_expo",
                    "ema_smoothed_character_alpha_matte",
                    "chest_zone_captions_and_top_8px_gold_progress_bar",
                ],
                "model": cutout_model["id"],
                "strategy": active_cutout_strategy,
            },
            "caption_style": "bold_pop_highlight_word",
            "sfx": "air_whoosh_and_sub_impact",
        },
        {
            "segment": 2,
            "start_sec": 3.0,
            "end_sec": 7.5,
            "track": "B-ROLL",
            "purpose": "Pattern Interrupt #1 — Dark Slate Vector Proof",
            "transition_in": "0.16s horizontal whip-pan blur + air whoosh",
            "camera_motion": "smooth_scale_1.0_to_1.06 + subtle_shake",
            "overlay_icons": ["pulsing_gold_pin", "stat_counter_hud_card"],
            "audio": "A-roll voiceover continues uninterrupted (J-cut 0.25s)",
            "sfx": "pop_click_accent",
        },
        {
            "segment": 3,
            "start_sec": 7.5,
            "end_sec": 13.0,
            "track": "A-ROLL",
            "purpose": "Core Value Delivery (Speech-Intact Punch-Ins)",
            "camera_motion": "alternating top-anchored 100% / 114% punch-ins every 2.5s",
            "cutout_layer": {
                "enabled": True,
                "z_stack": ["dimmed_bg", "animated_icon_callout_behind_head", "ema_smoothed_character_alpha_matte"],
                "model": cutout_model["id"],
                "strategy": active_cutout_strategy,
            },
            "caption_style": "word_by_word_synced_chest_safe_zone",
        },
        {
            "segment": 4,
            "start_sec": 13.0,
            "end_sec": 21.0,
            "track": "B-ROLL",
            "purpose": "Montage Sequence (Rapid 1.5s–2.0s Rhythm Cuts)",
            "transition_in": "0.16s horizontal whip-pan blur",
            "camera_motion": "whip_pan_transition + speed_ramp_140pct",
            "overlay_icons": ["anti_scam_shield", "rising_pillars_chart"],
            "sfx": "whip_swish_and_beat_drop",
        },
        {
            "segment": 5,
            "start_sec": 21.0,
            "end_sec": float(max(22.0, dur_safe)),
            "track": "A-ROLL",
            "purpose": "Payoff & Upper HUD CTA",
            "camera_motion": "smooth_pullback_to_100pct",
            "cutout_layer": {
                "enabled": True,
                "z_stack": ["dark_slate_gradient_bg", "cta_kinetic_anchor_word", "ema_smoothed_character_alpha_matte"],
                "model": hq_cutout["id"],
                "strategy": active_cutout_strategy,
            },
            "caption_style": "upper_cta_hud_and_chest_highlight",
        },
    ]

    return {
        "format": f"9:16 Vertical Viral Reel ({DEFAULT_OUT_W}x{DEFAULT_OUT_H} @ 30fps/60fps)",
        "goal": str(goal or ""),
        "safe_zones_px": {
            "top_progress_bar_height": 8,
            "upper_hud_y_range": [125, 195],
            "headline_y_range": [310, 440],
            "chest_captions_y_range": [1480, 1650],
            "min_spatial_separation_px": DEFAULT_MIN_SPATIAL_SEP_PX,
            "top_anchored_zoom_origin_y": 0,
        },
        "retention_rules": {
            "hook_window_sec": 3.0,
            "pattern_interrupt_every_sec": 2.5,
            "whip_pan_duration_sec": 0.16,
            "silence_trim_threshold_db": DEFAULT_SILENCE_THRESHOLD_DB,
            "silence_min_duration_sec": DEFAULT_SILENCE_MIN_SEC,
            "audio_lufs_target": DEFAULT_AUDIO_LUFS,
            "audio_true_peak_dbtp": DEFAULT_AUDIO_TP_DBTP,
            "audio_sample_rate_hz": 48000,
        },
        "cutout_pipeline": {
            "active_strategy": active_cutout_strategy,
            "lab_fallback_spec": {
                "color_space": "CIE_LAB",
                "l_weight": 0.65,
                "l_threshold": 152,
                "dist_threshold": 24.0,
                "connected_components_borders": ["top", "left", "right"],
                "gaussian_feather_kernel": [7, 7],
                "temporal_ema_weights": [0.65, 0.35],
            },
        },
        "roll_definitions": {
            "A_ROLL": "Primary speaker/subject footage carrying core narrative & voiceover; top-anchored 1.00x-1.16x punch-ins keep head clear of upper HUD cards.",
            "B_ROLL": "Full-screen Dark Slate vector cutaways, charts, UI demos & animated icons connected by 0.16s whip-pan blurs over continuous A-roll audio.",
            "CUTOUT_Z_STACK": "4-layer depth composite: [1] Graded Background -> [2] 215px Kinetic Text Behind Subject -> [3] EMA-Smoothed Character Alpha Matte -> [4] Chest Captions & Top 8px Gold Progress Bar.",
        },
        "routed_models": {
            "character_cutout_video": {"id": cutout_model["id"], "installed": cutout_model["installed"]},
            "portrait_hq_cutout": {"id": hq_cutout["id"], "installed": hq_cutout["installed"]},
            "mask_tracker": {"id": tracker["id"], "installed": tracker["installed"]},
            "word_level_captions": {"id": captions_model["id"], "installed": captions_model["installed"]},
        },
        "environment_probe": env_probe,
        "timeline": timeline,
    }


def generate_lab_cutout_renderer_py(goal: str, input_video: str = "") -> str:
    """Generate a ready-to-run Python OpenCV/Pillow/FFmpeg 9:16 viral reel renderer with LAB EMA cutout + QA sheet."""
    safe_goal = json.dumps(str(goal or "")[:120], ensure_ascii=True)
    safe_in = json.dumps(str(input_video or "input_video.mp4"), ensure_ascii=True)
    return f'''"""Orion ADK Viral Reel Renderer — 9:16 Text-Behind-Subject + LAB/EMA Cutout + QA Contact Sheet."""

from __future__ import annotations

import math
import subprocess
from pathlib import Path

GOAL = {safe_goal}
DEFAULT_INPUT = {safe_in}
OUT_W, OUT_H, FPS = 1080, 1920, 30


def ease_out_expo(t: float) -> float:
    if not math.isfinite(t):
        return 0.0
    return 1.0 if t >= 1.0 else 1.0 - math.pow(2.0, -10.0 * max(0.0, t))


def extract_lab_foreground_matte(frame_bgr, prev_matte=None):
    """Zero-dependency CIE LAB border flood-fill + 7x7 Gaussian feather + temporal EMA (0.65 / 0.35)."""
    import cv2
    import numpy as np

    h, w = frame_bgr.shape[:2]
    lab = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    patch_l = lab[min(10, h - 1):min(80, h), min(10, w - 1):min(120, w)].reshape(-1, 3)
    patch_r = lab[min(10, h - 1):min(80, h), max(0, w - 120):max(1, w - 10)].reshape(-1, 3)
    wall_med = np.median(np.vstack([patch_l, patch_r]), axis=0)

    diff = lab - wall_med
    dist = np.sqrt((0.65 * diff[:, :, 0]) ** 2 + diff[:, :, 1] ** 2 + diff[:, :, 2] ** 2)
    bg_cand = ((dist < 24.0) & (lab[:, :, 0] > 152.0)).astype(np.uint8)

    num_labels, labels = cv2.connectedComponents(bg_cand, connectivity=8)
    border_labels = set(np.unique(labels[0, :]).tolist())
    border_labels.update(np.unique(labels[:, 0]).tolist())
    border_labels.update(np.unique(labels[:, -1]).tolist())
    border_labels.discard(0)

    bg_mask = np.isin(labels, list(border_labels)).astype(np.uint8) * 255
    fg_mask = cv2.bitwise_not(bg_mask)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_OPEN, kernel)
    fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_CLOSE, kernel)
    matte = cv2.GaussianBlur(fg_mask.astype(np.float32) / 255.0, (7, 7), 0)

    if prev_matte is not None and prev_matte.shape == matte.shape:
        matte = 0.65 * matte + 0.35 * prev_matte
    return np.clip(np.nan_to_num(matte, nan=0.0, posinf=1.0, neginf=0.0), 0.0, 1.0)


def top_anchored_zoom(frame_bgr, zoom: float):
    """Top-anchored (y1=0) A-roll punch-in so the speaker head clears upper HUD cards (Y=125..310)."""
    import cv2

    if not math.isfinite(zoom) or zoom <= 1.001:
        return cv2.resize(frame_bgr, (OUT_W, OUT_H), interpolation=cv2.INTER_AREA)
    h, w = frame_bgr.shape[:2]
    cw, ch = max(2, int(w / zoom)), max(2, int(h / zoom))
    x1 = max(0, (w - cw) // 2)
    y1 = 0
    crop = frame_bgr[y1:y1 + ch, x1:x1 + cw]
    return cv2.resize(crop, (OUT_W, OUT_H), interpolation=cv2.INTER_CUBIC)


def master_audio_ebu_r128(input_mp4: Path, output_mp4: Path) -> bool:
    """Master audio to EBU R128 -14.0 LUFS, -1.0 dBTP, 48kHz stereo."""
    proc = subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(input_mp4),
            "-c:v", "copy",
            "-af", "loudnorm=I=-14.0:TP=-1.0:LRA=11,alimiter=limit=0.89:level=disabled:attack=3:release=50",
            "-ar", "48000", "-ac", "2", "-c:a", "aac", "-b:a", "192k",
            str(output_mp4),
        ],
        capture_output=True, text=True, check=False,
    )
    return proc.returncode == 0 and output_mp4.exists()


if __name__ == "__main__":
    print(f"Orion ADK Viral Reel Renderer ready | Goal: {{GOAL}} | Input: {{DEFAULT_INPUT}}")
'''


def generate_ae_viral_reel_jsx(goal: str) -> str:
    """Generate strict ES3 After Effects ExtendScript with 3D Null top-anchored zoom rig & text-behind-subject matte."""
    safe_comment = _escape_es3_comment(goal, max_len=100)
    safe_headline = _escape_es3_string(str(goal or "").upper(), max_len=36)
    return (
        "// Orion ADK Viral Reel Engine — Strict ES3 9:16 Text-Behind-Subject & A/B-Roll AE Comp\n"
        f"// Brief: {safe_comment}\n"
        "(function () {\n"
        "  app.beginUndoGroup('Orion Viral Reel 9x16');\n"
        "  var comp = app.project.items.addComp('Orion_Viral_Reel_1080x1920', 1080, 1920, 1.0, 30.0, 30);\n"
        "  var bg = comp.layers.addSolid([0.055, 0.063, 0.086], '1_Background_Dark_Slate', 1080, 1920, 1.0, 30.0);\n"
        "  var zoomRig = comp.layers.addNull(30.0);\n"
        "  zoomRig.name = 'Top_Anchored_Zoom_Rig';\n"
        "  zoomRig.threeDLayer = true;\n"
        "  zoomRig.transform.anchorPoint.setValue([540, 0, 0]);\n"
        "  zoomRig.transform.position.setValue([540, 0, 0]);\n"
        "  zoomRig.transform.scale.setValueAtTime(0.0, [100, 100, 100]);\n"
        "  zoomRig.transform.scale.setValueAtTime(1.2, [116, 116, 100]);\n"
        f"  var behindTxt = comp.layers.addText({safe_headline});\n"
        "  behindTxt.name = '2_Kinetic_Text_Behind_Subject';\n"
        "  behindTxt.transform.position.setValue([540, 620]);\n"
        "  var cutoutGuide = comp.layers.addSolid([0.95, 0.72, 0.06], '3_Character_Cutout_Track_Matte', 1080, 1920, 1.0, 30.0);\n"
        "  cutoutGuide.transform.opacity.setValue(30);\n"
        "  cutoutGuide.parent = zoomRig;\n"
        "  var captions = comp.layers.addText('CHEST SAFE ZONE CAPTIONS');\n"
        "  captions.name = '4_Foreground_Chest_Captions_Y1480';\n"
        "  captions.transform.position.setValue([540, 1480]);\n"
        "  var progressBar = comp.layers.addSolid([1.0, 0.84, 0.22], '5_Top_8px_Gold_Progress_Bar', 1080, 8, 1.0, 30.0);\n"
        "  progressBar.transform.position.setValue([540, 4]);\n"
        "  app.endUndoGroup();\n"
        "})();\n"
    )


def generate_premiere_assembly_jsx(goal: str) -> str:
    """Generate strict ES3 Premiere Pro ExtendScript for organized bins & timecoded A/B-roll beat markers."""
    safe_comment = _escape_es3_comment(goal, max_len=100)
    safe_goal = _escape_es3_string(goal, max_len=80)
    return (
        "// Orion ADK Viral Reel Engine — Strict ES3 Premiere Pro Assembly & Beat Markers\n"
        f"// Brief: {safe_comment}\n"
        "(function () {\n"
        "  var root = app.project.rootItem;\n"
        "  var bins = ['02_Source_Footage', '03_Audio', '04_Graphics_and_Assets'];\n"
        "  for (var i = 0; i < bins.length; i++) {\n"
        "    root.createBin(bins[i]);\n"
        "  }\n"
        "  var seq = app.project.activeSequence;\n"
        "  if (seq && seq.markers) {\n"
        "    var beats = [\n"
        "      { t: 0.0, name: 'Beat 1 — A-ROLL Hook + Text Behind Subject' },\n"
        "      { t: 3.0, name: 'Beat 2 — B-ROLL Pattern Interrupt (0.16s Whip Pan)' },\n"
        "      { t: 7.5, name: 'Beat 3 — A-ROLL Core Value Top-Anchored Punch-In' },\n"
        "      { t: 13.0, name: 'Beat 4 — B-ROLL Rapid Montage Cutaways' },\n"
        "      { t: 21.0, name: 'Beat 5 — A-ROLL Payoff & Upper HUD CTA' }\n"
        "    ];\n"
        "    for (var b = 0; b < beats.length; b++) {\n"
        "      var m = seq.markers.createMarker(beats[b].t);\n"
        "      m.name = beats[b].name;\n"
        f"      m.comments = {safe_goal};\n"
        "    }\n"
        "  }\n"
        "})();\n"
    )


def package_montage_bundle(out_dir: Path, files: List[Path], zip_name: str = "montage_scripts.zip") -> Path:
    """Package generated AE/Premiere/Python montage scripts and storyboard into a downloadable ZIP bundle."""
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_zip_name = Path(str(zip_name or "montage_scripts.zip")).name
    if not safe_zip_name.endswith(".zip"):
        safe_zip_name += ".zip"
    zip_path = out_dir / safe_zip_name
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fp in files:
            try:
                rfp = Path(fp).resolve()
                if rfp.exists() and rfp.is_file():
                    zf.write(rfp, arcname=rfp.name)
            except Exception:
                continue
    return zip_path


# ---------------------------------------------------------------------------
# Typography & Arabic RTL Shaping
# ---------------------------------------------------------------------------

_ARABIC_UNSAFE_GLYPHS = str.maketrans({"(": " ", ")": " ", "[": " ", "]": " ", "✓": "•", "✕": "×"})
_FONT_CMAP_CACHE: Dict[str, Optional[set]] = {}


def _get_font_cmap(font_path: str) -> Optional[set]:
    if not font_path:
        return None
    if font_path in _FONT_CMAP_CACHE:
        return _FONT_CMAP_CACHE[font_path]
    cmap_set: Optional[set] = None
    try:
        from fontTools.ttLib import TTFont  # type: ignore
        tt = TTFont(font_path)
        cmap = tt.getBestCmap()
        if cmap:
            cmap_set = set(cmap.keys())
    except Exception:
        cmap_set = None
    _FONT_CMAP_CACHE[font_path] = cmap_set
    return cmap_set


def _find_bold_font(prefer_arabic: bool = False) -> str:
    """Locate a crisp bold TrueType font supporting both reshaped Arabic Presentation Forms-B & Latin."""
    if prefer_arabic:
        candidates = [
            r"C:\Windows\Fonts\arialbd.ttf",
            r"C:\Windows\Fonts\tahomabd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Bold.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf",
        ]
    else:
        candidates = [
            r"C:\Windows\Fonts\segoeuib.ttf",
            r"C:\Windows\Fonts\arialbd.ttf",
            r"C:\Windows\Fonts\bahnschrift.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
            "/system/fonts/Roboto-Bold.ttf",
        ]
    for c in candidates:
        if Path(c).exists():
            return c
    return ""


def _shape_text(text: str, font_path: str = "") -> str:
    """Sanitize unsupported Arabic fallback glyphs and shape Arabic RTL text via arabic_reshaper + python-bidi."""
    s = str(text or "")
    has_ar = any("\u0600" <= ch <= "\u06FF" for ch in s)
    if has_ar:
        s = re.sub(r"\s{2,}", " ", s.translate(_ARABIC_UNSAFE_GLYPHS)).strip()
        try:
            import arabic_reshaper
            from bidi.algorithm import get_display
            s = get_display(arabic_reshaper.reshape(s))
        except Exception:
            pass
    cmap = _get_font_cmap(font_path)
    if cmap is not None and s:
        fallbacks = {"·": "-", "—": "-", "•": "-", "✓": "+", "✕": "x"}
        out_chars: List[str] = []
        for ch in s:
            if ord(ch) in cmap or ch.isspace():
                out_chars.append(ch)
            elif ch in fallbacks and ord(fallbacks[ch]) in cmap:
                out_chars.append(fallbacks[ch])
        s = re.sub(r"\s{2,}", " ", "".join(out_chars)).strip()
    return s


# ---------------------------------------------------------------------------
# Stream Probing & Audio SFX Synthesis
# ---------------------------------------------------------------------------

def _probe_video_stream_info(video_path: Path) -> Dict[str, Any]:
    """Probe width, height, SAR, baked square-pixel dimensions, fps, and duration via ffprobe."""
    info: Dict[str, Any] = {
        "ok": False,
        "width": 0,
        "height": 0,
        "sar": "1:1",
        "sar_num": 1,
        "sar_den": 1,
        "is_non_square_sar": False,
        "baked_width": 0,
        "baked_height": 0,
        "fps": 30.0,
        "duration_sec": 0.0,
        "error": "",
    }
    if not shutil.which("ffprobe"):
        info["error"] = "ffprobe not found"
        return info
    vp, err = _validate_input_file(video_path)
    if vp is None:
        info["error"] = err
        return info
    try:
        p = subprocess.run(
            [
                "ffprobe", "-v", "error", "-print_format", "json",
                "-show_format", "-show_streams", str(vp),
            ],
            capture_output=True, text=True, timeout=15,
        )
        if p.returncode != 0 or not p.stdout.strip():
            info["error"] = (p.stderr or "ffprobe returned empty output").strip()[:300]
            return info
        data = json.loads(p.stdout)
        streams = data.get("streams") or []
        v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
        if not v_stream:
            info["error"] = "No video stream found"
            return info
        w = _safe_int(v_stream.get("width"), 0, min_val=0)
        h = _safe_int(v_stream.get("height"), 0, min_val=0)
        sar_str = str(v_stream.get("sample_aspect_ratio") or "1:1").strip()
        sar_num, sar_den = 1, 1
        if ":" in sar_str:
            parts = sar_str.split(":", 1)
            n = _safe_int(parts[0], 0, min_val=0)
            d = _safe_int(parts[1], 0, min_val=0)
            if n > 0 and d > 0:
                sar_num, sar_den = n, d
        is_non_square = (sar_num != sar_den)
        if w > 0 and is_non_square:
            baked_w = max(2, int(_safe_div(w * sar_num, sar_den, float(w)) // 2) * 2)
        else:
            baked_w = max(2, (w // 2) * 2) if w > 0 else 0
        baked_h = max(2, (h // 2) * 2) if h > 0 else 0

        fps_str = str(v_stream.get("r_frame_rate") or v_stream.get("avg_frame_rate") or "30/1").strip()
        fps = 30.0
        if "/" in fps_str:
            fn_s, fd_s = fps_str.split("/", 1)
            fn = _safe_finite(fn_s, 30.0)
            fd = _safe_finite(fd_s, 1.0)
            if fd > 0:
                fps = _safe_div(fn, fd, 30.0)
        else:
            fps = _safe_finite(fps_str, 30.0)
        if not math.isfinite(fps) or fps <= 1.0 or fps > 120.0:
            fps = 30.0

        dur = _safe_finite((data.get("format") or {}).get("duration") or v_stream.get("duration"), 0.0, min_val=0.0)
        info.update({
            "ok": w > 0 and h > 0,
            "width": w,
            "height": h,
            "sar": sar_str,
            "sar_num": sar_num,
            "sar_den": sar_den,
            "is_non_square_sar": is_non_square,
            "baked_width": baked_w,
            "baked_height": baked_h,
            "fps": fps,
            "duration_sec": dur,
        })
    except Exception as exc:
        info["error"] = str(exc)
    return info


def _synthesize_viral_sfx_and_mix(
    source_video: Path,
    mixed_wav_out: Path,
    duration_sec: float,
    beat_times: List[float],
) -> bool:
    """Extract original speech audio and mix real viral SFX (whooshes, sub-hits, pops) + subtle synth bed."""
    import wave
    import numpy as np

    dur = _safe_finite(duration_sec, 10.0, min_val=0.5, max_val=3600.0)
    sr = 48000
    n_samples = max(sr // 2, int(round(dur * sr)))
    mixed_wav_out.parent.mkdir(parents=True, exist_ok=True)
    orig_wav = mixed_wav_out.with_suffix(".orig.wav")

    # 1. Extract original speech track (keep 100% intact)
    orig = np.zeros((n_samples, 2), dtype=np.float32)
    try:
        if shutil.which("ffmpeg"):
            proc = subprocess.run(
                [
                    "ffmpeg", "-loglevel", "error", "-y", "-i", str(source_video),
                    "-t", f"{dur:.3f}", "-vn", "-ac", "2", "-ar", str(sr),
                    "-c:a", "pcm_s16le", str(orig_wav),
                ],
                capture_output=True, text=True, timeout=30,
            )
            if proc.returncode == 0 and orig_wav.exists() and orig_wav.stat().st_size > 44:
                with wave.open(str(orig_wav), "rb") as wf:
                    n_ch = max(1, wf.getnchannels())
                    raw_frames = wf.readframes(wf.getnframes())
                arr = np.frombuffer(raw_frames, dtype=np.int16).astype(np.float32) / 32768.0
                if arr.size > 0:
                    if n_ch >= 2:
                        usable = (arr.size // n_ch) * n_ch
                        arr = arr[:usable].reshape(-1, n_ch)[:, :2]
                    else:
                        arr = np.stack([arr, arr], axis=1)
                    copy_n = min(n_samples, arr.shape[0])
                    orig[:copy_n] = np.nan_to_num(arr[:copy_n], nan=0.0, posinf=1.0, neginf=-1.0)
    except Exception:
        pass
    finally:
        try:
            orig_wav.unlink(missing_ok=True)
        except Exception:
            pass

    t = np.arange(n_samples, dtype=np.float32) / sr
    sfx = np.zeros((n_samples, 2), dtype=np.float32)

    # 2. Subtle warm 116 BPM ambient synth bed (-21 dB under voiceover)
    beat_hz = 116.0 / 60.0
    pulse = 0.55 + 0.45 * np.sin(2.0 * np.pi * beat_hz * t)
    bed = (
        0.028 * np.sin(2.0 * np.pi * 110.0 * t)
        + 0.020 * np.sin(2.0 * np.pi * 164.81 * t)
        + 0.012 * np.sin(2.0 * np.pi * 220.0 * t)
    ) * pulse
    sfx[:, 0] += bed
    sfx[:, 1] += bed

    rng = np.random.default_rng(42)

    def _bandpass_fft(sig: np.ndarray, lo_hz: float, hi_hz: float) -> np.ndarray:
        if len(sig) < 4:
            return sig
        spec = np.fft.rfft(sig)
        freqs = np.fft.rfftfreq(len(sig), d=1.0 / sr)
        mask = (freqs >= lo_hz) & (freqs <= hi_hz)
        spec[~mask] = 0
        return np.fft.irfft(spec, n=len(sig)).astype(np.float32)

    def _add_sub_hit(at_sec: float, gain: float = 0.42) -> None:
        if not math.isfinite(at_sec):
            return
        i0 = max(0, int(at_sec * sr))
        ln = min(int(0.45 * sr), n_samples - i0)
        if ln <= 1:
            return
        tt = np.arange(ln, dtype=np.float32) / sr
        freq = 92.0 * np.exp(-5.5 * tt) + 38.0
        phase = 2.0 * np.pi * np.cumsum(freq) / sr
        env = np.exp(-6.2 * tt) * np.minimum(1.0, tt / 0.008)
        sig = (gain * np.sin(phase) * env).astype(np.float32)
        sfx[i0:i0 + ln, 0] += sig
        sfx[i0:i0 + ln, 1] += sig

    def _add_whoosh(at_sec: float, gain: float = 0.28) -> None:
        if not math.isfinite(at_sec):
            return
        i0 = max(0, int((at_sec - 0.14) * sr))
        ln = min(int(0.32 * sr), n_samples - i0)
        if ln <= 4:
            return
        tt = np.arange(ln, dtype=np.float32) / sr
        noise = rng.standard_normal(ln).astype(np.float32)
        noise = _bandpass_fft(noise, 350.0, 2600.0)
        peak = float(np.max(np.abs(noise))) if noise.size else 0.0
        if not math.isfinite(peak) or peak <= 1e-8:
            return
        noise = noise / peak
        denom = max(1e-4, float(tt[-1]))
        env = np.maximum(0.0, np.sin(np.pi * tt / denom)) ** 1.6
        sig = (gain * noise * env).astype(np.float32)
        sfx[i0:i0 + ln, 0] += sig * 0.95
        sfx[i0:i0 + ln, 1] += sig * 1.05

    def _add_pop(at_sec: float, gain: float = 0.20) -> None:
        if not math.isfinite(at_sec):
            return
        i0 = max(0, int(at_sec * sr))
        ln = min(int(0.09 * sr), n_samples - i0)
        if ln <= 1:
            return
        tt = np.arange(ln, dtype=np.float32) / sr
        freq = 650.0 + 1800.0 * (tt / 0.09)
        phase = 2.0 * np.pi * np.cumsum(freq) / sr
        env = np.exp(-32.0 * tt)
        sig = (gain * np.sin(phase) * env).astype(np.float32)
        sfx[i0:i0 + ln, 0] += sig
        sfx[i0:i0 + ln, 1] += sig

    _add_sub_hit(0.05, 0.42)
    for bt in beat_times:
        bt_f = _safe_finite(bt, -1.0)
        if 0.2 < bt_f < dur - 0.2:
            _add_whoosh(bt_f, 0.28)
            _add_sub_hit(bt_f, 0.30)
            _add_pop(bt_f + 0.25, 0.18)

    mix = np.clip(np.nan_to_num(orig * 1.05 + sfx, nan=0.0, posinf=0.96, neginf=-0.96), -0.96, 0.96)
    pcm = (mix * 32767.0).astype(np.int16)
    with wave.open(str(mixed_wav_out), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return mixed_wav_out.exists()


# ---------------------------------------------------------------------------
# Video Content Analysis
# ---------------------------------------------------------------------------

def analyze_video_content(
    input_video: str,
    out_dir: Path,
    *,
    auto_compress_over_10mb: bool = True,
    max_input_bytes: int = DEFAULT_MAX_BYTES,
) -> Dict[str, Any]:
    """Perform real acoustic & visual inspection of an uploaded video (SAR-normalized, >10MB safe & cv2-optional)."""
    import wave
    try:
        import cv2  # type: ignore
    except ImportError:
        cv2 = None  # type: ignore
    import numpy as np
    from PIL import Image

    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    src, comp_info = prepare_input_video(
        input_video,
        max_bytes=max_input_bytes,
        cache_dir=out_dir / ".compressed_cache",
        auto_compress=auto_compress_over_10mb,
    )
    if src is None:
        return {"ok": False, "error": comp_info.get("error", "video not found"), "input_compression": comp_info}

    sinfo = _probe_video_stream_info(src)
    fps = _safe_finite(sinfo.get("fps"), 30.0, min_val=1.0, max_val=120.0)
    dur = round(_safe_finite(sinfo.get("duration_sec"), 10.0, min_val=0.1), 2)
    w = _safe_int(sinfo.get("baked_width") or sinfo.get("width"), 1080, min_val=2)
    h = _safe_int(sinfo.get("baked_height") or sinfo.get("height"), 1920, min_val=2)
    n_frames = max(1, int(round(dur * fps)))

    thumbs: List[np.ndarray] = []
    luma_vals: List[float] = []
    fg_ratios: List[float] = []

    use_ffmpeg_decode = bool(sinfo.get("is_non_square_sar")) or (cv2 is None)
    if use_ffmpeg_decode and shutil.which("ffmpeg"):
        sample_ts = [round(i * max(0.1, dur - 0.1) / 5.0, 2) for i in range(6)]
        vf_thumb = "scale=w=trunc(iw*sar/2)*2:h=ih,setsar=1,scale=180:320:force_original_aspect_ratio=increase,crop=180:320"
        for ts in sample_ts:
            pr = subprocess.run(
                [
                    "ffmpeg", "-loglevel", "error", "-ss", f"{ts:.2f}", "-i", str(src),
                    "-frames:v", "1", "-vf", vf_thumb, "-f", "rawvideo", "-pix_fmt", "bgr24", "-",
                ],
                capture_output=True, timeout=15,
            )
            if pr.returncode == 0 and len(pr.stdout) >= 180 * 320 * 3:
                th = np.frombuffer(pr.stdout[: 180 * 320 * 3], dtype=np.uint8).reshape((320, 180, 3)).copy()
                thumbs.append(th)
                if cv2 is not None:
                    lab = cv2.cvtColor(th, cv2.COLOR_BGR2LAB).astype(np.float32)
                    lm = float(np.mean(lab[:, :, 0]))
                    if math.isfinite(lm):
                        luma_vals.append(lm)
                    pl = lab[2:22, 2:30].reshape(-1, 3)
                    pr_p = lab[2:22, 150:178].reshape(-1, 3)
                    wall = np.median(np.vstack([pl, pr_p]), axis=0)
                    dist = np.sqrt((0.65 * (lab[:, :, 0] - wall[0])) ** 2 + (lab[:, :, 1] - wall[1]) ** 2 + (lab[:, :, 2] - wall[2]) ** 2)
                    bg = (dist < 25.0) & (lab[:, :, 0] > 148.0)
                    fg_r = float(1.0 - np.mean(bg))
                    if math.isfinite(fg_r):
                        fg_ratios.append(round(fg_r, 3))
                else:
                    luma = 0.114 * th[:, :, 0] + 0.587 * th[:, :, 1] + 0.299 * th[:, :, 2]
                    lm = float(np.mean(luma))
                    if math.isfinite(lm):
                        luma_vals.append(lm)
                    fg_ratios.append(0.65)
    elif cv2 is not None:
        cap = cv2.VideoCapture(str(src))
        try:
            if not cap.isOpened():
                return {"ok": False, "error": "cannot open video"}
            fps = _safe_finite(cap.get(cv2.CAP_PROP_FPS), fps, min_val=1.0, max_val=120.0)
            n_frames = _safe_int(cap.get(cv2.CAP_PROP_FRAME_COUNT), n_frames, min_val=1)
            w = _safe_int(cap.get(cv2.CAP_PROP_FRAME_WIDTH), w, min_val=2)
            h = _safe_int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT), h, min_val=2)
            dur = round(_safe_div(float(n_frames), fps, dur), 2)
            sample_idxs = [int(round(i * max(0, n_frames - 1) / 5.0)) for i in range(6)]
            for idx in sample_idxs:
                cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
                ok, fr = cap.read()
                if not ok or fr is None:
                    continue
                th = cv2.resize(fr, (180, 320), interpolation=cv2.INTER_AREA)
                thumbs.append(th)
                lab = cv2.cvtColor(th, cv2.COLOR_BGR2LAB).astype(np.float32)
                lm = float(np.mean(lab[:, :, 0]))
                if math.isfinite(lm):
                    luma_vals.append(lm)
                pl = lab[2:22, 2:30].reshape(-1, 3)
                pr_p = lab[2:22, 150:178].reshape(-1, 3)
                wall = np.median(np.vstack([pl, pr_p]), axis=0)
                dist = np.sqrt((0.65 * (lab[:, :, 0] - wall[0])) ** 2 + (lab[:, :, 1] - wall[1]) ** 2 + (lab[:, :, 2] - wall[2]) ** 2)
                bg = (dist < 25.0) & (lab[:, :, 0] > 148.0)
                fg_r = float(1.0 - np.mean(bg))
                if math.isfinite(fg_r):
                    fg_ratios.append(round(fg_r, 3))
        finally:
            cap.release()

    kf_sheet = out_dir / "analysis_keyframes.png"
    if thumbs:
        while len(thumbs) < 6:
            thumbs.append(thumbs[-1])
        sheet = np.vstack([np.hstack(thumbs[:3]), np.hstack(thumbs[3:6])])
        if cv2 is not None:
            cv2.imwrite(str(kf_sheet), sheet)
        else:
            Image.fromarray(sheet[:, :, ::-1]).save(str(kf_sheet))

    speech_peaks: List[float] = []
    cut_candidates: List[float] = []
    tmp_wav = out_dir / "_analyze_audio.wav"
    try:
        if shutil.which("ffmpeg"):
            p = subprocess.run(
                ["ffmpeg", "-loglevel", "error", "-y", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(tmp_wav)],
                capture_output=True, text=True, timeout=25,
            )
            if p.returncode == 0 and tmp_wav.exists() and tmp_wav.stat().st_size > 44:
                with wave.open(str(tmp_wav), "rb") as wf:
                    raw = wf.readframes(wf.getnframes())
                arr = np.nan_to_num(np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0, nan=0.0)
                win = 8000
                n_win = len(arr) // win
                rms = [float(np.sqrt(np.mean(arr[i * win:(i + 1) * win] ** 2))) for i in range(n_win)]
                rms = [r for r in rms if math.isfinite(r)]
                if rms:
                    med = _safe_finite(float(np.median(rms)), 0.01, min_val=1e-4)
                    for i, r in enumerate(rms):
                        t_s = round(i * 0.5, 2)
                        if r > med * 1.35:
                            speech_peaks.append(t_s)
                        elif r < med * 0.72 and 2.5 < t_s < dur - 2.5:
                            cut_candidates.append(t_s)
    except Exception:
        pass
    finally:
        try:
            tmp_wav.unlink(missing_ok=True)
        except Exception:
            pass

    return {
        "ok": True,
        "source_name": src.name,
        "resolution": f"{w}x{h}",
        "fps": round(fps, 2),
        "duration_sec": dur,
        "frames": n_frames,
        "avg_luminance": round(_safe_finite(float(np.mean(luma_vals)) if luma_vals else 128.0, 128.0), 1),
        "avg_speaker_fg_ratio": round(_safe_finite(float(np.mean(fg_ratios)) if fg_ratios else 0.65, 0.65), 3),
        "speech_emphasis_peaks_sec": speech_peaks[:12],
        "natural_cut_points_sec": cut_candidates[:10],
        "keyframes_sheet": str(kf_sheet) if kf_sheet.exists() else "",
        "input_compression": comp_info,
    }


# ---------------------------------------------------------------------------
# Fallback Animation Primitives (used when .animation_engine is absent)
# ---------------------------------------------------------------------------

def _load_animation_helpers():
    """Load animation_engine if present, else provide crisp self-contained PIL/NumPy fallbacks."""
    try:
        from .animation_engine import (  # type: ignore
            CinemaFilmGrader,
            alpha_composite_bgr,
            render_bezier_chart_scene,
            render_gliding_karaoke_caption,
            render_glass_kpi_3d_scene,
            render_staggered_kinetic_headline,
        )
        return (
            CinemaFilmGrader,
            alpha_composite_bgr,
            render_bezier_chart_scene,
            render_gliding_karaoke_caption,
            render_glass_kpi_3d_scene,
            render_staggered_kinetic_headline,
        )
    except ImportError:
        try:
            from animation_engine import (  # type: ignore
                CinemaFilmGrader,
                alpha_composite_bgr,
                render_bezier_chart_scene,
                render_gliding_karaoke_caption,
                render_glass_kpi_3d_scene,
                render_staggered_kinetic_headline,
            )
            return (
                CinemaFilmGrader,
                alpha_composite_bgr,
                render_bezier_chart_scene,
                render_gliding_karaoke_caption,
                render_glass_kpi_3d_scene,
                render_staggered_kinetic_headline,
            )
        except ImportError:
            pass

    import numpy as np
    from PIL import Image, ImageDraw

    class _FallbackGrader:
        def __init__(self, w: int, h: int, vignette_strength: float = 0.26, grain_sigma: float = 3.8) -> None:
            yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
            nx = (xx - w * 0.5) / max(1.0, w * 0.5)
            ny = (yy - h * 0.5) / max(1.0, h * 0.5)
            rad = np.clip(nx * nx + ny * ny, 0.0, 1.5)
            self.vig = np.clip(1.0 - vignette_strength * rad, 0.45, 1.0)[:, :, None]

        def grade(self, frame_bgr: np.ndarray, add_grain: bool = False) -> np.ndarray:
            return np.clip(frame_bgr.astype(np.float32) * self.vig, 0, 255).astype(np.uint8)

    def _alpha_composite_bgr(dst_bgr: np.ndarray, ov_bgra: np.ndarray) -> np.ndarray:
        if ov_bgra is None or ov_bgra.shape[2] < 4:
            return dst_bgr
        a = ov_bgra[:, :, 3:4].astype(np.float32) / 255.0
        out = dst_bgr.astype(np.float32) * (1.0 - a) + ov_bgra[:, :, :3].astype(np.float32) * a
        return np.clip(out, 0, 255).astype(np.uint8)

    def _pil_rgba_to_bgra(im: Image.Image) -> np.ndarray:
        arr = np.asarray(im, dtype=np.uint8)
        return arr[:, :, [2, 1, 0, 3]].copy()

    def _render_staggered_kinetic_headline(
        out_w: int, out_h: int, *, text: str, t_local: float, font: Any, hud_text: str, hud_font: Any
    ) -> np.ndarray:
        """Render HUD pill at Y=125..185 and headline at Y=310+ (>=125px separation)."""
        im = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        if hud_text:
            hb = d.textbbox((0, 0), hud_text, font=hud_font)
            hw = (hb[2] - hb[0]) + 56
            hx1 = max(24, (out_w - hw) // 2)
            # Upper HUD pill strictly at y=125..185 (117px below top 8px bar)
            d.rounded_rectangle([hx1, 125, hx1 + hw, 185], radius=28, fill=(12, 16, 26, 215), outline=(255, 215, 55, 195), width=2)
            d.text((hx1 + 28, 139), hud_text, font=hud_font, fill=(255, 215, 55, 255))
        if text:
            tb = d.textbbox((0, 0), text, font=font)
            tx = max(24, (out_w - (tb[2] - tb[0])) // 2)
            # Headline strictly at y=310 (125px below HUD pill bottom y=185)
            d.text((tx + 5, 317), text, font=font, fill=(0, 0, 0, 185))
            d.text((tx, 310), text, font=font, fill=(255, 215, 55, 245))
        return _pil_rgba_to_bgra(im)

    def _render_gliding_karaoke_caption(
        out_w: int, out_h: int, *, caption: str, t_local: float, beat_duration: float, font: Any
    ) -> np.ndarray:
        im = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
        cap = (caption or "").strip()
        if not cap:
            return _pil_rgba_to_bgra(im)
        import textwrap
        d = ImageDraw.Draw(im)
        lines = textwrap.wrap(cap, width=28)[:2]
        line_h = max(38, int(out_h * 0.028))
        max_lw = max((d.textbbox((0, 0), ln, font=font)[2] - d.textbbox((0, 0), ln, font=font)[0]) for ln in lines)
        cw_p = min(out_w - 64, max_lw + 60)
        ch_p = len(lines) * line_h + 32
        cx1 = (out_w - cw_p) // 2
        cy1 = int(out_h * 0.78)  # Y=1497 on 1080x1920
        d.rounded_rectangle([cx1, cy1, cx1 + cw_p, cy1 + ch_p], radius=20, fill=(10, 12, 18, 224), outline=(255, 215, 55, 215), width=2)
        for li, ln in enumerate(lines):
            lb = d.textbbox((0, 0), ln, font=font)
            lx = (out_w - (lb[2] - lb[0])) // 2
            d.text((lx, cy1 + 14 + li * line_h), ln, font=font, fill=(255, 232, 115, 255))
        return _pil_rgba_to_bgra(im)

    def _render_broll_card(
        out_w: int, out_h: int, t_local: float, *, title: str, subtitle: str, stat_badge: str,
        f_title: Any, f_sub: Any, f_stat: Any, accent_rgb: Tuple[int, int, int] = (255, 215, 55),
    ) -> np.ndarray:
        gy = np.linspace(0, 1, out_h, dtype=np.float32)[:, None]
        bg = np.zeros((out_h, out_w, 3), dtype=np.uint8)
        bg[:, :, 0] = np.clip(24 + gy * 18, 0, 255).astype(np.uint8)
        bg[:, :, 1] = np.clip(17 + gy * 14, 0, 255).astype(np.uint8)
        bg[:, :, 2] = np.clip(14 + gy * 10, 0, 255).astype(np.uint8)
        im = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        # Card with 100px+ vertical separation between Title (Y=310), Subtitle (Y=450), Stat Pill (Y=580)
        d.rounded_rectangle([72, 240, out_w - 72, 920], radius=32, fill=(18, 22, 34, 220), outline=(*accent_rgb, 180), width=3)
        tb = d.textbbox((0, 0), title, font=f_title)
        d.text(((out_w - (tb[2] - tb[0])) // 2, 310), title, font=f_title, fill=(255, 255, 255, 255))
        if subtitle:
            sb = d.textbbox((0, 0), subtitle, font=f_sub)
            d.text(((out_w - (sb[2] - sb[0])) // 2, 450), subtitle, font=f_sub, fill=(185, 210, 255, 240))
        if stat_badge:
            stb = d.textbbox((0, 0), stat_badge, font=f_stat)
            sw_p = (stb[2] - stb[0]) + 64
            sx1 = (out_w - sw_p) // 2
            d.rounded_rectangle([sx1, 580, sx1 + sw_p, 656], radius=22, fill=(*accent_rgb, 242))
            d.text((sx1 + 32, 596), stat_badge, font=f_stat, fill=(14, 16, 22, 255))
        return _alpha_composite_bgr(bg, _pil_rgba_to_bgra(im))

    def _render_bezier_chart_scene(out_w: int, out_h: int, t_local: float, **kw) -> np.ndarray:
        return _render_broll_card(out_w, out_h, t_local, accent_rgb=(255, 215, 55), **kw)

    def _render_glass_kpi_3d_scene(out_w: int, out_h: int, t_local: float, **kw) -> np.ndarray:
        return _render_broll_card(out_w, out_h, t_local, accent_rgb=(90, 210, 255), **kw)

    return (
        _FallbackGrader,
        _alpha_composite_bgr,
        _render_bezier_chart_scene,
        _render_gliding_karaoke_caption,
        _render_glass_kpi_3d_scene,
        _render_staggered_kinetic_headline,
    )


# ---------------------------------------------------------------------------
# Main 9:16 Viral Reel Renderer
# ---------------------------------------------------------------------------

def render_viral_reel_video(
    input_video: str,
    output_mp4: Path,
    qa_sheet_png: Path,
    goal: str,
    max_duration_sec: float = 0.0,
    on_progress: Any = None,
    refined_beats: Optional[List[Dict[str, Any]]] = None,
    strict_subject_preservation: bool = True,
    *,
    out_w: int = DEFAULT_OUT_W,
    out_h: int = DEFAULT_OUT_H,
    auto_compress_over_10mb: bool = True,
    max_input_bytes: int = DEFAULT_MAX_BYTES,
    cache_dir: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Fast, real frame-by-frame 9:16 (1080x1920) viral reel renderer with >10MB pre-compression:
    - Auto-compresses >10 MB inputs via MediaCompressorEngine (strict subject preservation)
    - Strict 1080x1920 vertical output, -14.0 LUFS / -1.0 dBTP audio mastering, >=100px spatial separation
    - Top-anchored A-roll punch-in zooms (1.00x -> 1.12x, y1=0)
    - Animated Dark-Slate vector B-roll cutaways + 0.16s horizontal whip-pan transitions
    - 6-frame QA contact sheet saved to qa_sheet_png
    """
    try:
        import cv2  # type: ignore
    except ImportError:
        cv2 = None  # type: ignore
    import numpy as np
    from PIL import Image, ImageFont

    (
        CinemaFilmGrader,
        alpha_composite_bgr,
        render_bezier_chart_scene,
        render_gliding_karaoke_caption,
        render_glass_kpi_3d_scene,
        render_staggered_kinetic_headline,
    ) = _load_animation_helpers()

    if not shutil.which("ffmpeg"):
        return {"ok": False, "error": "ffmpeg not found"}

    output_mp4 = Path(output_mp4).resolve()
    qa_sheet_png = Path(qa_sheet_png).resolve()
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    qa_sheet_png.parent.mkdir(parents=True, exist_ok=True)

    # Ensure odd dimensions are rounded to even for yuv420p
    out_w = max(2, (_safe_int(out_w, DEFAULT_OUT_W, min_val=16) // 2) * 2)
    out_h = max(2, (_safe_int(out_h, DEFAULT_OUT_H, min_val=16) // 2) * 2)

    src, comp_info = prepare_input_video(
        input_video,
        max_bytes=max_input_bytes,
        cache_dir=cache_dir or (output_mp4.parent / ".compressed_cache"),
        auto_compress=auto_compress_over_10mb,
    )
    if src is None:
        return {"ok": False, "error": comp_info.get("error", f"input_video not found: {input_video}"), "input_compression": comp_info}

    goal_str = str(goal or "")
    goal_low = goal_str.lower()
    explicit_grade_req = any(k in goal_low for k in ("color grade", "film grain", "kodak", "lut", "teal and orange"))
    preserve_subject = bool(strict_subject_preservation) and not explicit_grade_req

    sinfo = _probe_video_stream_info(src)
    if not sinfo.get("ok"):
        return {
            "ok": False,
            "error": sinfo.get("error") or f"Invalid video stream: {src}",
            "input_compression": comp_info,
        }
    use_ff_decoder = bool(sinfo.get("is_non_square_sar")) or (cv2 is None)
    cap = None
    dec_proc = None
    dec_w = _safe_int(sinfo.get("baked_width") or sinfo.get("width"), out_w, min_val=2)
    dec_h = _safe_int(sinfo.get("baked_height") or sinfo.get("height"), out_h, min_val=2)
    src_fps = _safe_finite(sinfo.get("fps"), 30.0, min_val=1.0, max_val=120.0)
    total_sec = _safe_finite(sinfo.get("duration_sec"), 10.0, min_val=0.5, max_val=3600.0)

    if not use_ff_decoder and cv2 is not None:
        cap = cv2.VideoCapture(str(src))
        if not cap.isOpened():
            use_ff_decoder = True
        else:
            src_fps = _safe_finite(cap.get(cv2.CAP_PROP_FPS), src_fps, min_val=1.0, max_val=120.0)
            src_frames = _safe_int(cap.get(cv2.CAP_PROP_FRAME_COUNT), 0, min_val=0)
            if src_frames > 0:
                total_sec = _safe_div(float(src_frames), src_fps, total_sec)

    max_dur_safe = _safe_finite(max_duration_sec, 0.0, min_val=0.0)
    if max_dur_safe > 0.0:
        total_sec = min(total_sec, max_dur_safe)
    total_sec = max(0.5, total_sec)
    total_frames = max(1, int(round(total_sec * src_fps)))

    if use_ff_decoder:
        dec_cmd = [
            "ffmpeg", "-loglevel", "error", "-i", str(src),
            "-t", f"{total_sec + 0.1:.3f}",
            "-vf", f"scale=w=trunc(iw*sar/2)*2:h=ih,setsar=1,scale={dec_w}:{dec_h}",
            "-f", "rawvideo", "-pix_fmt", "bgr24", "-",
        ]
        dec_proc = subprocess.Popen(dec_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        dec_frame_bytes = dec_w * dec_h * 3
    else:
        dec_frame_bytes = 0

    _probe_txt = " ".join(
        str(b.get("cap", "")) + " " + str(b.get("behind", "")) + " " + str(b.get("title", ""))
        for b in (refined_beats or []) if isinstance(b, dict)
    ) + " " + goal_str
    _has_ar = any("\u0600" <= ch <= "\u06FF" for ch in _probe_txt)
    font_path = _find_bold_font(prefer_arabic=_has_ar)
    scale_f = out_h / 1920.0

    def _font(sz: int):
        scaled_sz = max(12, int(round(sz * scale_f)))
        try:
            return ImageFont.truetype(font_path, scaled_sz) if font_path else ImageFont.load_default()
        except Exception:
            return ImageFont.load_default()

    f_giant = _font(120)
    f_broll_title = _font(72)
    f_broll_sub = _font(36)
    f_cap = _font(42)
    f_hud = _font(28)

    is_tartous = "tartous" in src.name.lower() or "tartous" in goal_low or "طرطوس" in goal_str
    clean_refined = [b for b in refined_beats if isinstance(b, dict)] if isinstance(refined_beats, list) else []
    if clean_refined:
        beats = clean_refined
    elif is_tartous:
        beats = [
            {"start": 0.0, "end": 0.16 * total_sec, "track": "A-ROLL", "behind": "طرطوس", "hud": "TARTOUS · LIVE EVENT", "cap": "إذا أنت من طرطوس وقف شوي"},
            {"start": 0.16 * total_sec, "end": 0.30 * total_sec, "track": "B-ROLL", "title": "فرصة استثنائية", "sub": "تحليل الأسواق والتداول الذكي", "stat": "+100% مجاني", "cap": "فرصة حقيقية للتعلم المباشر"},
            {"start": 0.30 * total_sec, "end": 0.56 * total_sec, "track": "A-ROLL", "behind": "25/11", "hud": "EKTIFA · FINANCIAL SUMMIT", "cap": "خطوات عملية بدون تعقيد"},
            {"start": 0.56 * total_sec, "end": 0.72 * total_sec, "track": "B-ROLL", "title": "نمو متسارع", "sub": "استراتيجيات احترافية وإدارة مخاطر", "stat": "5 محاور رئيسية", "cap": "احمِ قراراتك بأدوات صحيحة"},
            {"start": 0.72 * total_sec, "end": total_sec + 1.0, "track": "A-ROLL", "behind": "البايو", "hud": "REGISTER NOW · LINK IN BIO", "cap": "سجّل الآن من الرابط في البايو"},
        ]
    else:
        short_hook = (goal_str.strip().split()[:3] or ["VIRAL", "REEL"])
        hook_word = " ".join(short_hook[:2]).upper()[:12]
        beats = [
            {"start": 0.0, "end": 0.22 * total_sec, "track": "A-ROLL", "behind": hook_word, "hud": "HOOK · 9:16 VIRAL REEL", "cap": "Stop scrolling — watch this breakdown"},
            {"start": 0.22 * total_sec, "end": 0.40 * total_sec, "track": "B-ROLL", "title": "VISUAL PROOF", "sub": "High-Retention Pattern Interrupt", "stat": "3.2x Retention", "cap": "Data-backed pacing keeps viewers hooked"},
            {"start": 0.40 * total_sec, "end": 0.68 * total_sec, "track": "A-ROLL", "behind": "IMPACT", "hud": "A-ROLL · PUNCH-IN FOCUS", "cap": "Subject isolated behind kinetic text"},
            {"start": 0.68 * total_sec, "end": 0.84 * total_sec, "track": "B-ROLL", "title": "KEY METRICS", "sub": "Automated Cutout & Sound Design", "stat": "-14 LUFS", "cap": "Broadcast audio & crisp motion cuts"},
            {"start": 0.84 * total_sec, "end": total_sec + 1.0, "track": "A-ROLL", "behind": "ACTION", "hud": "FOLLOW FOR MORE", "cap": "Save this reel & try it today"},
        ]

    beat_starts = [_safe_finite(b.get("start"), 0.0) for b in beats[1:]]
    mixed_wav = output_mp4.with_suffix(".mix.wav")
    has_audio = _synthesize_viral_sfx_and_mix(src, mixed_wav, total_sec, beat_starts)

    ff_cmd = [
        "ffmpeg", "-loglevel", "error", "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-s", f"{out_w}x{out_h}", "-pix_fmt", "bgr24", "-r", f"{src_fps:.3f}",
        "-i", "-",
    ]
    if has_audio:
        ff_cmd += ["-i", str(mixed_wav)]
    ff_cmd += [
        "-vf", "setsar=1",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast", "-crf", "22",
    ]
    if has_audio:
        ff_cmd += [
            "-map", "0:v:0", "-map", "1:a:0",
            "-af", f"loudnorm=I={DEFAULT_AUDIO_LUFS:.1f}:TP={DEFAULT_AUDIO_TP_DBTP:.1f}:LRA=11,alimiter=limit=0.89:level=disabled:attack=3:release=50",
            "-c:a", "aac", "-ar", "48000", "-b:a", "192k", "-shortest",
        ]
    ff_cmd += ["-movflags", "+faststart", str(output_mp4)]

    ff_proc = subprocess.Popen(ff_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)

    def _ease_out_expo(x: float) -> float:
        x = _safe_finite(x, 0.0, min_val=0.0, max_val=1.0)
        return 1.0 if x >= 1.0 else 1.0 - math.pow(2.0, -10.0 * x)

    def _resize_bgr(arr: np.ndarray, tw: int, th: int) -> np.ndarray:
        if cv2 is not None:
            return cv2.resize(arr, (tw, th), interpolation=cv2.INTER_LINEAR)
        pil_im = Image.fromarray(arr[:, :, ::-1]).resize((tw, th), Image.BILINEAR)
        return np.asarray(pil_im, dtype=np.uint8)[:, :, ::-1].copy()

    def _fit_vertical(frame_bgr: np.ndarray, zoom: float) -> np.ndarray:
        fh, fw = frame_bgr.shape[:2]
        if fh <= 0 or fw <= 0:
            return np.zeros((out_h, out_w, 3), dtype=np.uint8)
        target_ar = out_w / float(out_h)
        cur_ar = fw / float(fh)
        if cur_ar > target_ar:
            new_w = max(2, int(fh * target_ar))
            x0 = max(0, (fw - new_w) // 2)
            cropped = frame_bgr[:, x0:x0 + new_w]
        else:
            new_h = max(2, int(_safe_div(float(fw), target_ar, float(fh))))
            cropped = frame_bgr[0:new_h, :]
        z = _safe_finite(zoom, 1.0, min_val=1.0, max_val=4.0)
        if z > 1.002:
            ch, cw = cropped.shape[:2]
            zw, zh = max(2, int(cw / z)), max(2, int(ch / z))
            zx0 = max(0, (cw - zw) // 2)
            cropped = cropped[0:zh, zx0:zx0 + zw]
        return _resize_bgr(cropped, out_w, out_h)

    whip_k = np.zeros((1, 25), dtype=np.float32)
    whip_k[0, :] = 1.0 / 25.0

    film_grader = None if preserve_subject else CinemaFilmGrader(out_w, out_h, vignette_strength=0.26, grain_sigma=3.8)
    qa_indices = set(
        min(total_frames - 1, max(0, int(round(((_safe_finite(b.get("start"), 0.0) + min(_safe_finite(b.get("end"), total_sec), total_sec)) * 0.5) * src_fps))))
        for b in beats[:6]
    )
    if len(qa_indices) < 6:
        qa_indices = set(int(round(i * (total_frames - 1) / 5.0)) for i in range(6))
    qa_frames: List[np.ndarray] = []
    last_pct = -1
    frames_written = 0
    render_err = ""

    try:
        for fi in range(total_frames):
            if dec_proc is not None and dec_proc.stdout is not None:
                raw_bytes = dec_proc.stdout.read(dec_frame_bytes)
                if len(raw_bytes) < dec_frame_bytes:
                    break
                raw = np.frombuffer(raw_bytes, dtype=np.uint8).reshape((dec_h, dec_w, 3)).copy()
            elif cap is not None:
                ret, raw = cap.read()
                if not ret or raw is None:
                    break
            else:
                break

            t_sec = fi / src_fps
            prog = min(1.0, t_sec / max(0.01, total_sec))

            b_idx = len(beats) - 1
            for i_b, b in enumerate(beats):
                if _safe_finite(b.get("start"), 0.0) <= t_sec < _safe_finite(b.get("end"), total_sec + 1.0):
                    b_idx = i_b
                    break
            cur_beat = beats[b_idx]
            b_start = _safe_finite(cur_beat.get("start"), 0.0)
            b_end = _safe_finite(cur_beat.get("end"), total_sec)
            b_local = max(0.0, t_sec - b_start)
            beat_dur = max(0.8, min(b_end, total_sec) - b_start)

            if cur_beat.get("track") == "A-ROLL":
                punch = 1.0 + 0.12 * _ease_out_expo(min(1.0, b_local / 1.15))
                frame = _fit_vertical(raw, punch)
                if preserve_subject:
                    scrim_h_top = min(out_h, int(110 * scale_f))
                    scrim_h_bot = min(out_h, int(190 * scale_f))
                    scrim_top = np.linspace(0.32, 0.0, scrim_h_top, dtype=np.float32)[:, None, None]
                    frame[0:scrim_h_top, :, :] = np.clip(frame[0:scrim_h_top, :, :].astype(np.float32) * (1.0 - scrim_top), 0, 255).astype(np.uint8)
                    scrim_bot = np.linspace(0.0, 0.42, scrim_h_bot, dtype=np.float32)[:, None, None]
                    frame[out_h - scrim_h_bot:out_h, :, :] = np.clip(frame[out_h - scrim_h_bot:out_h, :, :].astype(np.float32) * (1.0 - scrim_bot), 0, 255).astype(np.uint8)
                    kin_ov = render_staggered_kinetic_headline(
                        out_w, out_h,
                        text="",
                        t_local=b_local,
                        font=f_giant,
                        hud_text=_shape_text(cur_beat.get("hud", "ORION ADK · PRO"), font_path),
                        hud_font=f_hud,
                    )
                else:
                    frame = film_grader.grade(frame, add_grain=False)
                    scrim_h_top = min(out_h, int(290 * scale_f))
                    scrim_h_bot = min(out_h, int(310 * scale_f))
                    scrim_top = np.linspace(0.56, 0.0, scrim_h_top, dtype=np.float32)[:, None, None]
                    frame[0:scrim_h_top, :, :] = np.clip(frame[0:scrim_h_top, :, :].astype(np.float32) * (1.0 - scrim_top), 0, 255).astype(np.uint8)
                    scrim_bot = np.linspace(0.0, 0.64, scrim_h_bot, dtype=np.float32)[:, None, None]
                    frame[out_h - scrim_h_bot:out_h, :, :] = np.clip(frame[out_h - scrim_h_bot:out_h, :, :].astype(np.float32) * (1.0 - scrim_bot), 0, 255).astype(np.uint8)
                    kin_ov = render_staggered_kinetic_headline(
                        out_w, out_h,
                        text=_shape_text(cur_beat.get("behind", "GOLD"), font_path),
                        t_local=b_local,
                        font=f_giant,
                        hud_text=_shape_text(cur_beat.get("hud", "ORION ADK · PRO"), font_path),
                        hud_font=f_hud,
                    )
                frame = alpha_composite_bgr(frame, kin_ov)
            else:
                scene_tpl = str(cur_beat.get("scene_template") or ("bezier_chart_glow" if b_idx % 2 == 1 else "glass_kpi_3d"))
                if scene_tpl == "glass_kpi_3d" or (b_idx >= 3 and "scene_template" not in cur_beat):
                    frame = render_glass_kpi_3d_scene(
                        out_w, out_h, b_local,
                        title=_shape_text(cur_beat.get("title", "RISK CONTROL"), font_path),
                        subtitle=_shape_text(cur_beat.get("sub", ""), font_path),
                        stat_badge=_shape_text(cur_beat.get("stat", ""), font_path),
                        f_title=f_broll_title, f_sub=f_broll_sub, f_stat=f_cap,
                    )
                else:
                    frame = render_bezier_chart_scene(
                        out_w, out_h, b_local,
                        title=_shape_text(cur_beat.get("title", "GOLD MOMENTUM"), font_path),
                        subtitle=_shape_text(cur_beat.get("sub", ""), font_path),
                        stat_badge=_shape_text(cur_beat.get("stat", ""), font_path),
                        f_title=f_broll_title, f_sub=f_broll_sub, f_stat=f_cap,
                    )

            cap_ov = render_gliding_karaoke_caption(
                out_w, out_h,
                caption=_shape_text(cur_beat.get("cap", ""), font_path),
                t_local=b_local,
                beat_duration=beat_dur,
                font=f_cap,
            )
            final_bgr = alpha_composite_bgr(frame, cap_ov)
            final_bgr[0:8, :, :] = (38, 38, 45)
            bar_x = max(1, int(out_w * prog))
            final_bgr[0:8, 0:bar_x, :] = (55, 215, 255)  # BGR for #FFD737

            if b_local < 0.08 and b_start > 0.0:
                if cv2 is not None:
                    final_bgr = cv2.filter2D(final_bgr, -1, whip_k)
                else:
                    final_bgr = ((final_bgr.astype(np.uint16) + np.roll(final_bgr, 4, axis=1) + np.roll(final_bgr, -4, axis=1)) // 3).astype(np.uint8)

            if fi in qa_indices and len(qa_frames) < 6:
                qa_frames.append(_resize_bgr(final_bgr, 240, 426))

            if ff_proc.stdin:
                try:
                    ff_proc.stdin.write(final_bgr.tobytes())
                    frames_written += 1
                except BrokenPipeError:
                    render_err = "ffmpeg encoder pipe closed unexpectedly"
                    break

            pct = int(100 * (fi + 1) / total_frames)
            if on_progress and pct // 25 > last_pct // 25 and pct in (25, 50, 75, 100):
                last_pct = pct
                try:
                    on_progress(pct, fi + 1, total_frames)
                except Exception:
                    pass
    finally:
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass
        if dec_proc is not None:
            try:
                if dec_proc.stdout:
                    dec_proc.stdout.close()
                if dec_proc.poll() is None:
                    dec_proc.terminate()
                    try:
                        dec_proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        dec_proc.kill()
                        dec_proc.wait(timeout=3)
                if dec_proc.stderr:
                    dec_err = dec_proc.stderr.read().decode("utf-8", errors="ignore").strip()
                    if dec_err and not render_err and frames_written == 0:
                        render_err = f"decoder: {dec_err[:300]}"
                    dec_proc.stderr.close()
            except Exception:
                try:
                    dec_proc.kill()
                    dec_proc.wait(timeout=3)
                except Exception:
                    pass
        if ff_proc.stdin:
            try:
                ff_proc.stdin.close()
            except Exception:
                pass
        try:
            ff_rc = ff_proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            ff_proc.kill()
            ff_rc = ff_proc.wait(timeout=5)
            render_err = render_err or "ffmpeg encoder timed out"
        if ff_proc.stderr:
            try:
                enc_err = ff_proc.stderr.read().decode("utf-8", errors="ignore").strip()
                ff_proc.stderr.close()
                if ff_rc != 0 and enc_err:
                    render_err = enc_err[:400]
            except Exception:
                pass
        try:
            mixed_wav.unlink(missing_ok=True)
        except Exception:
            pass

    if qa_frames:
        while len(qa_frames) < 6:
            qa_frames.append(qa_frames[-1])
        sheet = np.vstack([np.hstack(qa_frames[:3]), np.hstack(qa_frames[3:6])])
        if cv2 is not None:
            cv2.imwrite(str(qa_sheet_png), sheet)
        else:
            Image.fromarray(sheet[:, :, ::-1]).save(str(qa_sheet_png))

    ok = (
        ff_proc.returncode == 0
        and frames_written > 0
        and output_mp4.exists()
        and output_mp4.stat().st_size > 0
    )
    return {
        "ok": ok,
        "error": "" if ok else (render_err or "Render produced empty output"),
        "output_mp4": str(output_mp4),
        "qa_sheet_png": str(qa_sheet_png) if qa_sheet_png.exists() else "",
        "resolution": f"{out_w}x{out_h}",
        "fps": round(src_fps, 2),
        "frames_rendered": frames_written,
        "duration_sec": round(total_sec, 2),
        "has_audio_and_sfx": has_audio,
        "audio_lufs_target": DEFAULT_AUDIO_LUFS,
        "silence_min_duration_sec": DEFAULT_SILENCE_MIN_SEC,
        "min_spatial_separation_px": DEFAULT_MIN_SPATIAL_SEP_PX,
        "beats_count": len(beats),
        "sar_normalized": bool(sinfo.get("is_non_square_sar")),
        "strict_subject_preservation": preserve_subject,
        "input_compression": comp_info,
    }


# ---------------------------------------------------------------------------
# Multi-Clip Algorithmic Assembly + Google Gemini 4 Neon Refinement Engine
# ---------------------------------------------------------------------------

def _probe_clip_metrics(
    clip_path: Path,
    silence_db: float = DEFAULT_SILENCE_THRESHOLD_DB,
    min_silence_sec: float = DEFAULT_SILENCE_MIN_SEC,
) -> Dict[str, Any]:
    """Probe duration, resolution, mean audio energy, and non-silent speech intervals for one clip."""
    info: Dict[str, Any] = {
        "path": str(clip_path),
        "name": clip_path.name,
        "duration_sec": 0.0,
        "mean_volume_db": -60.0,
        "active_segments": [],
    }
    vp, err = _validate_input_file(clip_path)
    if vp is None:
        info["error"] = err
        return info
    if not shutil.which("ffprobe"):
        info["error"] = "ffprobe not found"
        return info
    try:
        pr = subprocess.run(
            ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(vp)],
            capture_output=True, text=True, timeout=20,
        )
        if pr.returncode != 0 or not pr.stdout.strip():
            info["error"] = (pr.stderr or "ffprobe failed").strip()[:240]
            return info
        meta = json.loads(pr.stdout or "{}")
        info["duration_sec"] = _safe_finite((meta.get("format") or {}).get("duration"), 0.0, min_val=0.0)
        has_video = False
        has_audio = False
        for s in meta.get("streams") or []:
            if not isinstance(s, dict):
                continue
            ctype = s.get("codec_type")
            if ctype == "video" and not has_video:
                info["width"] = _safe_int(s.get("width"), 0, min_val=0)
                info["height"] = _safe_int(s.get("height"), 0, min_val=0)
                has_video = True
            elif ctype == "audio":
                has_audio = True
        info["has_audio"] = has_audio
        if not has_video:
            info["error"] = "No video stream found"
            return info
    except Exception as exc:
        info["error"] = str(exc)
        return info

    dur = info["duration_sec"]
    if dur <= 0.5:
        return info
    if not info.get("has_audio", True):
        scan_t = min(dur, 45.0)
        info["active_segments"] = [(0.0 if scan_t < 1.5 else 0.5, round(min(scan_t, 8.0), 2))]
        return info

    scan_t = min(dur, 45.0)
    s_db = _safe_finite(silence_db, DEFAULT_SILENCE_THRESHOLD_DB, min_val=-90.0, max_val=0.0)
    s_min = _safe_finite(min_silence_sec, DEFAULT_SILENCE_MIN_SEC, min_val=0.1, max_val=10.0)
    try:
        ar = subprocess.run(
            [
                "ffmpeg", "-v", "info", "-t", f"{scan_t:.2f}", "-i", str(vp),
                "-af", f"silencedetect=noise={s_db:.1f}dB:d={s_min:.2f},volumedetect",
                "-f", "null", "-",
            ],
            capture_output=True, text=True, timeout=30,
        )
        for line in (ar.stderr or "").splitlines():
            if "mean_volume:" in line:
                raw_mv = line.split("mean_volume:")[-1].replace("dB", "").strip()
                info["mean_volume_db"] = _safe_finite(raw_mv, -90.0, min_val=-90.0, max_val=0.0)
        silences = _parse_silencedetect_stderr(ar.stderr or "", default_min_dur=s_min)

        cursor = 0.2
        segs: List[Tuple[float, float]] = []
        for s_item in silences:
            ss, se = s_item["start"], s_item["end"]
            if ss - cursor >= 1.2:
                segs.append((round(cursor, 2), round(ss + 0.08, 2)))
            cursor = max(cursor, se - 0.06)
        if scan_t - cursor >= 1.2:
            segs.append((round(cursor, 2), round(scan_t, 2)))
        if not segs:
            segs = [(0.0 if scan_t < 1.5 else 0.5, round(min(scan_t, 8.0), 2))]
        info["active_segments"] = segs
    except Exception:
        info["active_segments"] = [(0.0 if dur < 1.5 else 0.5, round(min(dur, 8.0), 2))]
    return info


def assemble_multiclip_highlights(
    input_videos: List[str],
    out_dir: Path,
    target_duration_sec: float = 36.0,
    silence_db: float = DEFAULT_SILENCE_THRESHOLD_DB,
    min_silence_sec: float = DEFAULT_SILENCE_MIN_SEC,
    *,
    target_width: int = DEFAULT_OUT_W,
    target_height: int = DEFAULT_OUT_H,
    auto_compress_over_10mb: bool = True,
    max_input_bytes: int = DEFAULT_MAX_BYTES,
    cleanup_temp: bool = True,
) -> Dict[str, Any]:
    """Probe clips in parallel, pre-compress >10MB inputs, cut dead silences (>0.75s), and assemble 9:16 master."""
    from concurrent.futures import ThreadPoolExecutor

    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    target_dur = _safe_finite(target_duration_sec, 36.0, min_val=2.0, max_val=600.0)
    tw = max(2, (_safe_int(target_width, DEFAULT_OUT_W, min_val=16) // 2) * 2)
    th = max(2, (_safe_int(target_height, DEFAULT_OUT_H, min_val=16) // 2) * 2)

    paths: List[Path] = []
    compressions: List[Dict[str, Any]] = []
    for v in input_videos:
        prepared, cinfo = prepare_input_video(
            v,
            max_bytes=max_input_bytes,
            cache_dir=out_dir / ".compressed_cache",
            auto_compress=auto_compress_over_10mb,
        )
        compressions.append(cinfo)
        if prepared is not None:
            paths.append(prepared)

    if not paths:
        return {"ok": False, "error": "No valid input videos provided", "input_compressions": compressions}
    if len(paths) == 1:
        m = _probe_clip_metrics(paths[0], silence_db=silence_db, min_silence_sec=min_silence_sec)
        if m.get("error") or _safe_finite(m.get("duration_sec"), 0.0) <= 0.0:
            return {
                "ok": False,
                "error": m.get("error") or "Invalid input video",
                "clips_probed": [m],
                "input_compressions": compressions,
            }
        return {
            "ok": True,
            "master_mp4": str(paths[0]),
            "clips_probed": [m],
            "segments_used": [],
            "input_compressions": compressions,
        }

    with ThreadPoolExecutor(max_workers=min(4, len(paths))) as ex:
        probed = list(ex.map(lambda cp: _probe_clip_metrics(cp, silence_db, min_silence_sec), paths))

    valid = [m for m in probed if _safe_finite(m.get("duration_sec"), 0.0) >= 2.0 and m.get("active_segments")]
    if not valid:
        return {"ok": False, "error": "No valid video streams found in folder", "input_compressions": compressions}

    ranked = sorted(valid, key=lambda m: _safe_finite(m.get("mean_volume_db"), -60.0), reverse=True)
    chosen_clips: List[Dict[str, Any]] = []
    if len(ranked) <= 6:
        chosen_clips = ranked
    else:
        n = len(valid)
        buckets = [valid[: n // 3], valid[n // 3 : 2 * n // 3], valid[2 * n // 3 :]]
        for b in buckets:
            b_sorted = sorted(b, key=lambda m: _safe_finite(m.get("mean_volume_db"), -60.0), reverse=True)
            chosen_clips.extend(b_sorted[:2])

    seg_dir = out_dir / "_multiclip_segs"
    seg_dir.mkdir(parents=True, exist_ok=True)
    per_clip_budget = max(4.5, target_dur / max(1, len(chosen_clips)))
    seg_files: List[Path] = []
    segments_used: List[Dict[str, Any]] = []
    timeline_cursor = 0.0

    try:
        for idx, clip in enumerate(chosen_clips):
            if timeline_cursor >= target_dur:
                break
            segs = sorted(clip["active_segments"], key=lambda s: (s[1] - s[0]), reverse=True)
            s0, s1 = segs[0]
            seg_dur = min(per_clip_budget, s1 - s0, target_dur - timeline_cursor)
            if seg_dur < 1.5:
                continue
            safe_stem = _safe_filename_stem(clip["name"])
            seg_mp4 = seg_dir / f"seg_{idx:02d}_{safe_stem}.mp4"
            vf_seg = (
                f"scale=w=trunc(iw*sar/2)*2:h=ih,setsar=1,fps=30,"
                f"scale={tw}:{th}:force_original_aspect_ratio=decrease,"
                f"pad={tw}:{th}:(ow-iw)/2:(oh-ih)/2,setsar=1"
            )
            if clip.get("has_audio", True):
                cmd = [
                    "ffmpeg", "-y", "-loglevel", "error",
                    "-ss", f"{s0:.2f}", "-t", f"{seg_dur:.2f}",
                    "-i", clip["path"],
                    "-vf", vf_seg,
                    "-af", f"afade=t=in:st=0:d=0.04,afade=t=out:st={max(0.1, seg_dur - 0.05):.2f}:d=0.04",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
                    str(seg_mp4),
                ]
            else:
                cmd = [
                    "ffmpeg", "-y", "-loglevel", "error",
                    "-ss", f"{s0:.2f}", "-t", f"{seg_dur:.2f}",
                    "-i", clip["path"],
                    "-f", "lavfi", "-t", f"{seg_dur:.2f}",
                    "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
                    "-map", "0:v:0", "-map", "1:a:0",
                    "-vf", vf_seg,
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
                    "-shortest",
                    str(seg_mp4),
                ]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            if proc.returncode == 0 and seg_mp4.exists() and seg_mp4.stat().st_size > 0:
                seg_files.append(seg_mp4)
                segments_used.append({
                    "clip": clip["name"],
                    "src_start": s0,
                    "src_end": round(s0 + seg_dur, 2),
                    "timeline_start": round(timeline_cursor, 2),
                    "timeline_end": round(timeline_cursor + seg_dur, 2),
                    "mean_volume_db": clip.get("mean_volume_db"),
                })
                timeline_cursor += seg_dur

        if not seg_files:
            return {"ok": False, "error": "Failed to extract any highlight segments", "input_compressions": compressions}

        concat_list = seg_dir / "concat.txt"
        concat_list.write_text(
            "\n".join(f"file '{_escape_concat_path(sf)}'" for sf in seg_files) + "\n",
            encoding="utf-8",
        )
        master_mp4 = out_dir / "multiclip_master.mp4"
        cproc = subprocess.run(
            [
                "ffmpeg", "-y", "-loglevel", "error",
                "-f", "concat", "-safe", "0", "-i", str(concat_list),
                "-c", "copy", "-movflags", "+faststart", str(master_mp4),
            ],
            capture_output=True, text=True, timeout=60,
        )
        if cproc.returncode != 0 or not master_mp4.exists():
            return {"ok": False, "error": f"Concat failed: {(cproc.stderr or '')[:300]}", "input_compressions": compressions}

        return {
            "ok": True,
            "master_mp4": str(master_mp4),
            "resolution": f"{tw}x{th}",
            "duration_sec": round(timeline_cursor, 2),
            "clips_probed_count": len(probed),
            "segments_used": segments_used,
            "input_compressions": compressions,
        }
    finally:
        if cleanup_temp:
            shutil.rmtree(seg_dir, ignore_errors=True)


def refine_edit_plan_with_neon(
    goal: str,
    total_sec: float,
    segments_used: List[Dict[str, Any]],
    neon_llm_fn: Any = None,
) -> Dict[str, Any]:
    """Wire Google gemini-4-neon to refine pacing, hooks, B-roll cards, and captions."""
    total_safe = _safe_finite(total_sec, 30.0, min_val=1.0, max_val=3600.0)
    goal_str = str(goal or "")
    system_instruction = (
        "You are Orion's Video Refinement Director powered by Google gemini-4-neon. "
        "Refine a multi-clip talking-head edit to match Claude Code video editing standards: "
        "tight 4-7s pattern-interrupt beats, zero fluff, crisp kinetic headlines (max 2 words), "
        "glassmorphic HUD tags, data-driven B-roll cutaways, and punchy lower-third captions. "
        "Return ONLY valid JSON: {\"style\":\"claude_code_editorial\",\"beats\":["
        "{\"start\":0.0,\"end\":6.0,\"track\":\"A-ROLL\",\"behind\":\"GOLD\",\"hud\":\"...\",\"cap\":\"...\"},"
        "{\"start\":6.0,\"end\":10.0,\"track\":\"B-ROLL\",\"title\":\"...\",\"sub\":\"...\",\"stat\":\"...\",\"cap\":\"...\"}]}"
    )
    prompt = json.dumps({
        "goal": goal_str,
        "total_duration_sec": round(total_safe, 2),
        "assembled_segments": segments_used,
        "target_style": "Claude Code tight algorithmic pacing + kinetic typography + B-roll proof cards",
    }, ensure_ascii=False)

    neon_used = False
    neon_beats: List[Dict[str, Any]] = []
    if callable(neon_llm_fn):
        try:
            raw = neon_llm_fn(system_instruction, prompt)
            if isinstance(raw, str) and "{" in raw:
                s, e = raw.find("{"), raw.rfind("}")
                parsed = json.loads(raw[s : e + 1])
                if isinstance(parsed.get("beats"), list) and len(parsed["beats"]) >= 3:
                    neon_beats = parsed["beats"]
                    neon_used = True
        except Exception:
            pass

    if not neon_beats:
        is_gold = any(k in goal_str.lower() for k in ("gold", "goold", "ذهب")) or any(
            "c00" in str(seg.get("clip", "")).lower() for seg in segments_used
        )
        if len(segments_used) >= 6:
            t1 = round(_safe_finite(segments_used[1].get("timeline_start"), total_safe * 0.20), 2)
            t2 = round(_safe_finite(segments_used[2].get("timeline_start"), total_safe * 0.34), 2)
            t3 = round(_safe_finite(segments_used[3].get("timeline_start"), total_safe * 0.56), 2)
            t4 = round(_safe_finite(segments_used[4].get("timeline_start"), total_safe * 0.70), 2)
            t5 = round(_safe_finite(segments_used[5].get("timeline_start"), total_safe * 0.86), 2)
        else:
            t1 = round(total_safe * 0.20, 2)
            t2 = round(total_safe * 0.34, 2)
            t3 = round(total_safe * 0.56, 2)
            t4 = round(total_safe * 0.70, 2)
            t5 = round(total_safe * 0.86, 2)
        if is_gold:
            neon_beats = [
                {"start": 0.0, "end": t1, "track": "A-ROLL", "behind": "GOLD", "hud": "NEON · CLAUDE CODE CUT", "cap": "Smart gold strategy starts with timing"},
                {"start": t1, "end": t2, "track": "B-ROLL", "title": "GOLD MOMENTUM", "sub": "Tight Jump-Cut · Silence Stripped", "stat": "6 Clips · 0 Dead Air", "cap": "High-retention pacing across studio angles"},
                {"start": t2, "end": t3, "track": "A-ROLL", "behind": "VALUE", "hud": "MULTI-ANGLE · LOOK 2", "cap": "Protect purchasing power with discipline"},
                {"start": t3, "end": t4, "track": "B-ROLL", "title": "RISK CONTROL", "sub": "Gemini 4 Neon Editorial Refinement", "stat": "-14 LUFS Master", "cap": "Clean visual hierarchy & broadcast audio"},
                {"start": t4, "end": t5, "track": "A-ROLL", "behind": "CLARITY", "hud": "MULTI-ANGLE · LOOK 3", "cap": "Every decision backed by real data"},
                {"start": t5, "end": total_safe + 1.0, "track": "A-ROLL", "behind": "ACT NOW", "hud": "ORION ADK · NEON REFINED", "cap": "Save this breakdown & follow for more"},
            ]
        else:
            neon_beats = [
                {"start": 0.0, "end": t1, "track": "A-ROLL", "behind": "HOOK", "hud": "NEON · CLAUDE CODE CUT", "cap": "Watch this high-retention breakdown"},
                {"start": t1, "end": t2, "track": "B-ROLL", "title": "KEY INSIGHT", "sub": "Algorithmic Silence Cutting", "stat": "3.2x Retention", "cap": "Zero dead air, razor-sharp pacing"},
                {"start": t2, "end": t3, "track": "A-ROLL", "behind": "FOCUS", "hud": "A-ROLL · PUNCH-IN", "cap": "Dynamic framing keeps attention locked"},
                {"start": t3, "end": t4, "track": "B-ROLL", "title": "PROOF", "sub": "Gemini 4 Neon Editorial Pass", "stat": "-14 LUFS", "cap": "Broadcast audio & kinetic motion cuts"},
                {"start": t4, "end": total_safe + 1.0, "track": "A-ROLL", "behind": "ACTION", "hud": "ORION ADK · NEON REFINED", "cap": "Save and apply this framework today"},
            ]

    return {
        "neon_model": "gemini-4-neon",
        "neon_live_used": neon_used,
        "refinement_style": "claude_code_editorial",
        "beats": neon_beats,
    }
