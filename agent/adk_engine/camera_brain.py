"""Cinematography, Camera Angles, Movements, Optics & Generative Scene-Prompt Brain for Nix-Agent-2."""

from __future__ import annotations

from typing import Any, Dict, List

CAMERA_ANGLES: Dict[str, Dict[str, Any]] = {
    "eye_level": {"pitch_deg": 0, "psychology": "Neutral peer-to-peer empathy; removes hierarchy.", "best_for": "Talking-head reels, tutorials, interviews."},
    "shoulder_level": {"pitch_deg": 3, "psychology": "Minimizes excess headroom and subtly elevates speaker authority.", "best_for": "Studio A-cam talking heads."},
    "low_angle": {"pitch_deg": 25, "psychology": "Empowers subject; authority, dominance, heroism.", "best_for": "Hero product reveals, founder authority hooks, ads."},
    "high_angle": {"pitch_deg": -25, "psychology": "Depowers subject; vulnerability or spatial overview.", "best_for": "Problem-agitation beats, layout context."},
    "overhead_top_down": {"pitch_deg": -90, "psychology": "Omniscient bird's-eye POV; turns 3D scenes into crisp 2D graphic geometry.", "best_for": "Desk flat-lays, unboxings, recipes, finance/trading desk B-roll."},
    "worms_eye": {"pitch_deg": 75, "psychology": "Monumental scale, power, converging verticals.", "best_for": "Architecture, dramatic entrances, hype edits."},
    "dutch_canted": {"roll_deg": 18, "psychology": "Disorientation, tension, stylized kinetic energy.", "best_for": "0-3s pattern-interrupt hooks, thriller/action cuts."},
    "over_the_shoulder": {"pitch_deg": 0, "psychology": "Spatial geography and relational tension between two subjects.", "best_for": "Interviews, screen/trading terminal viewing demos."},
    "pov": {"pitch_deg": 0, "psychology": "First-person immersion; puts viewer inside the hands/eyes.", "best_for": "Hands-on demos, unboxings, day-in-the-life reels."},
    "ground_level": {"pitch_deg": 5, "psychology": "Visceral low perspective revealing motion before identity.", "best_for": "Commercial intros, footsteps/wheels reveals."},
    "hip_level": {"pitch_deg": 4, "psychology": "Readiness and tension; bridges seated and standing subjects.", "best_for": "Street reels, gear grabs, dynamic walk-and-talks."},
    "aerial_drone": {"pitch_deg": -45, "psychology": "Awe, geographic scale, high production value.", "best_for": "Location openers, travel/real-estate reels, epic pull-aways."},
}

SHOT_SIZES: Dict[str, Dict[str, str]] = {
    "EWS": {"name": "Extreme Wide Shot", "framing": "Vast environment; subject tiny", "lens_ff": "14mm-24mm", "effect": "Scale, world-building, isolation"},
    "WS": {"name": "Wide Shot", "framing": "Full body with generous headroom & setting", "lens_ff": "24mm-35mm", "effect": "Context & environment balance"},
    "FS": {"name": "Full Shot", "framing": "Head-to-toe filling vertical height", "lens_ff": "35mm-50mm", "effect": "Wardrobe, posture, full-body action"},
    "MWS": {"name": "Medium Wide / Cowboy Shot", "framing": "Mid-thighs / knees up", "lens_ff": "35mm-50mm", "effect": "Hand action + facial expression"},
    "MS": {"name": "Medium Shot", "framing": "Waist-up torso", "lens_ff": "35mm-50mm", "effect": "Conversational baseline"},
    "MCU": {"name": "Medium Close-Up", "framing": "Chest/mid-sternum up", "lens_ff": "50mm-85mm", "effect": "Primary talking-head reel framing"},
    "CU": {"name": "Close-Up", "framing": "Full head/neck or single hero object", "lens_ff": "50mm-85mm", "effect": "Peak emotional intimacy & punchlines"},
    "ECU": {"name": "Extreme Close-Up", "framing": "Micro-feature (eyes, watch dial, chart peak)", "lens_ff": "85mm-100mm Macro", "effect": "Hyper-focus, sensory detail, suspense"},
    "INS": {"name": "Insert / Cutaway", "framing": "Tight prop/UI/detail shot", "lens_ff": "50mm-100mm Macro", "effect": "Masks jump cuts & proves spoken claims"},
    "2-Shot": {"name": "Two-Shot", "framing": "Two subjects framed simultaneously", "lens_ff": "35mm-50mm", "effect": "Power dynamics & chemistry"},
}

