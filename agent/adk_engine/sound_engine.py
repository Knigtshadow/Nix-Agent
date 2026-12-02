"""Deep Sound Design, SFX Retention Psychology, Editing-Feature Matrix & Procedural DSP Engine for Nix-Agent-2.

Teaches the agentic brain:
1. WHICH sound effect to choose for every video editing feature (A-roll cuts, B-roll cutaways,
   J-cuts, L-cuts, match cuts, transitions, kinetic text, icons/badges, charts/KPIs, camera dollies,
   crash zooms, pattern interrupts, and scroll-stopping hooks).
2. HOW to convey specific viewer feelings (Tension, Shock/Climax, Authority, Curiosity, Clarity/Aha,
   Urgency/Warning, Warmth/Trust, Momentum) using frequency pockets, dynamic contrast, and strategic silence.
3. WHEN NOT to use SFX (anti-whoosh-spam, never clashing with active speech, audience-niche pacing).
4. Pure-NumPy 48 kHz stereo procedural DSP synthesizers (12 SFX archetypes) + FFmpeg broadcast stem mixer.
"""

from __future__ import annotations

import json
import math
import subprocess
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

# ---------------------------------------------------------------------------
# 1. Deep Editing-Feature -> SFX Intelligence Matrix (14 Video Editing Features)
# ---------------------------------------------------------------------------

EDITING_FEATURE_SFX_MATRIX: Dict[str, Dict[str, Any]] = {
    "hard_cut_aroll": {
        "purpose": "Clean A-roll talking-head cut between completed thoughts (zero mid-sentence cuts).",
        "primary_sfx": "none_or_air_swell",
        "alt_sfx": ["micro_room_bridge", "air_swell"],
        "mix_db_rel_voice": [-28, -22],
        "duration_sec": [0.18, 0.30],
        "alignment": "center_on_cut",
        "retention_rule": "DO NOT put loud whooshes on every A-roll cut! Only use a whisper-soft air_swell (-24 dB) when the camera scale jumps >18% or shifts framing dramatically; otherwise let clean speech pacing carry the cut.",
    },
    "j_cut": {
        "purpose": "Audio of next scene leads the visual cut by 0.3-1.2s to build curiosity and seamless flow.",
        "primary_sfx": "air_swell",
        "alt_sfx": ["reverse_swell", "sub_drone"],
        "mix_db_rel_voice": [-24, -18],
        "duration_sec": [0.45, 0.90],
        "alignment": "end_at_visual_cut",
        "retention_rule": "High-pass above 350 Hz so the incoming voice stays 100% intelligible while the ear arrives before the eye.",
    },
    "l_cut": {
        "purpose": "Speaker dialogue continues while visuals cut away to B-roll or wide reveal.",
        "primary_sfx": "air_swell",
        "alt_sfx": ["micro_click", "foley_bed"],
        "mix_db_rel_voice": [-24, -19],
        "duration_sec": [0.22, 0.40],
        "alignment": "center_on_visual_cut",
        "retention_rule": "Keep SFX tucked under -20 dB so the ongoing sentence is never stepped on.",
    },
    "match_cut": {
        "purpose": "Connect two shots via matching motion, silhouette, or camera axis into one continuous physical move.",
        "primary_sfx": "whip_whoosh",
        "alt_sfx": ["shutter_snap", "whoosh_medium"],
        "mix_db_rel_voice": [-17, -13],
        "duration_sec": [0.26, 0.42],
        "alignment": "peak_exact_cut_frame",
        "retention_rule": "Peak energy must hit the exact match frame (0ms offset) to glue both shots perceptually.",
    },
    "broll_cutaway": {
        "purpose": "Cutaway visual proof illustrating the spoken concept while resting the talking head.",
        "primary_sfx": "air_swell",
        "alt_sfx": ["shutter_snap", "foley_contextual"],
        "mix_db_rel_voice": [-22, -17],
        "duration_sec": [0.22, 0.38],
        "alignment": "center_on_entry",
        "retention_rule": "Pair entry with subtle diegetic foley/ambience matching the B-roll subject (-24 dB) so the cutaway feels real, not stock.",
    },
    "transition_whip_zoom": {
        "purpose": "High-velocity whip pan, speed ramp, or rapid zoom transition between chapters.",
        "primary_sfx": "whip_whoosh",
        "alt_sfx": ["whoosh_fast", "punch_hit"],
        "mix_db_rel_voice": [-15, -11],
        "duration_sec": [0.24, 0.40],
        "alignment": "peak_exact_cut_frame",
        "retention_rule": "Only fire when visual velocity is genuinely high; never slap a whip-whoosh on a slow cut.",
    },
    "transition_scene_shift": {
        "purpose": "Major act turn, narrative pivot, or reveal (e.g. 'Here is the real danger...').",
        "primary_sfx": "riser_to_sub_drop",
        "alt_sfx": ["riser", "sub_drop"],
        "mix_db_rel_voice": [-15, -10],
        "duration_sec": [0.90, 1.80],
        "alignment": "riser_ends_1_frame_before_cut_then_silence_pocket_then_hit",
        "retention_rule": "Insert a 100-180ms silence pocket right before the sub_drop so the viewer's brain leans in.",
    },
    "text_kinetic_reveal": {
        "purpose": "Animated headlines, kinetic captions, or emphasis words appearing on screen.",
        "primary_sfx": "ui_pop",
        "alt_sfx": ["micro_click", "air_swell"],
        "mix_db_rel_voice": [-23, -18],
        "duration_sec": [0.06, 0.11],
        "alignment": "start_on_appear_frame",
        "retention_rule": "Ultra-short (<100ms) high-frequency transient only on hero phrases — NEVER on every single subtitle word.",
    },
    "icon_badge_popup": {
        "purpose": "Icons, checkmarks, warning symbols, logos, or UI badges popping into frame.",
        "primary_sfx": "glass_chime",
        "alt_sfx": ["micro_click", "warning_thud", "ui_pop"],
        "mix_db_rel_voice": [-21, -16],
        "duration_sec": [0.08, 0.18],
        "alignment": "start_on_appear_frame",
        "retention_rule": "Match valence: upward harmonic glass_chime for wins/rules/checkmarks; muted low warning_thud for losses/risks/mistakes.",
    },
    "data_chart_kpi": {
        "purpose": "Financial numbers, percentages (e.g. 2%, $1000, $20), or animated charts drawing on screen.",
        "primary_sfx": "micro_click",
        "alt_sfx": ["glass_chime", "ui_pop"],
        "mix_db_rel_voice": [-22, -17],
        "duration_sec": [0.05, 0.15],
        "alignment": "start_on_value_lock",
        "retention_rule": "Crisp mechanical precision tick conveys mathematical authority without distracting from spoken numbers.",
    },
    "camera_dolly_push": {
        "purpose": "Smooth eased dolly push-in or step-back wide studio autofill reveal.",
        "primary_sfx": "sub_drone",
        "alt_sfx": ["air_swell", "none"],
        "mix_db_rel_voice": [-28, -23],
        "duration_sec": [0.60, 1.40],
        "alignment": "fade_in_with_camera_motion",
        "retention_rule": "Subconscious cinematic weight (50-160 Hz); felt in the chest rather than heard loudly.",
    },
    "camera_crash_zoom_climax": {
        "purpose": "The single highest-stakes punchline or emotional climax in the reel.",
        "primary_sfx": "sub_drop",
        "alt_sfx": ["punch_hit", "riser_to_sub_drop"],
        "mix_db_rel_voice": [-13, -9],
        "duration_sec": [0.80, 1.50],
        "alignment": "land_on_climax_syllable",
        "retention_rule": "Reserve the biggest 808 sub-drop for the #1 climax moment only — if every hit is huge, nothing feels huge.",
    },
    "pattern_interrupt": {
        "purpose": "Deliberate attention reset after 5-8s of steady delivery to prevent viewer scroll-away.",
        "primary_sfx": "shutter_snap",
        "alt_sfx": ["micro_click", "warning_thud", "air_swell"],
        "mix_db_rel_voice": [-19, -15],
        "duration_sec": [0.08, 0.25],
        "alignment": "start_on_interrupt_frame",
        "retention_rule": "Vary texture every time; max 1 pattern interrupt per 5-7s in finance/authority content.",
    },
    "hook_opener": {
        "purpose": "First 0.0-1.0s scroll-stopper establishing authority and pulling attention immediately.",
        "primary_sfx": "sub_drone",
        "alt_sfx": ["shutter_snap", "air_swell"],
        "mix_db_rel_voice": [-20, -15],
        "duration_sec": [0.25, 0.70],
        "alignment": "0.00s_under_hook_entry",
        "retention_rule": "Never drown the first spoken word; use a clean tactile opener or warm sub-swell beneath the voice.",
    },
}

