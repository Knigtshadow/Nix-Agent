"""2026 AI Media Platforms Brain for Nix-Agent-2: Adobe Firefly Video, Google Flow (Veo 3.1 / Imagen 4 / Scenebuilder) & Google Lyria."""

from __future__ import annotations

from typing import Any, Dict, List

# ---------------------------------------------------------------------------
# 1. Adobe Firefly Video & Premiere Pro Generative Extend Specification
# ---------------------------------------------------------------------------

ADOBE_FIREFLY_VIDEO_SPEC: Dict[str, Any] = {
    "model": "Firefly Video Model (IP-safe: Adobe Stock + public domain, C2PA Content Credentials)",
    "default_clip": {"duration_sec": 5, "fps": 24, "resolutions": ["720p", "1080p"]},
    "prompt_formula": "Shot Type Description + Character Description + Action + Location + Aesthetic",
    "constraints": {"max_words": 1800, "max_subjects": 4},
    "enums": {
        "shot_size": ["None", "Extreme close up", "Close up shot", "Medium shot", "Long shot", "Extreme long shot"],
        "camera_angle": ["None", "Aerial shot", "Eye level shot", "High angle shot", "Low angle shot", "Top down shot"],
        "camera_motion": ["Zoom in", "Zoom out", "Move left", "Move right", "Tilt up", "Tilt down", "Static", "Handheld"],
    },
    "mutual_exclusions": {
        "first_frame_uploaded": "Disables shot_size, camera_angle, style, composition_ref, transparent_bg.",
        "last_frame_uploaded": "Disables camera_motion (model interpolates path between First & Last frames).",
        "motion_reference_uploaded": "Uses first 5s of 5-10s reference clip; disables manual shot_size, camera_angle, camera_motion.",
    },
    "premiere_generative_extend": {
        "max_video_extend_sec": 2.0,
        "max_audio_extend_sec": 10.0,
        "audio_rule": "Room tone, ambience, and SFX only (mono/stereo). Mutes dialogue; ineligible for music clips.",
        "render_format": "Progressive, square-pixel SAR=1:1, 12-30 fps, 8-bit SDR H.264 MP4 / WAV.",
    },
    "firefly_services_apis": ["Dynamic Graphics Render (MOGRT up to 500 variations)", "Reframe v2 (Semantic Subject Lock)", "Translate & Lip Sync"],
}

# ---------------------------------------------------------------------------
# 2. Google Flow (AI Filmmaking Tool) & All Integrated Models (2026)
# ---------------------------------------------------------------------------

GOOGLE_FLOW_SPEC: Dict[str, Any] = {
    "url": "https://labs.google/flow",
    "models": {
        "veo-3.1-generate-001": {
            "status": "GA",
            "capabilities": ["text_to_video", "frames_to_video_first_last", "ingredients_to_video_3_refs", "extend", "native_audio_dialogue_sfx"],
            "specs": {"resolutions": ["720p", "1080p", "4K_upscale"], "durations_sec": [4, 6, 8], "fps": 24, "aspects": ["16:9", "9:16"], "watermark": "SynthID + C2PA"},
        },
        "veo-3.1-fast-generate-001": {"status": "GA", "role": "Low-latency rapid iteration (720p/1080p, 4/6/8s, reference images + audio)."},
        "veo-3.1-lite-generate-001": {"status": "Preview", "role": "Lightweight text/image/first-last/extend + audio (no reference-asset mode)."},
        "imagen_4_and_nano_banana_pro": {"role": "Generates consistent hero visual 'Ingredients' (character sheets, props, locations) & keyframe plates."},
        "gemini_flow_agent": {"role": "Natural-language storyboarding & multi-turn conversational video editing (up to 3 context-preserving turns)."},
    },
    "workflows": {
        "ingredients_to_video": "Lock up to 3 reference images (character + prop + style/location) with native 9:16 vertical output & synchronized audio.",
        "frames_to_video": "Anchor First & Last keyframes; Veo 3.1 harmonizes camera arc, lighting, color, and audio across the transition.",
        "scenebuilder": "Multi-shot timeline: Extend (continue final frames), Jump To (move consistent subject to new location), Save Frame (reuse as Ingredient).",
        "timestamp_prompting": "Multi-cut sequence inside a single 8s render using [00:00-00:02], [00:02-00:04], [00:04-00:06], [00:06-00:08].",
    },
    "prompt_formula": "[Cinematography] + [Subject] + [Action] + [Context] + [Style & Ambiance]",
    "audio_syntax": {"dialogue": 'Quoted speech with vocal tone (must fit <=8s)', "sfx": "SFX: <sound>", "ambience": "Ambient noise: <bed>"},
}