CAMERA_MOVEMENTS: Dict[str, Dict[str, str]] = {
    "static": {"emulatable_2d": "yes", "prompt": "Static, completely motionless tripod camera; movement occurs only from the subject"},
    "pan": {"emulatable_2d": "yes", "prompt": "Slow horizontal pan left-to-right from a fixed axis"},
    "whip_pan": {"emulatable_2d": "yes", "prompt": "Rapid whip pan snapping horizontally with heavy directional motion blur"},
    "tilt": {"emulatable_2d": "yes", "prompt": "Smooth vertical tilt rising steadily from bottom detail to reveal the full subject"},
    "pedestal": {"emulatable_2d": "partial", "prompt": "Gentle vertical pedestal move keeping the horizon completely level"},
    "dolly_in": {"emulatable_2d": "yes", "prompt": "Slow, controlled dolly push-in building focus and intimacy"},
    "dolly_out": {"emulatable_2d": "yes", "prompt": "Slow dolly pull-back revealing the surrounding environment"},
    "dolly_zoom": {"emulatable_2d": "ai_preferred", "prompt": "Dramatic dolly zoom (Vertigo effect) keeping subject constant while background warps"},
    "truck_tracking": {"emulatable_2d": "partial", "prompt": "Smooth lateral tracking shot gliding steadily alongside the moving subject"},
    "arc_orbit": {"emulatable_2d": "ai_only", "prompt": "Smooth 180-degree cinematic arc orbiting steadily around the centered subject"},
    "crane_jib": {"emulatable_2d": "ai_only", "prompt": "Sweeping crane shot ascending from low foreground to high overview"},
    "handheld_micro_shake": {"emulatable_2d": "yes", "prompt": "Handheld documentary camera with subtle organic micro-shake"},
    "gimbal_glide": {"emulatable_2d": "ai_preferred", "prompt": "Silky 3-axis gimbal glide floating forward seamlessly through the scene"},
    "rack_focus": {"emulatable_2d": "partial", "prompt": "Clean rack focus shifting sharpness from foreground element to background subject"},
    "crash_zoom": {"emulatable_2d": "yes", "prompt": "Abrupt high-speed crash zoom slamming into an extreme close-up on the key detail"},
}

OPTICS_AND_LIGHTING: Dict[str, Any] = {
    "focal_lengths_mm": {
        "14mm": "Ultra-wide; expands space, strong edge perspective, minimizes handheld shake.",
        "24mm": "Wide; environmental context, dynamic walk-and-talk & gimbal movement.",
        "35mm": "Wide-standard cinema workhorse; environmental portraits, podcasts, desk flat-lays.",
        "50mm": "Natural human-eye perspective; minimal facial distortion, solo A-cam default.",
        "85mm": "Portrait telephoto; flattering facial compression & creamy shallow bokeh.",
        "135mm": "Long telephoto; heavy background compression & strong subject isolation.",
    },
    "shutter_180_rule": lambda fps: f"1/{int(round(fps * 2))}s (180-degree shutter for natural filmic motion blur at {fps}fps)",
    "lighting_setups": {
        "3_point_2_1": "3-point studio softbox key 45 degrees off-axis with 2:1 key-to-fill ratio and warm rim backlight",
        "rembrandt_4_1": "dramatic 4:1 Rembrandt key light angled 45 degrees with sculptural shadow triangle and subtle rim edge",
        "butterfly_beauty": "centered overhead butterfly key light with soft chin bounce fill and crisp eye catchlights",
        "overhead_flatlay_soft": "soft diffused overhead ceiling key light with 2:1 clean fill and soft contact shadows",
        "rim_silhouette": "strong directional rim backlight tracing hair and shoulders against a moody dark background",
    },
}