# ---------------------------------------------------------------------------
# 2. Emotional Sound-Design Psychology (Conveying Feelings to the Viewer)
# ---------------------------------------------------------------------------

EMOTIONAL_SFX_PSYCHOLOGY: Dict[str, Dict[str, Any]] = {
    "tension_suspense": {
        "feeling": "Anticipation, stakes rising, leaning forward.",
        "sfx_palette": ["sub_drone", "riser", "micro_click"],
        "frequency_focus": "Low-end weight (45-140 Hz) + high-passed filtered tension sweep",
        "silence_strategy": "Use a 120-200ms sudden drop right before the payoff.",
        "keywords": ["risk", "danger", "lose", "loss", "mistake", "warning", "خسارة", "خسرت", "خطر", "تخاطر"],
    },
    "shock_climax": {
        "feeling": "Gut-punch realization, consequence hitting home.",
        "sfx_palette": ["sub_drop", "punch_hit", "warning_thud"],
        "frequency_focus": "Deep 808 pitch-drop (145 -> 40 Hz) + tight 90 Hz chest transient",
        "silence_strategy": "Clear 150ms of ambient/music energy immediately prior so the hit commands 100% attention.",
        "keywords": ["blown", "gone", "crash", "zero", "bankrupt", "طار", "الحساب", "شكراً", "معلم", "انتهى"],
    },
    "authority_prestige": {
        "feeling": "Calm confidence, mastery, high-trust expert studio presence.",
        "sfx_palette": ["sub_drone", "air_swell", "shutter_snap"],
        "frequency_focus": "Warm lows + silky air (>1.5 kHz); ZERO cartoon pops or cheap template whooshes.",
        "silence_strategy": "Embrace clean studio air between sentences so the speaker's voice feels commanding.",
        "keywords": ["rule", "principle", "strategy", "discipline", "قاعدة", "التزمت", "السوق", "بيكافئ"],
    },
    "curiosity_mystery": {
        "feeling": "Open loop, 'wait — what happens next?'",
        "sfx_palette": ["air_swell", "glass_chime", "riser"],
        "frequency_focus": "Airy mid-high shimmer (1.2-6 kHz) with gentle stereo pan",
        "silence_strategy": "Hold 100ms breath before unveiling the secret.",
        "keywords": ["secret", "why", "how", "one", "واحدة", "السر", "ليه", "إزاي"],
    },
    "clarity_aha_moment": {
        "feeling": "Math clicking into place, relief, 'that makes total sense!'",
        "sfx_palette": ["glass_chime", "micro_click", "air_swell"],
        "frequency_focus": "Clean harmonic overtones (880 Hz + 1320 Hz major 5th), crisp short decay",
        "silence_strategy": "No heavy sub-bass — keep the low end open and bright.",
        "keywords": ["math", "profit", "survive", "keep", "800", "1000", "20", "دولار", "تكمل", "موجود"],
    },
    "urgency_warning": {
        "feeling": "Alertness, sharp boundary, 'do NOT do this.'",
        "sfx_palette": ["warning_thud", "shutter_snap", "micro_click"],
        "frequency_focus": "Dry muted wood/chest knock (110-260 Hz) with zero lingering reverb",
        "silence_strategy": "Snappy tight pacing with dry stops.",
        "keywords": ["never", "stop", "don't", "avoid", "أوعاك", "ما تخاطرش", "استحالة", "ممنوع"],
    },
    "warmth_trust_outro": {
        "feeling": "Resolution, grounded wisdom, memorable brand sign-off.",
        "sfx_palette": ["air_swell", "sub_drone"],
        "frequency_focus": "Soft low-pass exhale + gentle warm sub resolve (-26 dB)",
        "silence_strategy": "Let the final 0.25s breathe naturally after the signature sign-off.",
        "keywords": ["outro", "signoff", "subscribe", "عم دهب", "موجود", "أنا"],
    },
    "momentum_excitement": {
        "feeling": "Forward kinetic drive, energetic progression.",
        "sfx_palette": ["whip_whoosh", "ui_pop", "punch_hit"],
        "frequency_focus": "Dynamic stereo bandpass sweep + crisp transient snap",
        "silence_strategy": "Sync transitions to speech rhythm and musical bars.",
        "keywords": ["fast", "viral", "hype", "boost", "next", "level"],
    },
}

