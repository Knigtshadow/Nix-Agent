"""Deep Viral/Cinema Knowledge Base & Algorithmic Creativity Brain for Nix-Agent-2.

Teaches Nix-Agent-2's core brain:
  1. Elite Cinema, Motion Design & Viral Editing Principles (Walter Murch's Rule of Six,
     Eye-Trace Continuity, Slow-Zoom Narrative Gravity, Minimalist Negative Space,
     Compositional Dividers, Seamless Loop Engineering, and Numbers-to-Narratives).
  2. 6 Distinct Viral/Cinema Style Archetypes (beyond single hardcoded templates).
  3. Algorithmic Creativity Scripts:
     - `extract_visual_metaphors()`: bilingual Arabic/English script -> procedural visual metaphors.
     - `compute_retention_energy_curve()`: non-linear viral energy wave replacing flat pacing.
     - `generate_creative_treatments()`: SCAMPER + Constraint-Mutation divergent/convergent ideation
       scored by Murch's Rule of Six, Eye-Trace Continuity, Novelty, and Strict Subject Preservation.
  4. Persistent Knowledge Seeding into `TemporalFactStore` (`memory_fts.py`) & `.nix/rules/learned.md`.
"""

from __future__ import annotations

import hashlib
import math
import random
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------------------
# 1. Curated Elite Cinema, Motion Design & Viral Editing Knowledge Base
# ---------------------------------------------------------------------------

ELITE_CREATIVE_HUBS: List[Dict[str, str]] = [
    {
        "hub": "No Film School",
        "domain": "Editing Psychology & Camera Grammar",
        "url": "https://nofilmschool.com/2018/08/editing-eye-trace-mind-rule-six-incorrect",
        "core_lesson": "Walter Murch's Rule of Six (Emotion 51%, Story 23%, Rhythm 10%, Eye-Trace 7%, 2D Plane 5%, 3D Space 4%): never force viewer eyes to jump blindly across cuts.",
    },
    {
        "hub": "No Film School (Slow Zoom)",
        "domain": "Intimacy & Timeline Preservation",
        "url": "https://nofilmschool.com/zoom-shots-mean-intimacy",
        "core_lesson": "A cut is a blink that breaks time; a slow zoom-in preserves the timeline and creates hypnotic 'tunnel vision' narrative gravity on high-stakes lines.",
    },
    {
        "hub": "Motionographer",
        "domain": "Minimalist Motion & Data Storytelling",
        "url": "https://motionographer.com/2024/12/10/motionographers-crystal-ball-2025-motion-design-predictions-part-1/",
        "core_lesson": "Impact through restraint: bold typography, generous negative space, and transforming static numbers into emotional visual narratives.",
    },
    {
        "hub": "School of Motion",
        "domain": "Kinetic Typography & Motion Craft",
        "url": "https://schoolofmotion.com/blog/kinetic-typography-after-effects-part-1",
        "core_lesson": "Sync typography animation directly to audio accents and layer markers; design visual hierarchy before animating.",
    },
    {
        "hub": "CineD",
        "domain": "Shot Composition & Visual Dividers",
        "url": "https://www.cined.com/using-lines-in-shot-composition-a-journey-of-visual-mastery-with-film-examples/",
        "core_lesson": "Use leading lines, rule-of-thirds focal intersections, and vertical frame dividers to visually contrast opposing concepts (e.g., Discipline vs. Emotion).",
    },
    {
        "hub": "ShotDeck",
        "domain": "Cinematic Visual Language & Spatial Transitions",
        "url": "https://community.shotdeck.com/tuesday-drops/decide-to-leave-the-last-of-us-film-screenshots/",
        "core_lesson": "Collapse physical and conceptual space via seamless match-cuts and layered spatial transitions where camera motion mirrors inner emotion.",
    },
    {
        "hub": "Pixflow Retention Editing",
        "domain": "Short-Form Attention & Pacing",
        "url": "https://pixflow.net/blog/youtube-video-retention-editing/",
        "core_lesson": "Invisible J/L-cuts, deliberate pattern interrupts matched to audience niche (never over-editing finance/authority audiences), and audio-led momentum.",
    },
]

