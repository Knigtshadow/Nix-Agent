"""End-to-End Studio Production, Lighting Mastery, On-Set Audio, Focal Lens Rescue & Zoom Easing Brain for Nix-Agent-2."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Tuple

# ---------------------------------------------------------------------------
# 1. Studio Preparation, Acoustics, Lighting & On-Set Audio Standards
# ---------------------------------------------------------------------------

STUDIO_PREPARATION_SPEC: Dict[str, Any] = {
    "geometry": {
        "subject_to_backdrop_m": {"min": 1.5, "ideal": 2.5, "hard_floor": 1.0},
        "camera_to_subject_m": {"35_50mm": [1.0, 1.5], "85mm_plus": [2.0, 3.0]},
        "eye_line": "Lens strictly level with eyes; position eyes on upper 1/3 horizontal line.",
    },
    "acoustics": {
        "rt60_target_sec": 0.35,
        "rt60_studio_ideal_sec": 0.30,
        "sabine_formula": "RT60 = 0.161 * V / sum(S_i * alpha_i)",
        "treatments": ["thick_carpet_rug", "heavy_curtains_alpha_0.55", "broadband_wall_panels", "bookshelf_diffuser"],
    },
    "lighting_mastery": {
        "inverse_square_law": "I(d) = I_0 / d^2 (doubling distance drops intensity by -75% / -2 stops)",
        "softbox_rule": "Place large softbox (>=90cm) close to subject for soft wrap + steep backdrop falloff.",
        "patterns": {
            "3_point": "Key 45 deg off-axis slightly above eye-line + soft opposite fill + elevated rear rim/hair light.",
            "rembrandt": "Key 45 deg side & 45 deg elevated forming inverted light triangle under shadow-side eye.",
            "butterfly": "Key centered above lens axis casting symmetrical shadow under nose + chin bounce.",
            "negative_fill": "Matte black flag on shadow side absorbing wall bounce to deepen cinematic contrast.",
        },
        "ratios": {"corporate_clean": "2:1 (1 stop)", "cinematic_portrait": "4:1 (2 stops)", "moody_drama": "8:1 (3 stops)"},
        "color_science": {"tungsten_practical_k": 3200, "daylight_key_k": 5600, "min_tlci": 95, "min_cri": 95, "min_r9": 90},
    },
    "on_set_audio": {
        "format": "48 kHz / 24-bit Mono WAV (~144 dB dynamic range)",
        "dialogue_avg_dbfs": [-18.0, -12.0],
        "dialogue_peak_dbfs": [-12.0, -6.0],
        "noise_floor_max_dbfs": -55.0,
        "lavalier_cm_below_chin": [15, 20],
        "boom_cm_at_45deg": [30, 45],
        "hardware_hpf_hz": [80, 100],
        "room_tone_capture_sec": 30,
    },
    "pre_shoot_gates": [
        "Lock FPS (24/30) and 180-degree shutter (1/50s or 1/60s)",
        "Lock manual White Balance to Key Light CCT (disable Auto-WB)",
        "Set lowest native ISO (or Dual-Base ISO) and disable overhead fluorescents",
        "Monitor audio on wired closed-back headphones; verify peaks -12 to -6 dBFS & noise floor < -55 dBFS",
        "Record 30s uninterrupted room tone with lights & cameras running",
    ],
}

# ---------------------------------------------------------------------------
# 2. Focal Lens Profiles & Post-Production Rescue Engine
# ---------------------------------------------------------------------------

FOCAL_LENS_PROFILES: Dict[str, Dict[str, Any]] = {
    "wide_14_24mm": {
        "distortion": "barrel",
        "characteristics": "Expansive FOV, facial stretching up close, outward curved straight lines.",
        "ffmpeg_k1": -0.15,
        "ffmpeg_k2": -0.01,
        "rescue_crop": 0.94,
        "advice": "Apply negative lenscorrection k1/k2 + 6% edge crop to fix wide facial distortion.",
    },
    "natural_35_50mm": {
        "distortion": "neutral",
        "characteristics": "35mm environmental storytelling; 50mm natural human-eye proportions.",
        "ffmpeg_k1": 0.0,
        "ffmpeg_k2": 0.0,
        "rescue_crop": 1.0,
        "advice": "No radial distortion correction needed; normalize SAR=1:1 and apply subtle cinema grade.",
    },
    "telephoto_85_200mm": {
        "distortion": "pincushion_and_shake",
        "characteristics": "Flattering portrait compression, creamy bokeh, amplified handheld micro-shake.",
        "ffmpeg_k1": 0.08,
        "ffmpeg_k2": 0.008,
        "rescue_crop": 0.96,
        "advice": "Apply mild positive lenscorrection + 2-pass vidstab stabilization + light unsharp mask.",
    },
}


def compute_sabine_rt60(volume_m3: float, surface_absorptions: List[Tuple[float, float]]) -> float:
    """Compute room reverberation time RT60 (seconds) via Sabine's metric formula."""
    total_a = sum(max(0.0, area) * max(0.0, min(1.0, alpha)) for area, alpha in surface_absorptions)
    if total_a <= 1e-6:
        return 9.99
    return round(0.161 * max(1.0, volume_m3) / total_a, 3)