SFX_TAXONOMY: Dict[str, Dict[str, Any]] = {
    "hard_spot": {"examples": ["punch_hit", "shutter_snap", "warning_thud"], "band_hz": [80, 8000], "mix_db_rel_voice": [-16, -11]},
    "foley": {"examples": ["air_swell", "cloth_rustle", "paper_flip"], "band_hz": [250, 6000], "mix_db_rel_voice": [-24, -18]},
    "ambience_room_tone": {"examples": ["studio_room_tone", "sub_drone"], "band_hz": [50, 4000], "mix_db_rel_voice": [-34, -24]},
    "cinematic_designed": {"examples": ["riser", "sub_drop", "whip_whoosh", "whoosh_medium"], "band_hz": [35, 12000], "mix_db_rel_voice": [-16, -10]},
    "social_ui": {"examples": ["ui_pop", "micro_click", "glass_chime"], "band_hz": [800, 10000], "mix_db_rel_voice": [-22, -16]},
}

MUSIC_VIBES: Dict[str, Dict[str, Any]] = {
    "dark_luxury_finance_trap": {
        "bpm_range": [130, 150],
        "effective_bpm": 70,
        "keys": ["C Minor", "F Minor", "D# Minor"],
        "instruments": "Deep 808 sub-bass, sparse dark piano/bell arps, crisp hi-hat rolls",
        "vibe": "Authority, wealth discipline, trading/gold/finance prestige",
        "cut_cadence_beats": [2, 4],
        "keywords": ["gold", "trading", "finance", "money", "risk", "profit", "luxury", "business", "ذهب", "صفقة", "تداول", "مكسب", "خسارة"],
    },
    "tech_saas_minimal": {
        "bpm_range": [115, 126],
        "effective_bpm": 120,
        "keys": ["A Minor", "D Minor", "C Major"],
        "instruments": "Muted analog synth plucks, clean sub-pulse, tight rimshots",
        "vibe": "Precision, engineering clarity, modern AI/SaaS product demos",
        "cut_cadence_beats": [4, 8],
        "keywords": ["ai", "code", "app", "saas", "agent", "tech", "software", "automation", "workflow"],
    },
    "viral_phonk_electro": {
        "bpm_range": [125, 145],
        "effective_bpm": 130,
        "keys": ["F# Minor", "G Minor", "C# Minor"],
        "instruments": "Distorted 808 cowbells, punchy kick, Reese bass",
        "vibe": "High-adrenaline hype edits, cars, gym, fast montage",
        "cut_cadence_beats": [1, 2],
        "keywords": ["hype", "gym", "car", "fast", "phonk", "workout", "sport", "viral", "edit"],
    },
    "cinematic_piano_strings": {
        "bpm_range": [60, 85],
        "effective_bpm": 72,
        "keys": ["D Minor", "A Minor", "G Major"],
        "instruments": "Felt grand piano, legato cello/violin swells, soft orchestral booms",
        "vibe": "Emotional storytelling, documentary weight, inspiring transformation",
        "cut_cadence_beats": [4, 8],
        "keywords": ["story", "cinema", "film", "emotional", "journey", "documentary", "inspire", "drama"],
    },
    "storytelling_lofi": {
        "bpm_range": [70, 90],
        "effective_bpm": 82,
        "keys": ["F Major 7", "C Major 7", "E Minor 9"],
        "instruments": "Rhodes electric piano, dusty vinyl texture, soft swung drums",
        "vibe": "Conversational, relatable education, vlog, calm explainer",
        "cut_cadence_beats": [4, 8],
        "keywords": ["vlog", "tutorial", "chill", "lofi", "explain", "learn", "tips", "study"],
    },
    "upbeat_direct_response_ad": {
        "bpm_range": [105, 124],
        "effective_bpm": 116,
        "keys": ["G Major", "C Major", "Bb Major"],
        "instruments": "Snappy claps/snaps, muted funk guitar, energetic bass groove",
        "vibe": "High-converting social ad, product launch, clear CTA urgency",
        "cut_cadence_beats": [2, 4],
        "keywords": ["ad", "sale", "offer", "shop", "buy", "discount", "launch", "product", "brand", "عرض", "خصم"],
    },
}