MURCH_RULE_OF_SIX: Dict[str, float] = {
    "emotion": 0.51,
    "story": 0.23,
    "rhythm": 0.10,
    "eye_trace": 0.07,
    "plane_2d": 0.05,
    "space_3d": 0.04,
}

# ---------------------------------------------------------------------------
# 2. Six Elite Viral & Cinematic Style Archetypes (Strict Subject Preservation)
# ---------------------------------------------------------------------------

VIRAL_STYLE_ARCHETYPES: Dict[str, Dict[str, Any]] = {
    "depth_masked_typography": {
        "name": "Depth-Masked Monumental Typography",
        "inspired_by": "Modern Cinema Reels / Motionographer",
        "mechanic": "Isolate the untouched speaker via RVM/SAM3 matting and place giant bold kinetic typography BEHIND the speaker's shoulders for instant 3D studio depth.",
        "camera_grammar": "Slow tunnel-vision dolly push-in (1.00x -> 1.16x) preserving eye-trace.",
        "sfx_signature": "Deep sub_drone + crisp shutter_snap on depth reveal.",
        "best_for": ["authority", "hooks", "bold_rules", "finance"],
        "novelty_base": 0.92,
    },
    "documentary_cutout_editorial": {
        "name": "Documentary Cutout & Visual Proof",
        "inspired_by": "Johnny Harris / Vox / MagnatesMedia",
        "mechanic": "Layer tactile paper/chart cutouts, animated red-line trend arrows, and split-frame visual dividers in the upper/side negative space while A-roll audio drives the story via L-cuts.",
        "camera_grammar": "Step-back progressive-bokeh wide reveals (0.98x -> 0.86x) giving room for editorial proof.",
        "sfx_signature": "Air swells + crisp micro_clicks on data points + dry warning_thud on mistakes.",
        "best_for": ["math", "explainer", "storytelling", "case_study"],
        "novelty_base": 0.88,
    },
    "zen_luxury_authority": {
        "name": "Zen Minimalist Luxury Authority",
        "inspired_by": "Motionographer Zen / Dark-Luxury Studio",
        "mechanic": "Maximum restraint: generous negative space, box-free shadowed hero keywords with CC Light Sweep sheen, at most 1 sleek frosted-glass KPI card per chapter, zero visual clutter.",
        "camera_grammar": "Ultra-smooth eased sub-pixel dollies + subtle gimbal breathing (zero jarring whip-cuts).",
        "sfx_signature": "Sparse warm sub_drone, clean breath cuts, 140ms silence pocket before single climax 808 sub_drop.",
        "best_for": ["finance", "trading", "executive", "brand_trust"],
        "novelty_base": 0.84,
    },
    "high_velocity_storyteller": {
        "name": "Eye-Trace Locked High-Velocity Storyteller",
        "inspired_by": "Devin Jatho / Kinetic Retention Editors",
        "mechanic": "Match-cut rhythm synced to hand gestures and stressed syllables, rapid 2-3 word kinetic pop-ins anchored to the exact eye-trace corridor, and split-screen before/after contrasts.",
        "camera_grammar": "Alternating tight punch-ins (1.22x) and wide autofill resets (0.88x) on completed clause boundaries.",
        "sfx_signature": "Tactile ui_pop, micro_click, whip_whoosh strictly on fast scale jumps.",
        "best_for": ["tips", "lists", "high_energy", "young_audience"],
        "novelty_base": 0.86,
    },
    "visual_metaphor_cinema": {
        "name": "Show-Don't-Tell Visual Metaphor Engine",
        "inspired_by": "ShotDeck / CineD / Narrative Cinema",
        "mechanic": "Translates abstract spoken nouns ('blown account', 'revenge trade', 'close the screen') into procedural visual metaphors (collapsing equity line, vertical contrast divider, screen power-off wipe).",
        "camera_grammar": "Crash-zoom (ease_out_expo) synced to metaphor climax + slow pull-back resolve.",
        "sfx_signature": "Filtered riser -> 140ms silence pocket -> layered 808 sub_drop + punch_hit.",
        "best_for": ["warnings", "psychology", "revenge_trading", "emotional_turn"],
        "novelty_base": 0.94,
    },
    "seamless_loop_hook_master": {
        "name": "Seamless Infinite-Loop Viral Architecture",
        "inspired_by": "130%+ Retention Short-Form Masters",
        "mechanic": "Frames the opening 0.0-1.5s visual/audio entry and final 1.0s audio/camera pull-back so the end flows rhythmically straight back into frame 0, boosting re-watches and completion rate.",
        "camera_grammar": "Matching start/end zoom scale (1.00x -> dynamic arc -> 1.00x resolve) with bridged room tone.",
        "sfx_signature": "Reverse air_swell bridging the last 0.25s cleanly into the 0.00s opener.",
        "best_for": ["short_reels", "viral_hooks", "punchy_rules"],
        "novelty_base": 0.90,
    },
}