def compile_scene_prompt(
    subject: str,
    action: str,
    context: str,
    *,
    view: str = "overhead_top_down",
    shot_size: str = "MS",
    movement: str = "dolly_in",
    lens: str = "35mm full-frame lens at f/2.8",
    lighting: str = "overhead_flatlay_soft",
    reel_grade_anchor: str = "warm 3200K practical studio glow, 2:1 cinematic contrast, Kodak 2383 lifted matte blacks, 24fps 180-degree motion blur",
) -> str:
    """Compile a deterministic 5-part cinematography prompt (Veo 3.1 / Imagen / Video-Gen ready) matching reel continuity."""
    ss = SHOT_SIZES.get(shot_size, SHOT_SIZES["MS"])["name"]
    ang_label = view.replace("_", " ")
    if view == "overhead_top_down":
        ang_label = "90-degree overhead bird's-eye top-down angle"
    elif view == "low_angle":
        ang_label = "low-angle looking up 25 degrees"
    elif view == "worms_eye":
        ang_label = "dramatic worm's-eye angle from ground level pointing straight up"
    elif view == "dutch_canted":
        ang_label = "18-degree Dutch canted angle"

    mov_desc = CAMERA_MOVEMENTS.get(movement, CAMERA_MOVEMENTS["dolly_in"])["prompt"]
    light_desc = OPTICS_AND_LIGHTING["lighting_setups"].get(lighting, lighting)

    return (
        f"{ss}, {ang_label}, {mov_desc}, shot on {lens}, "
        f"{subject.strip()} {action.strip()} in {context.strip()}, "
        f"lit with {light_desc}, matching {reel_grade_anchor}."
    )


def build_virtual_camera_ffmpeg_filter(
    movement: str,
    duration_sec: float,
    *,
    fps: int = 24,
    width: int = 1080,
    height: int = 1920,
) -> str:
    """Build a jitter-free 4x-upscaled FFmpeg virtual-camera filter with square-pixel SAR=1:1 enforcement."""
    n_frames = max(1, int(round(duration_sec * fps)))
    up_w = width * 2
    base_pre = f"scale='trunc(iw*sar/2)*2:ih',setsar=1,scale={up_w}:-2:flags=lanczos"

    if movement == "dolly_in":
        zp = f"zoompan=z='1+0.14*(on/{n_frames})':x='iw/2-(iw/zoom/2)':y='ih*0.35-(ih/zoom*0.35)':d=1:s={width}x{height}:fps={fps}"
    elif movement == "dolly_out":
        zp = f"zoompan=z='1.14-0.14*(on/{n_frames})':x='iw/2-(iw/zoom/2)':y='ih*0.35-(ih/zoom*0.35)':d=1:s={width}x{height}:fps={fps}"
    elif movement == "pan":
        zp = f"zoompan=z='1.12':x='(iw-iw/zoom)*(on/{n_frames})':y='ih/2-(ih/zoom/2)':d=1:s={width}x{height}:fps={fps}"
    elif movement == "tilt":
        zp = f"zoompan=z='1.12':x='iw/2-(iw/zoom/2)':y='(ih-ih/zoom)*(1-on/{n_frames})':d=1:s={width}x{height}:fps={fps}"
    elif movement == "crash_zoom":
        zp = f"zoompan=z='1+0.45*min(1,pow(on/{max(4, fps // 3)},2))':x='iw/2-(iw/zoom/2)':y='ih*0.35-(ih/zoom*0.35)':d=1:s={width}x{height}:fps={fps}"
    elif movement == "whip_pan":
        zp = f"zoompan=z='1.10':x='(iw-iw/zoom)*min(1,on/{max(4, fps // 4)})':y='ih/2-(ih/zoom/2)':d=1:s={width}x{height}:fps={fps},avgblur=sizeX=24:sizeY=1"
    else:
        return f"scale='trunc(iw*sar/2)*2:ih',setsar=1,scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,crop={width}:{height},setsar=1,fps={fps}"
    return f"{base_pre},{zp},setsar=1"


def recommend_camera_for_beat(beat_role: str) -> Dict[str, str]:
    """Select optimal shot size, angle, movement, and lens for a given reel narrative beat."""
    role = (beat_role or "").upper()
    if "HOOK" in role:
        return {"shot_size": "MCU", "view": "low_angle", "movement": "dolly_in", "lens": "50mm f/1.8", "lighting": "rembrandt_4_1"}
    if "PROOF" in role or "MATH" in role or "DEMO" in role:
        return {"shot_size": "MS", "view": "overhead_top_down", "movement": "dolly_in", "lens": "35mm f/5.6", "lighting": "overhead_flatlay_soft"}
    if "DETAIL" in role or "INSERT" in role:
        return {"shot_size": "ECU", "view": "eye_level", "movement": "rack_focus", "lens": "85mm Macro f/1.4", "lighting": "3_point_2_1"}
    if "REVEAL" in role or "HERO" in role:
        return {"shot_size": "MS", "view": "low_angle", "movement": "arc_orbit", "lens": "35mm f/2.0", "lighting": "rim_silhouette"}
    return {"shot_size": "MCU", "view": "shoulder_level", "movement": "static", "lens": "50mm f/1.8", "lighting": "3_point_2_1"}