# ---------------------------------------------------------------------------
# 3. Intelligent SFX Director Brain (Emotion + Feature + Anti-Spam Planner)
# ---------------------------------------------------------------------------

def infer_emotion_from_text(text: str, default: str = "authority_prestige") -> str:
    """Detect the dominant viewer emotion to convey from Arabic or English script text."""
    blob = (text or "").lower()
    best_emo = default
    best_hits = 0
    for emo, spec in EMOTIONAL_SFX_PSYCHOLOGY.items():
        hits = sum(1 for kw in spec["keywords"] if kw in blob)
        if hits > best_hits:
            best_hits = hits
            best_emo = emo
    return best_emo


def select_sfx_for_event(
    feature: str,
    *,
    emotion: str = "authority_prestige",
    transcript_context: str = "",
    is_speech_active: bool = False,
    prev_sfx: str = "",
    niche: str = "finance_authority",
) -> Dict[str, Any]:
    """
    Choose the exact SFX archetype, gain, duration, and rationale for any editing feature
    while respecting speech intelligibility, emotional storytelling, and anti-whoosh-spam rules.
    """
    feat = EDITING_FEATURE_SFX_MATRIX.get(feature, EDITING_FEATURE_SFX_MATRIX["hard_cut_aroll"])
    resolved_emo = emotion if emotion in EMOTIONAL_SFX_PSYCHOLOGY else infer_emotion_from_text(transcript_context)
    emo_spec = EMOTIONAL_SFX_PSYCHOLOGY[resolved_emo]

    # Pick SFX that fits BOTH the editing feature AND the target emotion, avoiding back-to-back repeats
    candidates = [feat["primary_sfx"]] + list(feat.get("alt_sfx") or [])
    emo_palette = emo_spec["sfx_palette"]
    chosen = feat["primary_sfx"]
    for c in candidates:
        if c in emo_palette and c != prev_sfx:
            chosen = c
            break
    if chosen == prev_sfx and len(candidates) > 1:
        for c in candidates:
            if c != prev_sfx and c != "none":
                chosen = c
                break

    # Anti-whoosh-spam on plain A-roll cuts in high-trust/authority content
    if feature == "hard_cut_aroll" and prev_sfx in ("whoosh_fast", "whoosh_medium", "whip_whoosh", "air_swell"):
        chosen = "none"

    lo_db, hi_db = feat["mix_db_rel_voice"]
    gain_db = round(0.5 * (lo_db + hi_db), 1)
    # Protect dialogue: duck SFX by 4.5 dB if firing while voice is actively speaking
    if is_speech_active and chosen not in ("none", "sub_drone"):
        gain_db = round(gain_db - 4.5, 1)
    # Finance/authority niche stays 2 dB subtler and classier than hype/viral edits
    if niche == "finance_authority" and chosen not in ("none", "sub_drop"):
        gain_db = round(gain_db - 1.5, 1)

    lo_d, hi_d = feat["duration_sec"]
    dur = round(0.5 * (lo_d + hi_d), 2)
    return {
        "feature": feature,
        "emotion": resolved_emo,
        "sfx_type": chosen,
        "gain_db": gain_db,
        "duration_sec": dur,
        "alignment": feat["alignment"],
        "is_speech_active": is_speech_active,
        "rationale": f"{feat['purpose']} Emotion={resolved_emo} ({emo_spec['feeling']}). {feat['retention_rule']}",
    }