# ---------------------------------------------------------------------------
# 3. Algorithmic Creativity Scripts (Metaphor Extraction + Energy Wave + SCAMPER)
# ---------------------------------------------------------------------------

_METAPHOR_RULES: List[Dict[str, Any]] = [
    {
        "id": "vanishing_equity_collapse",
        "keywords": ["طار", "يطير", "خسارة", "خسرت", "خسارتك", "blown", "crash", "lose", "loss", "zero"],
        "visual_metaphor": "Animated plunging red equity curve + cracking balance counter in upper safe zone.",
        "emotion": "shock_climax",
        "recommended_sfx": "riser -> 140ms silence -> sub_drop + punch_hit",
    },
    {
        "id": "exponential_risk_tower",
        "keywords": ["بحجم أكبر", "20%", "أكبر", "مضاعفة", "leverage", "all-in", "double", "bigger"],
        "visual_metaphor": "3-step rising risk tower (1x -> 2x -> 4x!) shifting from gold to crimson.",
        "emotion": "urgency_warning",
        "recommended_sfx": "escalating micro_click ticks + warning_thud",
    },
    {
        "id": "split_world_divider",
        "keywords": ["تحليل", "زعل", "الشاطر", "موجود", "vs", "instead", "emotion", "discipline"],
        "visual_metaphor": "CineD vertical framing divider splitting two worlds (Discipline vs. Emotion / Smart vs. Survivor).",
        "emotion": "clarity_aha_moment",
        "recommended_sfx": "dry warning_thud on wrong side -> bright glass_chime on winning side",
    },
    {
        "id": "monitor_power_down_wipe",
        "keywords": ["اقفل الشاشة", "توقف", "بكرة", "stop", "close", "walk away", "screen"],
        "visual_metaphor": "Clean checklist lockup + crisp horizontal power-off bar accent signaling disciplined reset.",
        "emotion": "warmth_trust_outro",
        "recommended_sfx": "tactile shutter_snap + warm resolving air_swell",
    },
    {
        "id": "precision_math_ledger",
        "keywords": ["1000", "800", "200", "20", "80", "60", "2%", "دولار", "واحد لاتنين", "ratio", "percent"],
        "visual_metaphor": "Motionographer Numbers-to-Narrative sleek glass counter ticking cleanly to exact spoken values.",
        "emotion": "clarity_aha_moment",
        "recommended_sfx": "crisp mechanical micro_click + subtle glass_chime on final net gain",
    },
]

_SCAMPER_OPERATORS = [
    ("Substitute", "Replace standard bottom caption on the hook with behind-the-subject depth typography."),
    ("Combine", "Pair slow tunnel-vision zoom with a silent 140ms pre-climax air pocket for maximum tension."),
    ("Adapt", "Adapt documentary vertical frame-divider composition to contrast the mistake vs. the rule."),
    ("Modify", "Shift graphic density into a non-linear retention wave (high hook -> calm trust -> explosive climax)."),
    ("Eliminate", "Strip all caption boxes and decorative clutter so untouched speaker eye-contact commands 100% focus."),
    ("Reverse", "Lead with the consequence visual metaphor first, then pull back via step-back autofill to reveal the rule."),
]


def extract_visual_metaphors(transcript: str) -> List[Dict[str, Any]]:
    """Algorithmically parse Arabic/English script text into concrete Show-Don't-Tell visual metaphors."""
    blob = (transcript or "").lower()
    matched: List[Dict[str, Any]] = []
    for rule in _METAPHOR_RULES:
        hits = [kw for kw in rule["keywords"] if kw in blob]
        if hits:
            matched.append({
                "metaphor_id": rule["id"],
                "triggered_by": hits[:4],
                "visual_metaphor": rule["visual_metaphor"],
                "emotion": rule["emotion"],
                "recommended_sfx": rule["recommended_sfx"],
            })
    return matched