# ---------------------------------------------------------------------------
# 3. Google Lyria (AI Music & Sound Generation — 2026 Family)
# ---------------------------------------------------------------------------

GOOGLE_LYRIA_SPEC: Dict[str, Any] = {
    "models": {
        "lyria-002": {
            "surface": "Vertex AI REST (:predict)",
            "output": "30s, 48 kHz WAV (instrumental only, en-us prompts)",
            "params": ["prompt", "negative_prompt", "seed (exclusive with sample_count)", "sample_count"],
        },
        "models/lyria-realtime-exp": {
            "surface": "Gemini Live Music WebSocket API (v1beta)",
            "output": "Continuous real-time 48 kHz stereo 16-bit PCM",
            "params": ["WeightedPrompt(text, weight)", "bpm[60..200]", "scale(13 enums)", "density[0..1]", "brightness[0..1]", "guidance[0..6]", "mute_bass", "mute_drums", "only_bass_and_drums", "music_generation_mode(QUALITY|DIVERSITY|VOCALIZATION)"],
            "note": "Changing bpm or scale requires session.reset_context().",
        },
        "lyria-3.5 / lyria-3-pro": {
            "surface": "Gemini Interactions API & Vertex AI",
            "output": "Up to 2-3 min 44.1 kHz MP3/WAV; supports vocals/lyrics (8+ langs), up to 10 storyboard reference images, and [mm:ss - mm:ss] timestamped Intensity: X/10 scoring.",
        },
    },
    "prompt_formula": "[Genre & Style] + [Mood] + [Instrumentation] + [Tempo & Rhythm] + [Vocal Style / 'Instrumental only, no vocals'] + [Arrangement/Timestamp Intensity]",
    "watermark": "Imperceptible SynthID (+ C2PA on Lyria 3/3.5)",
}


# ---------------------------------------------------------------------------
# 4. Creative Director Compilers (Turning Simple Ideas into Multi-Platform Plans)
# ---------------------------------------------------------------------------

def compile_firefly_video_prompt(
    subject: str,
    action: str,
    location: str,
    *,
    shot_size: str = "Medium shot",
    camera_angle: str = "Top down shot",
    camera_motion: str = "Zoom in",
    aesthetic: str = "warm 3200K luxury studio lighting, Kodak 2383 matte contrast, shallow depth of field, 24fps",
    has_first_frame: bool = False,
    has_last_frame: bool = False,
) -> Dict[str, Any]:
    """Compile an IP-safe Adobe Firefly Video prompt enforcing official mutual-exclusion rules."""
    controls: Dict[str, Any] = {}
    if not has_first_frame:
        controls["shot_size"] = shot_size if shot_size in ADOBE_FIREFLY_VIDEO_SPEC["enums"]["shot_size"] else "Medium shot"
        controls["camera_angle"] = camera_angle if camera_angle in ADOBE_FIREFLY_VIDEO_SPEC["enums"]["camera_angle"] else "Eye level shot"
    if not has_last_frame:
        controls["camera_motion"] = camera_motion if camera_motion in ADOBE_FIREFLY_VIDEO_SPEC["enums"]["camera_motion"] else "Static"

    prompt = f"{shot_size}, {camera_angle}, {subject.strip()} {action.strip()} in {location.strip()}, {aesthetic}."
    return {"platform": "adobe_firefly_video", "prompt": prompt, "controls": controls, "duration_sec": 5, "fps": 24}


def compile_flow_veo_shot(
    cinematography: str,
    subject: str,
    action: str,
    context: str,
    style: str,
    *,
    sfx: str = "",
    ambience: str = "",
    dialogue: str = "",
    aspect: str = "9:16",
    model: str = "veo-3.1-generate-001",
) -> Dict[str, Any]:
    """Compile a Google Flow / Veo 3.1 shot prompt with native synchronized audio cues."""
    parts = [f"{cinematography}, {subject} {action} in {context}, {style}."]
    if dialogue:
        parts.append(f'Dialogue: "{dialogue.strip()}"')
    if sfx:
        parts.append(f"SFX: {sfx.strip()}")
    if ambience:
        parts.append(f"Ambient noise: {ambience.strip()}")
    return {
        "platform": "google_flow",
        "model": model,
        "aspect_ratio": aspect,
        "duration_sec": 8,
        "prompt": " ".join(parts),
    }