def plan_intelligent_sfx_timeline(
    events: List[Dict[str, Any]],
    *,
    niche: str = "finance_authority",
    min_spacing_sec: float = 2.4,
) -> List[Dict[str, Any]]:
    """
    Build a full, fatigue-free, emotion-aware SFX cue sheet across a video timeline.
    Each event dict may contain: t_sec, feature, emotion (optional), text (optional), is_speech_active (bool).
    """
    cues: List[Dict[str, Any]] = []
    prev_sfx = ""
    last_t = -999.0
    for ev in sorted(events, key=lambda x: float(x.get("t_sec", 0.0))):
        t = float(ev.get("t_sec", 0.0))
        feat = str(ev.get("feature") or "hard_cut_aroll")
        text = str(ev.get("text") or "")
        emo = str(ev.get("emotion") or infer_emotion_from_text(text))
        speaking = bool(ev.get("is_speech_active", False))

        # Enforce anti-fatigue spacing except for intentional climax or micro-UI pops
        if (t - last_t) < min_spacing_sec and feat not in ("camera_crash_zoom_climax", "text_kinetic_reveal", "icon_badge_popup"):
            continue

        pick = select_sfx_for_event(
            feat,
            emotion=emo,
            transcript_context=text,
            is_speech_active=speaking,
            prev_sfx=prev_sfx,
            niche=niche,
        )
        if pick["sfx_type"] in ("none", "none_or_air_swell"):
            continue

        align = align_transition_to_cut(pick["sfx_type"], t, duration=pick["duration_sec"])
        pick["t_cut"] = round(t, 3)
        pick["t_start"] = align.get("t_start", round(t, 3))
        pick["t_peak"] = align.get("t_peak", round(t, 3))
        cues.append(pick)
        prev_sfx = pick["sfx_type"]
        last_t = t
    return cues


def match_music_vibe(goal: str, transcript: str = "") -> Dict[str, Any]:
    """Automatically match video topic/transcript to the best music vibe, BPM, key, and beat-cut grid."""
    blob = f"{goal} {transcript}".lower()
    best_id = "dark_luxury_finance_trap"
    best_score = -1
    for vid, spec in MUSIC_VIBES.items():
        score = sum(2 for kw in spec["keywords"] if kw in blob)
        if score > best_score:
            best_score = score
            best_id = vid
    chosen = dict(MUSIC_VIBES[best_id])
    bpm = chosen["effective_bpm"]
    chosen["id"] = best_id
    chosen["beat_sec"] = round(60.0 / bpm, 3)
    chosen["bar_sec"] = round(240.0 / bpm, 3)
    return chosen


def align_transition_to_cut(kind: str, t_cut: float, *, duration: float = 0.5, fps: float = 24.0) -> Dict[str, float]:
    """Compute frame-accurate SFX start/peak/end alignment relative to visual cut t_cut."""
    dt_frame = 1.0 / max(1.0, fps)
    if kind in ("whoosh_fast", "whoosh_medium", "whoosh_heavy", "whip_whoosh", "air_swell"):
        t_start = max(0.0, t_cut - 0.52 * duration)
        return {"t_start": round(t_start, 3), "t_peak": round(t_cut, 3), "t_end": round(t_start + duration, 3)}
    if kind in ("riser", "reverse_swell", "riser_to_sub_drop"):
        t_end = max(0.0, t_cut - dt_frame)
        t_start = max(0.0, t_end - duration)
        return {"t_start": round(t_start, 3), "t_peak": round(t_end, 3), "t_end": round(t_end, 3)}
    if kind in ("sub_drop", "impact", "punch_hit", "ui_pop", "micro_click", "glass_chime", "warning_thud", "shutter_snap"):
        t_start = max(0.0, t_cut - 0.004)
        return {"t_start": round(t_start, 3), "t_peak": round(t_cut, 3), "t_end": round(t_start + duration, 3)}
    if kind == "sub_drone":
        return {"t_start": round(max(0.0, t_cut), 3), "t_peak": round(t_cut + 0.4 * duration, 3), "t_end": round(t_cut + duration, 3)}
    if kind == "j_cut":
        return {"audio_start": round(max(0.0, t_cut - duration), 3), "video_cut": round(t_cut, 3)}
    if kind == "l_cut":
        return {"video_cut": round(t_cut, 3), "audio_end": round(t_cut + duration, 3)}
    return {"t_start": round(max(0.0, t_cut), 3), "t_end": round(t_cut + duration, 3)}


# ---------------------------------------------------------------------------
# 4. Pure NumPy Procedural DSP SFX Synthesizers (12 Archetypes, 48 kHz Stereo)
# ---------------------------------------------------------------------------

def _write_wav(path: Path, samples: np.ndarray, sr: int = 48000) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    clipped = np.clip(samples, -0.95, 0.95)
    pcm = (clipped * 32767.0).astype(np.int16)
    channels = 2 if pcm.ndim == 2 and pcm.shape[1] == 2 else 1
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return path