def compute_retention_energy_curve(duration_sec: float, beat_count: int = 7) -> List[Dict[str, Any]]:
    """
    Compute a non-linear Viral Retention Energy Wave instead of flat repetitive pacing:
      Hook Surge (0.95) -> Trust Breathing Valley (0.45) -> Rising Proof (0.68..0.85)
      -> Pre-Climax Silence Dip (0.15) -> Climax Spike (1.00) -> Clean Outro/Loop Resolve (0.55).
    """
    n = max(3, int(beat_count))
    dt = max(1.0, float(duration_sec)) / float(n)
    curve: List[Dict[str, Any]] = []
    for i in range(n):
        u = i / max(1.0, n - 1.0)
        if i == 0:
            energy, phase, move = 0.95, "HOOK_SURGE", "eased_dolly_push_in"
        elif i == 1:
            energy, phase, move = 0.48, "TRUST_VALLEY", "steady_eye_trace_cu"
        elif i == n - 1:
            energy, phase, move = 0.55, "OUTRO_LOOP_RESOLVE", "autofill_pull_back"
        elif i == n - 2:
            energy, phase, move = 1.00, "CLIMAX_SPIKE", "crash_zoom_with_140ms_silence_pocket"
        else:
            energy = round(0.62 + 0.24 * math.sin(math.pi * u), 2)
            phase = "ESCALATING_PROOF"
            move = "step_back_autofill_wide" if i % 2 == 0 else "slow_tension_creep_in"
        curve.append({
            "beat_index": i + 1,
            "approx_start_sec": round(i * dt, 2),
            "approx_end_sec": round((i + 1) * dt, 2),
            "phase": phase,
            "energy_0_to_1": energy,
            "recommended_camera": move,
            "graphic_density": "high" if energy >= 0.85 else ("medium" if energy >= 0.60 else "minimal_breathing"),
        })
    return curve


@dataclass
class CreativeTreatment:
    treatment_id: str
    title: str
    style_id: str
    scamper_twist: str
    hook_design: str
    metaphors: List[str]
    energy_curve_summary: str
    subject_preserved: bool
    murch_score: float
    novelty_score: float
    composite_score: float
    blueprint: Dict[str, Any] = field(default_factory=dict)