def compute_inverse_square_stops(d1_m: float, d2_m: float) -> float:
    """Return stop change when moving a light from distance d1 to d2."""
    return round(-2.0 * math.log2(max(0.05, d2_m) / max(0.05, d1_m)), 2)


def diagnose_and_build_lens_rescue(
    issue: str,
    width: int = 1080,
    height: int = 1920,
) -> Dict[str, Any]:
    """Diagnose wrongly shot footage and return the exact FFmpeg post-rescue filtergraph."""
    low = (issue or "").lower()
    if any(k in low for k in ("wide", "barrel", "fisheye", "14mm", "16mm", "24mm", "stretched face")):
        prof = FOCAL_LENS_PROFILES["wide_14_24mm"]
        vf = (
            f"scale='trunc(iw*sar/2)*2:ih',setsar=1,"
            f"lenscorrection=cx=0.5:cy=0.5:k1={prof['ffmpeg_k1']}:k2={prof['ffmpeg_k2']},"
            f"crop=iw*{prof['rescue_crop']}:ih*{prof['rescue_crop']},"
            f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,crop={width}:{height},setsar=1"
        )
        return {"profile": "wide_14_24mm", "vf": vf, "advice": prof["advice"]}

    if any(k in low for k in ("tele", "shaky", "shake", "85mm", "135mm", "200mm", "pincushion")):
        prof = FOCAL_LENS_PROFILES["telephoto_85_200mm"]
        vf_pass1 = "vidstabdetect=shakiness=8:accuracy=15:stepsize=6:result=transforms.trf"
        vf_pass2 = (
            f"scale='trunc(iw*sar/2)*2:ih',setsar=1,"
            f"lenscorrection=cx=0.5:cy=0.5:k1={prof['ffmpeg_k1']}:k2={prof['ffmpeg_k2']},"
            f"vidstabtransform=input=transforms.trf:smoothing=25:optzoom=1:interpol=bicubic,"
            f"unsharp=5:5:0.8:3:3:0.4,scale={width}:{height}:flags=lanczos,setsar=1"
        )
        return {"profile": "telephoto_85_200mm", "vf_pass1": vf_pass1, "vf_pass2": vf_pass2, "advice": prof["advice"]}

    return {
        "profile": "natural_35_50mm",
        "vf": f"scale='trunc(iw*sar/2)*2:ih',setsar=1,scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,crop={width}:{height},setsar=1",
        "advice": "Normalized square-pixel SAR=1:1 without unnecessary lens warping.",
    }


# ---------------------------------------------------------------------------
# 3. Zoom Types & Exact Easing Curves
# ---------------------------------------------------------------------------

ZOOM_TYPES: Dict[str, Dict[str, Any]] = {
    "optical_zoom": {"scale_range": [1.0, 2.0], "easing": "ease_in_out_sine", "use": "Physical lens magnification preserving sensor resolution."},
    "digital_punch_in": {"scale_range": [1.10, 1.22], "easing": "step_cut", "use": "Instant scale jump on editorial cut to hide jump cuts."},
    "slow_creep": {"scale_range": [1.00, 1.12], "easing": "ease_in_out_sine", "use": "Gradual 5-15s hypnotic tension push-in during storytelling."},
    "dolly_pull_back": {"scale_range": [1.15, 0.85], "easing": "ease_out_cubic", "use": "Reveals broader environment (uses scene_autofill when scale < 1.0)."},
    "crash_zoom": {"scale_range": [1.00, 1.45], "easing": "ease_out_expo", "use": "6-12 frame high-velocity punchline or pattern-interrupt slam."},
}


def eval_zoom_easing(t: float, mode: str = "ease_in_out_sine") -> float:
    """Evaluate normalized zoom easing curve for t in [0.0, 1.0]."""
    t = max(0.0, min(1.0, float(t)))
    if mode == "linear":
        return t
    if mode == "ease_out_cubic":
        return 1.0 - (1.0 - t) ** 3
    if mode == "ease_in_out_sine":
        return -(math.cos(math.pi * t) - 1.0) / 2.0
    if mode == "ease_out_expo":
        return 1.0 if t >= 1.0 else 1.0 - (2.0 ** (-10.0 * t))
    if mode == "spring_overshoot":
        # Underdamped spring settling at 1.0
        w0, zeta = 12.0, 0.62
        wd = w0 * math.sqrt(1.0 - zeta * zeta)
        return 1.0 - math.exp(-zeta * w0 * t) * (math.cos(wd * t) + (zeta / math.sqrt(1.0 - zeta * zeta)) * math.sin(wd * t))
    return t


def compute_zoom_curve(start_zoom: float, end_zoom: float, num_frames: int, easing: str = "ease_in_out_sine") -> List[float]:
    """Generate per-frame zoom levels from start_zoom to end_zoom with smooth cinematic easing."""
    n = max(1, int(num_frames))
    if n == 1:
        return [float(end_zoom)]
    return [
        round(start_zoom + (end_zoom - start_zoom) * eval_zoom_easing(i / (n - 1), mode=easing), 5)
        for i in range(n)
    ]