def compile_lyria_video_score_prompt(
    genre: str,
    mood: str,
    instrumentation: str,
    bpm: int,
    key: str,
    *,
    duration_sec: int = 30,
    intensity_arc: List[Tuple[str, str, int]] | None = None,
    negative_prompt: str = "vocals, harsh cymbals, clipping distortion",
) -> Dict[str, Any]:
    """Compile a video-synced Google Lyria 2 / Lyria 3.5 timestamped score prompt."""
    arc = intensity_arc or [
        ("0:00 - 0:04", "Hook: sparse atmospheric pulse building anticipation", 3),
        ("0:04 - 0:18", "Body: steady rhythmic pocket leaving 1-4 kHz clear for dialogue", 5),
        (f"0:18 - 0:{min(59, duration_sec):02d}", "Climax & Resolve: confident bass swell resolving cleanly", 8),
    ]
    blocks = " ".join(f"[{rng}] {desc} Intensity: {lvl}/10." for rng, desc, lvl in arc)
    prompt = (
        f"Create a {duration_sec}-second instrumental score at {bpm} BPM in {key}. "
        f"{genre}, {mood} mood, featuring {instrumentation}. Instrumental only, no vocals. {blocks}"
    )
    return {
        "platform": "google_lyria",
        "recommended_models": ["lyria-002", "lyria-3.5", "models/lyria-realtime-exp"],
        "bpm": bpm,
        "key": key,
        "prompt": prompt,
        "negative_prompt": negative_prompt,
    }


def brainstorm_creative_from_simple_idea(simple_idea: str, duration_sec: int = 30) -> Dict[str, Any]:
    """
    Demonstrates Nix-Agent-2's Creative Director intelligence: transforms ONE simple idea into a
    cohesive multi-platform production plan across Google Flow (Veo 3.1 + Imagen 4), Adobe Firefly, and Google Lyria.
    """
    idea = simple_idea.strip() or "smart gold risk management"
    return {
        "simple_idea": idea,
        "creative_strategy": (
            "Lock visual identity first with Imagen 4 / Nano Banana Pro Ingredients, generate hero multi-angle B-roll "
            "in Google Flow (Veo 3.1 9:16 with native SFX), extend tight edit handles cleanly via Adobe Firefly Generative Extend "
            "(up to 2s video / 10s room tone), and score the exact cut timestamps with Google Lyria (instrumental, vocal-pocket friendly)."
        ),
        "step_1_flow_ingredients": [
            f"Hero prop ingredient (Imagen 4): ultra-detailed visual metaphor representing '{idea}' in warm 3200K studio lighting",
            f"Environment ingredient (Imagen 4): moody luxury desk & architectural backdrop matching A-cam color palette",
        ],
        "step_2_flow_veo_shots": [
            compile_flow_veo_shot(
                "90-degree overhead top-down medium shot, slow controlled dolly push-in, 35mm f/2.8",
                f"clean visual centerpiece of {idea}",
                "dramatically illuminated as golden rim light sweeps across the surface",
                "a minimalist dark walnut studio desk",
                "Kodak 2383 cinematic contrast, 24fps 180-degree motion blur",
                sfx="subtle metallic chime and soft air whoosh",
                ambience="quiet warm studio room tone",
            ),
            compile_flow_veo_shot(
                "Low-angle 180-degree arc orbit shot, 50mm f/1.8 shallow bokeh",
                f"hero payoff visual of {idea}",
                "resolving into crisp focus with subtle floating gold dust particles",
                "a dark atmospheric studio",
                "4:1 Rembrandt lighting, warm amber highlights, cool teal shadows",
                sfx="deep warm 808 sub-drop on reveal",
            ),
        ],
        "step_3_firefly_extend_and_vfx": compile_firefly_video_prompt(
            f"cinematic light flare and subtle golden bokeh particles for {idea}",
            "drifting smoothly across frame on a pure black background for Screen blend mode",
            "isolated dark studio void",
            shot_size="Medium shot",
            camera_angle="Eye level shot",
            camera_motion="Static",
        ),
        "step_4_lyria_score": compile_lyria_video_score_prompt(
            genre="Dark luxury minimal trap & cinematic pulse",
            mood="confident, disciplined, authoritative",
            instrumentation="deep warm 808 sub-bass, sparse felt piano motifs, muted hi-hat pulse",
            bpm=140,
            key="C Minor",
            duration_sec=duration_sec,
        ),
    }