def _rbj_bpf_sweep(noise: np.ndarray, f_curve: np.ndarray, q: float = 2.4, sr: int = 48000) -> np.ndarray:
    """Block-updated RBJ Audio EQ Cookbook constant-peak-gain Bandpass Filter sweep in pure NumPy."""
    out = np.zeros_like(noise, dtype=np.float32)
    x1 = x2 = y1 = y2 = 0.0
    block = 128
    n = len(noise)
    for start in range(0, n, block):
        end = min(n, start + block)
        f0 = float(np.clip(f_curve[(start + end) // 2], 40.0, sr * 0.45))
        w0 = 2.0 * math.pi * f0 / sr
        alpha = math.sin(w0) / (2.0 * q)
        a0 = 1.0 + alpha
        b0 = alpha / a0
        a1 = (-2.0 * math.cos(w0)) / a0
        a2 = (1.0 - alpha) / a0
        for i in range(start, end):
            x0 = float(noise[i])
            y0 = b0 * (x0 - x2) - a1 * y1 - a2 * y2
            out[i] = y0
            x2, x1 = x1, x0
            y2, y1 = y1, y0
    peak = float(np.max(np.abs(out)) + 1e-6)
    return (out / peak) * 0.85


def synthesize_whoosh_wav(out_path: str | Path, duration: float = 0.45, f_min: float = 300.0, f_max: float = 3200.0, sr: int = 48000, pan_lr: bool = True) -> Path:
    """Bandpass-swept stereo whoosh peaking cleanly at t = 0.5 * duration."""
    n = int(round(duration * sr))
    t = np.linspace(0.0, duration, n, dtype=np.float32)
    rng = np.random.default_rng(101)
    noise = rng.normal(0.0, 1.0, n).astype(np.float32)
    f_curve = f_min + (f_max - f_min) * (np.sin(math.pi * t / duration) ** 2)
    mono = _rbj_bpf_sweep(noise, f_curve, q=2.4, sr=sr) * (np.maximum(0.0, np.sin(math.pi * t / duration)) ** 1.7)
    if pan_lr:
        gl = np.cos(0.5 * math.pi * t / duration)
        gr = np.sin(0.5 * math.pi * t / duration)
        return _write_wav(Path(out_path), np.stack([mono * gl, mono * gr], axis=1), sr=sr)
    return _write_wav(Path(out_path), mono, sr=sr)


def synthesize_whip_whoosh_wav(out_path: str | Path, duration: float = 0.28, sr: int = 48000) -> Path:
    """Fast high-velocity Doppler whip-whoosh for match cuts and whip-zooms."""
    return synthesize_whoosh_wav(out_path, duration=duration, f_min=480.0, f_max=5400.0, sr=sr, pan_lr=True)


def synthesize_air_swell_wav(out_path: str | Path, duration: float = 0.34, sr: int = 48000) -> Path:
    """Whisper-soft cinema air breath for subtle J-cuts, L-cuts, and step-back camera reveals."""
    n = int(round(duration * sr))
    t = np.linspace(0.0, duration, n, dtype=np.float32)
    rng = np.random.default_rng(109)
    noise = rng.normal(0.0, 1.0, n).astype(np.float32)
    f_curve = 220.0 + 950.0 * (np.maximum(0.0, np.sin(math.pi * t / duration)) ** 1.4)
    mono = _rbj_bpf_sweep(noise, f_curve, q=1.5, sr=sr) * (np.maximum(0.0, np.sin(math.pi * t / duration)) ** 2.0) * 0.65
    return _write_wav(Path(out_path), np.stack([mono, mono], axis=1), sr=sr)


def synthesize_riser_wav(out_path: str | Path, duration: float = 1.4, f0: float = 120.0, f1: float = 2100.0, sr: int = 48000) -> Path:
    """Exponential tension riser (chirp + swept noise) ending with an abrupt 3ms anti-click cut."""
    n = int(round(duration * sr))
    t = np.linspace(0.0, duration, n, dtype=np.float32)
    ratio = f1 / f0
    phase = 2.0 * math.pi * f0 * (duration / math.log(ratio)) * (np.power(ratio, t / duration) - 1.0)
    tone = 0.42 * np.tanh(1.4 * np.sin(phase))
    rng = np.random.default_rng(202)
    noise = rng.normal(0.0, 1.0, n).astype(np.float32)
    f_curve = f0 * np.power(ratio, t / duration)
    air = 0.58 * _rbj_bpf_sweep(noise, f_curve, q=3.0, sr=sr)
    env = np.power(t / max(0.01, duration), 2.3)
    tail = min(n, int(0.003 * sr))
    env[-tail:] *= np.linspace(1.0, 0.0, tail, dtype=np.float32)
    sig = (tone + air) * env * 0.85
    return _write_wav(Path(out_path), np.stack([sig, sig], axis=1), sr=sr)


def synthesize_sub_drop_wav(out_path: str | Path, duration: float = 1.4, f_start: float = 148.0, f_end: float = 40.0, sr: int = 48000) -> Path:
    """Warm 808-style pitch-dropping sub-hit audible on both studio monitors and phone speakers."""
    n = int(round(duration * sr))
    t = np.linspace(0.0, duration, n, dtype=np.float32)
    tau_p = 0.045
    phase = 2.0 * math.pi * (f_end * t + (f_start - f_end) * tau_p * (1.0 - np.exp(-t / tau_p)))
    env = np.minimum(t / 0.004, 1.0) * np.exp(-t / 0.52)
    sig = np.tanh(1.8 * np.sin(phase)) * env * 0.90
    return _write_wav(Path(out_path), np.stack([sig, sig], axis=1), sr=sr)


def synthesize_punch_hit_wav(out_path: str | Path, duration: float = 0.35, sr: int = 48000) -> Path:
    """Tight cinematic chest thump + crisp transient impact for act turns and crash zooms."""
    n = int(round(duration * sr))
    t = np.linspace(0.0, duration, n, dtype=np.float32)
    body = np.sin(2.0 * math.pi * (55.0 * t + 110.0 * 0.018 * (1.0 - np.exp(-t / 0.018)))) * np.exp(-t / 0.085)
    rng = np.random.default_rng(303)
    crack = rng.normal(0.0, 1.0, n).astype(np.float32) * np.exp(-t / 0.012) * 0.45
    sig = np.tanh(1.6 * (body + crack)) * 0.90
    return _write_wav(Path(out_path), np.stack([sig, sig], axis=1), sr=sr)


def synthesize_ui_pop_wav(out_path: str | Path, duration: float = 0.09, sr: int = 48000) -> Path:
    """Crisp upward-pitch bubble pop (320 -> 900 Hz) for kinetic captions and stat badges."""
    n = int(round(duration * sr))
    t = np.linspace(0.0, duration, n, dtype=np.float32)
    phase = 2.0 * math.pi * (900.0 * t - 580.0 * 0.012 * (1.0 - np.exp(-t / 0.012)))
    env = np.minimum(t / 0.002, 1.0) * np.exp(-t / 0.018)
    sig = np.sin(phase) * env * 0.85
    return _write_wav(Path(out_path), np.stack([sig, sig], axis=1), sr=sr)


def synthesize_micro_click_wav(out_path: str | Path, duration: float = 0.055, sr: int = 48000) -> Path:
    """Ultra-crisp precision mechanical tick for numbers, KPIs, and data charts."""
    n = int(round(duration * sr))
    t = np.linspace(0.0, duration, n, dtype=np.float32)
    sig = (0.7 * np.sin(2.0 * math.pi * 2400.0 * t) + 0.4 * np.sin(2.0 * math.pi * 4100.0 * t)) * np.exp(-t / 0.006)
    return _write_wav(Path(out_path), np.stack([sig, sig], axis=1) * 0.85, sr=sr)


def synthesize_glass_chime_wav(out_path: str | Path, duration: float = 0.24, sr: int = 48000) -> Path:
    """Warm major-fifth harmonic glass ping for 'aha!' clarity moments and positive badges."""
    n = int(round(duration * sr))
    t = np.linspace(0.0, duration, n, dtype=np.float32)
    s1 = np.sin(2.0 * math.pi * 880.0 * t)
    s2 = 0.55 * np.sin(2.0 * math.pi * 1318.5 * t)
    s3 = 0.25 * np.sin(2.0 * math.pi * 1760.0 * t)
    env = np.minimum(t / 0.003, 1.0) * np.exp(-t / 0.065)
    sig = (s1 + s2 + s3) * env * 0.55
    return _write_wav(Path(out_path), np.stack([sig, sig], axis=1), sr=sr)


def synthesize_warning_thud_wav(out_path: str | Path, duration: float = 0.18, sr: int = 48000) -> Path:
    """Dry muted low-mid knock (135 -> 78 Hz) for warnings, rules, and 'do NOT do this' moments."""
    n = int(round(duration * sr))
    t = np.linspace(0.0, duration, n, dtype=np.float32)
    phase = 2.0 * math.pi * (78.0 * t + 57.0 * 0.020 * (1.0 - np.exp(-t / 0.020)))
    env = np.minimum(t / 0.003, 1.0) * np.exp(-t / 0.038)
    sig = np.tanh(1.5 * np.sin(phase)) * env * 0.85
    return _write_wav(Path(out_path), np.stack([sig, sig], axis=1), sr=sr)


def synthesize_shutter_snap_wav(out_path: str | Path, duration: float = 0.11, sr: int = 48000) -> Path:
    """Tactile mechanical camera shutter snap for pattern interrupts and authority hooks."""
    n = int(round(duration * sr))
    t = np.linspace(0.0, duration, n, dtype=np.float32)
    rng = np.random.default_rng(404)
    noise = rng.normal(0.0, 1.0, n).astype(np.float32)
    e1 = np.exp(-t / 0.007)
    t2 = np.maximum(0.0, t - 0.032)
    e2 = np.where(t >= 0.032, np.exp(-t2 / 0.009) * 0.75, 0.0)
    sig = _rbj_bpf_sweep(noise, np.full(n, 2600.0, dtype=np.float32), q=1.8, sr=sr) * (e1 + e2)
    return _write_wav(Path(out_path), np.stack([sig, sig], axis=1) * 0.85, sr=sr)


def synthesize_sub_drone_wav(out_path: str | Path, duration: float = 1.2, freq: float = 65.4, sr: int = 48000) -> Path:
    """Warm cinematic low-end sub-swell (C2 = 65.4 Hz) for authority dolly pushes & outro resolves."""
    n = int(round(duration * sr))
    t = np.linspace(0.0, duration, n, dtype=np.float32)
    wave_sig = 0.75 * np.sin(2.0 * math.pi * freq * t) + 0.25 * np.sin(2.0 * math.pi * (freq * 2.0) * t)
    env = np.maximum(0.0, np.sin(math.pi * t / duration)) ** 1.6
    sig = np.tanh(1.2 * wave_sig) * env * 0.65
    return _write_wav(Path(out_path), np.stack([sig, sig], axis=1), sr=sr)


def synthesize_sfx_by_name(sfx_type: str, out_path: str | Path, duration: Optional[float] = None) -> Path:
    """Unified factory that renders any planned SFX archetype to a 48 kHz stereo WAV."""
    p = Path(out_path)
    if sfx_type in ("whoosh_fast", "whoosh_medium", "whoosh_heavy"):
        return synthesize_whoosh_wav(p, duration=duration or 0.42)
    if sfx_type == "whip_whoosh":
        return synthesize_whip_whoosh_wav(p, duration=duration or 0.28)
    if sfx_type == "air_swell":
        return synthesize_air_swell_wav(p, duration=duration or 0.34)
    if sfx_type in ("riser", "reverse_swell", "riser_to_sub_drop"):
        return synthesize_riser_wav(p, duration=duration or 1.3)
    if sfx_type == "sub_drop":
        return synthesize_sub_drop_wav(p, duration=duration or 1.4)
    if sfx_type in ("punch_hit", "impact"):
        return synthesize_punch_hit_wav(p, duration=duration or 0.35)
    if sfx_type == "ui_pop":
        return synthesize_ui_pop_wav(p, duration=duration or 0.09)
    if sfx_type == "micro_click":
        return synthesize_micro_click_wav(p, duration=duration or 0.055)
    if sfx_type == "glass_chime":
        return synthesize_glass_chime_wav(p, duration=duration or 0.24)
    if sfx_type == "warning_thud":
        return synthesize_warning_thud_wav(p, duration=duration or 0.18)
    if sfx_type == "shutter_snap":
        return synthesize_shutter_snap_wav(p, duration=duration or 0.11)
    if sfx_type == "sub_drone":
        return synthesize_sub_drone_wav(p, duration=duration or 1.2)
    return synthesize_air_swell_wav(p, duration=duration or 0.30)


# ---------------------------------------------------------------------------
# 5. Broadcast Stem Mixer (Vocal Pocket EQ + Sidechain Ducking + EBU R128)
# ---------------------------------------------------------------------------

def mix_master_stems_ffmpeg(
    voice_path: str | Path,
    output_audio: str | Path,
    *,
    music_path: Optional[str | Path] = None,
    sfx_path: Optional[str | Path] = None,
    music_gain_db: float = -16.0,
    sfx_gain_db: float = -10.0,
) -> Dict[str, Any]:
    """
    Mix Dialogue + Sidechain-Ducked Vocal-Pocket Music + SFX into an EBU R128 -14 LUFS,
    True Peak <= -1.0 dBFS broadcast master (native FFmpeg on Windows & Termux).
    """
    out = Path(output_audio).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    inputs = ["-i", str(voice_path)]
    filters = [
        "[0:a]highpass=f=90:p=2,equalizer=f=320:t=q:w=1.5:g=-2.5,equalizer=f=3200:t=q:w=1.2:g=1.5,asplit=2[vox_mix][vox_sc]"
    ]
    mix_labels = ["[vox_mix]"]
    idx = 1

    if music_path and Path(music_path).is_file():
        inputs += ["-stream_loop", "-1", "-i", str(music_path)]
        filters.append(
            f"[{idx}:a]volume={music_gain_db}dB,highpass=f=60:p=2,equalizer=f=2200:t=q:w=0.9:g=-4.0[mus_eq];"
            "[mus_eq][vox_sc]sidechaincompress=threshold=0.03:ratio=5:attack=15:release=220:makeup=1[mus_duck]"
        )
        mix_labels.append("[mus_duck]")
        idx += 1

    if sfx_path and Path(sfx_path).is_file():
        inputs += ["-i", str(sfx_path)]
        filters.append(f"[{idx}:a]volume={sfx_gain_db}dB[sfx_lvl]")
        mix_labels.append("[sfx_lvl]")
        idx += 1

    if len(mix_labels) > 1:
        filters.append(
            f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:dropout_transition=0:normalize=0,"
            "loudnorm=I=-14.0:TP=-1.5:LRA=11,alimiter=limit=0.82:level=disabled[aout]"
        )
    else:
        filters.append("[vox_mix]loudnorm=I=-14.0:TP=-1.5:LRA=11,alimiter=limit=0.82:level=disabled[aout]")

    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(filters), "-map", "[aout]", "-ar", "48000", "-ac", "2", str(out)],
        check=True,
        timeout=180,
    )
    return {"ok": True, "output_audio": str(out), "stems_mixed": len(mix_labels)}


def get_sound_director_brief() -> str:
    """Compact system-prompt brief teaching the Agentic Brain deep SFX intelligence & retention psychology."""
    return (
        "## SOUND DESIGN & RETENTION SFX BRAIN (MANDATORY):\n"
        "- Match every SFX to BOTH the editing feature AND the viewer emotion: "
        "A-roll cuts = clean breath or whisper-soft air_swell (NEVER whoosh-spam consecutive cuts); "
        "J-cuts/L-cuts = high-passed air_swell; Match cuts / whip-zooms = Doppler whip_whoosh peaking on exact cut frame; "
        "B-roll cutaways = contextual diegetic foley + soft air entry; "
        "Kinetic text = ultra-short ui_pop/micro_click on hero words only; "
        "Icons/badges = upward glass_chime (positive/clarity) vs dry warning_thud (risk/mistake); "
        "Numbers/KPIs = precision micro_click; Camera dollies = subconscious sub_drone (-26 dB); "
        "Climax punchline = 150ms silence pocket -> 808 sub_drop + punch_hit.\n"
        "- NEVER fire a transition SFX while the speaker is mid-sentence; duck SFX -4.5 dB if speech is active.\n"
        "- Broadcast Mastering: Vocal EQ (HPF 90Hz, -2.5dB @ 320Hz, +1.5dB @ 3.2kHz) + EBU R128 (-14 LUFS, TP <= -1.5 dBFS).\n"
    )