def generate_creative_treatments(
    transcript: str,
    *,
    duration_sec: float = 30.0,
    beat_count: int = 7,
    n_variants: int = 5,
    preserve_subject: bool = True,
    seed: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Divergent-Convergent Algorithmic Creativity Engine:
    Generates N distinct creative reel treatments by recombining Style Archetypes,
    SCAMPER creative mutations, extracted Visual Metaphors, and the Retention Energy Wave,
    then ranks them using Walter Murch's Rule of Six + Novelty + Strict Subject Preservation.
    """
    metaphors = extract_visual_metaphors(transcript)
    energy_curve = compute_retention_energy_curve(duration_sec, beat_count)
    rng_seed = seed if seed is not None else int(hashlib.sha256((transcript or "nix").encode("utf-8")).hexdigest()[:8], 16)
    rng = random.Random(rng_seed)

    style_keys = list(VIRAL_STYLE_ARCHETYPES.keys())
    rng.shuffle(style_keys)
    chosen_styles = style_keys[: max(1, min(n_variants, len(style_keys)))]

    treatments: List[CreativeTreatment] = []
    for idx, sk in enumerate(chosen_styles):
        arch = VIRAL_STYLE_ARCHETYPES[sk]
        op_name, op_desc = _SCAMPER_OPERATORS[idx % len(_SCAMPER_OPERATORS)]

        # Quantitative Murch Rule of Six scoring
        emotion_s = 0.94 if (metaphors or sk in ("visual_metaphor_cinema", "zen_luxury_authority")) else 0.82
        story_s = 0.92 if len(metaphors) >= 2 else 0.84
        rhythm_s = 0.93 if beat_count >= 5 else 0.85
        eye_trace_s = 0.96 if preserve_subject else 0.80
        plane_2d_s = 0.92
        space_3d_s = 0.95 if sk in ("depth_masked_typography", "documentary_cutout_editorial") else 0.86

        murch = round(
            emotion_s * MURCH_RULE_OF_SIX["emotion"]
            + story_s * MURCH_RULE_OF_SIX["story"]
            + rhythm_s * MURCH_RULE_OF_SIX["rhythm"]
            + eye_trace_s * MURCH_RULE_OF_SIX["eye_trace"]
            + plane_2d_s * MURCH_RULE_OF_SIX["plane_2d"]
            + space_3d_s * MURCH_RULE_OF_SIX["space_3d"],
            4,
        )
        novelty = round(min(0.99, arch["novelty_base"] + (0.04 if metaphors else 0.0)), 3)
        composite = round(0.65 * murch + 0.35 * novelty, 4)

        treatments.append(
            CreativeTreatment(
                treatment_id=f"idea_{idx + 1}_{sk}",
                title=f"{arch['name']} + {op_name} Twist",
                style_id=sk,
                scamper_twist=f"[{op_name}] {op_desc}",
                hook_design=f"A-roll untouched subject hook (0-3s): {arch['mechanic'][:120]}",
                metaphors=[m["metaphor_id"] for m in metaphors],
                energy_curve_summary=" -> ".join(f"{b['phase']}({b['energy_0_to_1']})" for b in energy_curve[:4]) + " -> CLIMAX(1.0) -> RESOLVE(0.55)",
                subject_preserved=preserve_subject,
                murch_score=murch,
                novelty_score=novelty,
                composite_score=composite,
                blueprint={
                    "camera_grammar": arch["camera_grammar"],
                    "sfx_signature": arch["sfx_signature"],
                    "inspired_by": arch["inspired_by"],
                    "subject_rule": "STRICT_PRESERVE_ORIGINAL_PIXELS" if preserve_subject else "STYLED",
                },
            )
        )

    treatments.sort(key=lambda t: t.composite_score, reverse=True)
    return {
        "winning_treatment": asdict(treatments[0]),
        "all_treatments": [asdict(t) for t in treatments],
        "visual_metaphors_extracted": metaphors,
        "retention_energy_curve": energy_curve,
        "knowledge_hubs_used": [h["hub"] for h in ELITE_CREATIVE_HUBS],
    }


def seed_creative_knowledge_to_memory(workspace: str | Path) -> Dict[str, Any]:
    """Persist elite viral/cinema knowledge & algorithmic creativity rules into SQLite TemporalFactStore & learned.md."""
    ws = Path(workspace).resolve()
    seeded_facts = 0
    try:
        from ..memory_fts import TemporalFactStore
        tfs = TemporalFactStore(ws / "data" / "adk" / "memory" / "temporal_facts.db")
        for hub in ELITE_CREATIVE_HUBS:
            tfs.upsert_fact("cinema_brain", f"hub:{hub['hub']}", f"{hub['core_lesson']} ({hub['url']})")
            seeded_facts += 1
        for sk, arch in VIRAL_STYLE_ARCHETYPES.items():
            tfs.upsert_fact("viral_style", sk, f"{arch['name']}: {arch['mechanic']}")
            seeded_facts += 1
    except Exception:
        pass

    rules_file = ws / ".nix" / "rules" / "learned.md"
    rules_file.parent.mkdir(parents=True, exist_ok=True)
    marker = "## Algorithmic Creativity & Elite Cinema Brain"
    existing = rules_file.read_text(encoding="utf-8") if rules_file.exists() else ""
    if marker not in existing:
        block = (
            f"\n{marker}\n"
            "- Prioritize Walter Murch's Rule of Six (Emotion 51% > Story 23% > Rhythm 10% > Eye-Trace 7%).\n"
            "- Sculpt a non-linear Retention Energy Wave (Hook Surge -> Trust Valley -> Rising Proof -> 140ms Silence -> Climax -> Loop Resolve) instead of flat repetitive cuts.\n"
            "- Generate and score multiple SCAMPER creative treatments + Show-Don't-Tell visual metaphors before rendering.\n"
            "- Always preserve untouched subject pixels unless explicitly asked to alter the subject.\n"
        )
        rules_file.write_text(existing + block, encoding="utf-8")

    return {"ok": True, "seeded_temporal_facts": seeded_facts, "learned_rules_path": str(rules_file)}
