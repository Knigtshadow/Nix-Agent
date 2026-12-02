"""Cognitive Intelligence, Analytical/Logical/Creative Thinking & Continuous Visual-Feeding Engine for Nix-Agent-2.

Directly connects visual learning to the creative algorithm (Windows & Termux native, pure OpenCV/NumPy/SQLite):
  1. VisualFeederEngine: Ingests reference viral reels, cinema clips, or stills via OpenCV computer vision,
     extracting their quantitative Visual Genome (shot rhythm, cuts/min, motion energy, contrast/saturation mood,
     top/bottom negative space, and edge density) into SQLite WAL (`visual_genomes.db`).
  2. Closed-Loop Algorithmic Reflection: Computes live `learned_style_weights` & pacing targets from all fed
     visual references and injects them directly into `creative_director_brain.generate_creative_treatments()`.
  3. DualProcessBrain:
     - Analytical Mode: First-principles script decomposition (hook tension, claim, math proof, risk turn, WPM, drop-off windows).
     - Logical Mode: Deductive pre-render audit (causal timing, eye-trace continuity, subject preservation, Arabic glyph hygiene).
     - Creative Mode: Cross-domain analogy synthesis + visually-fed weighted SCAMPER ideation.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from contextlib import closing
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import cv2  # type: ignore
except ImportError:
    cv2 = None  # type: ignore  # Termux-safe fallback
import numpy as np

# ---------------------------------------------------------------------------
# 1. Cross-Domain Creative Analogies & Typography Safety
# ---------------------------------------------------------------------------

CROSS_DOMAIN_ANALOGIES: List[Dict[str, str]] = [
    {
        "domain": "Luxury Watch Commercial",
        "transfer_rule": "Hold macro silence + ultra-slow dolly reveal on the single hero number or rule; never crowd the frame.",
        "style_affinity": "zen_luxury_authority",
    },
    {
        "domain": "Investigative Documentary (Vox / Harris)",
        "transfer_rule": "Anchor abstract claims to a visual ledger or vertical split-world divider so viewers 'see' the math in 1 second.",
        "style_affinity": "documentary_cutout_editorial",
    },
    {
        "domain": "Cinema Noir & Architectural Framing",
        "transfer_rule": "Place monumental typography physically behind the untouched subject (RVM depth matte) so the speaker owns the foreground.",
        "style_affinity": "depth_masked_typography",
    },
    {
        "domain": "Live Sports Broadcast Telemetry",
        "transfer_rule": "Trigger micro-click ticks strictly when a live risk bar or equity curve hits its peak value, then drop into clean breathing space.",
        "style_affinity": "visual_metaphor_cinema",
    },
    {
        "domain": "Musical Rondo / Infinite Loop",
        "transfer_rule": "Resolve the final pull-back and audio room-tone directly back into the opening hook cadence for 130%+ replay retention.",
        "style_affinity": "seamless_loop_hook_master",
    },
]

_ARABIC_UNSAFE_GLYPHS = str.maketrans({"(": " ", ")": " ", "[": " ", "]": " ", "✓": "•", "✕": "×"})


def sanitize_arabic_display_text(text: str) -> str:
    """Strip glyphs missing from NotoSansArabic (like ASCII parentheses) so zero fallback boxes ever render."""
    cleaned = (text or "").translate(_ARABIC_UNSAFE_GLYPHS)
    return re.sub(r"\s{2,}", " ", cleaned).strip()


# ---------------------------------------------------------------------------
# 2. Continuous Visual-Feeding Engine (Computer Vision -> SQLite Visual Genomes)
# ---------------------------------------------------------------------------

@dataclass
class VisualGenome:
    label: str
    source_path: str
    media_type: str                 # "video" | "image"
    duration_sec: float
    avg_shot_len_sec: float
    cuts_per_min: float
    motion_energy: float            # 0..1 normalized frame-diff velocity
    luma_mean: float                # 0..255
    luma_contrast: float            # std dev of luminance
    saturation_mean: float          # 0..255
    top_negative_space: float       # 0..1 cleanliness of top 22% safe zone
    bottom_negative_space: float    # 0..1 cleanliness of bottom 22% safe zone
    inferred_style: str             # matched VIRAL_STYLE_ARCHETYPES key
    mood_tag: str                   # "dark_luxury" | "warm_cinema" | "high_key_editorial" | "kinetic_vivid"
    tags: List[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)


def _infer_mood_and_style(
    luma_mean: float,
    luma_contrast: float,
    sat_mean: float,
    cuts_per_min: float,
    motion_energy: float,
    top_space: float,
) -> Tuple[str, str]:
    if luma_mean < 95.0 and luma_contrast >= 45.0:
        mood = "dark_luxury"
    elif sat_mean >= 115.0:
        mood = "kinetic_vivid"
    elif luma_mean >= 145.0:
        mood = "high_key_editorial"
    else:
        mood = "warm_cinema"

    if cuts_per_min >= 24.0 or motion_energy >= 0.55:
        style = "high_velocity_storyteller"
    elif top_space >= 0.72 and mood in ("dark_luxury", "warm_cinema"):
        style = "depth_masked_typography"
    elif luma_contrast >= 55.0 and cuts_per_min <= 16.0:
        style = "zen_luxury_authority"
    elif mood == "high_key_editorial":
        style = "documentary_cutout_editorial"
    else:
        style = "visual_metaphor_cinema"
    return mood, style


def extract_visual_genome(media_path: str | Path, label: str, *, tags: Optional[List[str]] = None, sample_fps: float = 2.0) -> VisualGenome:
    """Analyze a reference viral reel, cinema clip, or still image into a quantitative VisualGenome."""
    p = Path(media_path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Visual reference not found: {p}")

    ext = p.suffix.lower()
    is_img = ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp")
    frames: List[np.ndarray] = []
    duration_sec = 0.0

    if is_img:
        if cv2 is not None:
            img = cv2.imread(str(p))
            if img is None:
                raise ValueError(f"Could not decode image: {p}")
            frames.append(cv2.resize(img, (270, 480), interpolation=cv2.INTER_AREA))
        else:
            from PIL import Image
            pil_img = Image.open(str(p)).convert("RGB").resize((270, 480))
            frames.append(np.array(pil_img)[:, :, ::-1])
    else:
        cap = cv2.VideoCapture(str(p))
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 24.0)
        total_f = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        duration_sec = total_f / max(1.0, fps)
        stride = max(1, int(round(fps / max(0.5, sample_fps))))
        idx = 0
        while True:
            ok, f = cap.read()
            if not ok:
                break
            if idx % stride == 0:
                frames.append(cv2.resize(f, (270, 480), interpolation=cv2.INTER_AREA))
            idx += 1
        cap.release()
        if not frames:
            raise ValueError(f"No readable video frames in: {p}")

    lumas, contrasts, sats, top_spaces, bot_spaces, mads = [], [], [], [], [], []
    prev_g = None
    cut_count = 0

    for f in frames:
        if cv2 is not None:
            g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32)
            hsv = cv2.cvtColor(f, cv2.COLOR_BGR2HSV)
            sat_val = float(np.mean(hsv[:, :, 1]))
            edges = cv2.Canny(g.astype(np.uint8), 60, 140)
            h = edges.shape[0]
            top_edge_ratio = float(np.mean(edges[: int(h * 0.22), :] > 0))
            bot_edge_ratio = float(np.mean(edges[int(h * 0.78) :, :] > 0))
        else:
            rgb_f = f[:, :, ::-1].astype(np.float32)
            g = 0.299 * rgb_f[:, :, 0] + 0.587 * rgb_f[:, :, 1] + 0.114 * rgb_f[:, :, 2]
            cmax = np.max(rgb_f, axis=2)
            cmin = np.min(rgb_f, axis=2)
            sat_val = float(np.mean(np.where(cmax > 0, (cmax - cmin) / (cmax + 1e-6) * 255.0, 0.0)))
            gx = np.abs(np.diff(g, axis=1, prepend=g[:, :1]))
            gy = np.abs(np.diff(g, axis=0, prepend=g[:1, :]))
            mag = (gx + gy) > 28.0
            h = mag.shape[0]
            top_edge_ratio = float(np.mean(mag[: int(h * 0.22), :]))
            bot_edge_ratio = float(np.mean(mag[int(h * 0.78) :, :]))
        lumas.append(float(np.mean(g)))
        contrasts.append(float(np.std(g)))
        sats.append(sat_val)
        top_spaces.append(max(0.0, min(1.0, 1.0 - top_edge_ratio * 4.5)))
        bot_spaces.append(max(0.0, min(1.0, 1.0 - bot_edge_ratio * 4.5)))

        if prev_g is not None:
            mad = float(np.mean(np.abs(g - prev_g)))
            mads.append(mad)
            if mad >= 24.0:
                cut_count += 1
        prev_g = g

    luma_m = round(float(np.mean(lumas)), 2)
    luma_c = round(float(np.mean(contrasts)), 2)
    sat_m = round(float(np.mean(sats)), 2)
    top_sp = round(float(np.mean(top_spaces)), 3)
    bot_sp = round(float(np.mean(bot_spaces)), 3)
    motion_e = round(min(1.0, float(np.mean(mads)) / 22.0) if mads else 0.15, 3)

    cuts_pm = round((cut_count / max(1.0, duration_sec)) * 60.0, 2) if duration_sec > 0 else 0.0
    avg_shot = round(duration_sec / max(1, cut_count + 1), 2) if duration_sec > 0 else 0.0
    mood, style = _infer_mood_and_style(luma_m, luma_c, sat_m, cuts_pm, motion_e, top_sp)

    return VisualGenome(
        label=label,
        source_path=str(p),
        media_type="image" if is_img else "video",
        duration_sec=round(duration_sec, 2),
        avg_shot_len_sec=avg_shot,
        cuts_per_min=cuts_pm,
        motion_energy=motion_e,
        luma_mean=luma_m,
        luma_contrast=luma_c,
        saturation_mean=sat_m,
        top_negative_space=top_sp,
        bottom_negative_space=bot_sp,
        inferred_style=style,
        mood_tag=mood,
        tags=list(tags or []),
    )


class VisualFeederEngine:
    """SQLite-backed Continuous Visual-Feeding Store that dynamically updates Nix-Agent-2's creative weights."""

    def __init__(self, workspace: str | Path) -> None:
        self.workspace = Path(workspace).resolve()
        self.db_path = self.workspace / "data" / "adk" / "memory" / "visual_genomes.db"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000;")
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
        except sqlite3.OperationalError:
            pass
        return conn

    def _init_db(self) -> None:
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS visual_genomes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    label TEXT NOT NULL,
                    source_path TEXT NOT NULL,
                    media_type TEXT NOT NULL,
                    inferred_style TEXT NOT NULL,
                    mood_tag TEXT NOT NULL,
                    avg_shot_len_sec REAL NOT NULL,
                    cuts_per_min REAL NOT NULL,
                    motion_energy REAL NOT NULL,
                    top_negative_space REAL NOT NULL,
                    bottom_negative_space REAL NOT NULL,
                    genome_json TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
                """
            )

    def feed_media(self, media_path: str | Path, label: str, *, tags: Optional[List[str]] = None) -> Dict[str, Any]:
        """Ingest a new viral reel, cinema clip, or design still and persist its Visual Genome."""
        genome = extract_visual_genome(media_path, label, tags=tags)
        with self._lock, closing(self._connect()) as conn, conn:
            cur = conn.execute(
                """
                INSERT INTO visual_genomes (
                    label, source_path, media_type, inferred_style, mood_tag,
                    avg_shot_len_sec, cuts_per_min, motion_energy,
                    top_negative_space, bottom_negative_space, genome_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    genome.label, genome.source_path, genome.media_type, genome.inferred_style, genome.mood_tag,
                    genome.avg_shot_len_sec, genome.cuts_per_min, genome.motion_energy,
                    genome.top_negative_space, genome.bottom_negative_space,
                    json.dumps(asdict(genome), ensure_ascii=False), genome.created_at,
                ),
            )
            gid = int(cur.lastrowid)

        # Also log learned visual preference into TemporalFactStore if available
        try:
            from ..memory_fts import TemporalFactStore
            tfs = TemporalFactStore(self.workspace / "data" / "adk" / "memory" / "temporal_facts.db")
            tfs.upsert_fact("visual_feeder", f"ref:{label}", f"style={genome.inferred_style}, mood={genome.mood_tag}, shot={genome.avg_shot_len_sec}s")
        except Exception:
            pass

        return {"ok": True, "genome_id": gid, "genome": asdict(genome)}

    def get_learned_creative_weights(self) -> Dict[str, Any]:
        """Compute live style-affinity bonuses & pacing targets directly from all fed visual references."""
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute("SELECT * FROM visual_genomes ORDER BY created_at DESC LIMIT 100").fetchall()

        if not rows:
            return {"samples": 0, "style_bonuses": {}, "target_shot_len_sec": 4.0, "preferred_mood": "dark_luxury"}

        style_counts: Dict[str, int] = {}
        mood_counts: Dict[str, int] = {}
        shot_lens: List[float] = []
        top_spaces: List[float] = []
        for r in rows:
            st = str(r["inferred_style"])
            md = str(r["mood_tag"])
            style_counts[st] = style_counts.get(st, 0) + 1
            mood_counts[md] = mood_counts.get(md, 0) + 1
            if float(r["avg_shot_len_sec"]) > 0.5:
                shot_lens.append(float(r["avg_shot_len_sec"]))
            top_spaces.append(float(r["top_negative_space"]))

        total = float(len(rows))
        # Up to +0.06 adaptive bonus to styles reinforced by visual feeding
        style_bonuses = {st: round(min(0.06, (cnt / total) * 0.08), 4) for st, cnt in style_counts.items()}
        pref_mood = max(mood_counts.items(), key=lambda kv: kv[1])[0]
        return {
            "samples": len(rows),
            "style_bonuses": style_bonuses,
            "target_shot_len_sec": round(float(np.mean(shot_lens)) if shot_lens else 4.0, 2),
            "avg_top_negative_space": round(float(np.mean(top_spaces)), 3),
            "preferred_mood": pref_mood,
        }


# ---------------------------------------------------------------------------
# 3. DualProcessBrain: Analytical + Logical + Visually-Fed Creative Thinking
# ---------------------------------------------------------------------------

class DualProcessBrain:
    """Combines First-Principles Analytical Thinking, Deductive Logic Verification, and Visually-Fed Creativity."""

    def __init__(self, workspace: str | Path) -> None:
        self.workspace = Path(workspace).resolve()
        self.feeder = VisualFeederEngine(self.workspace)

    def analytical_decompose(self, transcript: str, duration_sec: float) -> Dict[str, Any]:
        """First-principles structural breakdown of any Arabic or English script."""
        words = [w for w in re.split(r"\s+", (transcript or "").strip()) if w]
        wpm = round((len(words) / max(1.0, duration_sec)) * 60.0, 1)
        has_numbers = bool(re.search(r"\d+|%|دولار|ألف|عشرين|تمانين|ستين|صفقتين", transcript or ""))
        has_contrast = any(k in (transcript or "").lower() for k in ("إنما", "بس", "مش", "بدل", "لكن", "vs", "but", "instead", "not"))
        has_cta = any(k in (transcript or "").lower() for k in ("تابع", "اكتب", "اشترك", "follow", "comment", "subscribe"))

        drop_off_risks: List[str] = []
        if wpm < 105:
            drop_off_risks.append("Slow verbal pacing (<105 WPM) — tighten silence gaps & add mid-sentence camera drift.")
        if not has_numbers:
            drop_off_risks.append("No concrete numerical anchor — use visual metaphor or split-world contrast to hold attention.")
        if not has_contrast:
            drop_off_risks.append("Low narrative tension — add a clear mistake-vs-rule contrast beat.")

        return {
            "word_count": len(words),
            "duration_sec": round(duration_sec, 2),
            "speaking_wpm": wpm,
            "has_numerical_proof": has_numbers,
            "has_narrative_contrast": has_contrast,
            "has_clear_cta": has_cta,
            "retention_risks": drop_off_risks,
        }

    def logical_consistency_audit(self, plan: Dict[str, Any], *, preserve_subject: bool = True) -> Dict[str, Any]:
        """Deductive pre-render logic check catching structural, eye-trace, subject, or glyph errors BEFORE rendering."""
        violations: List[str] = []
        repairs: List[str] = []

        if preserve_subject and plan.get("blueprint", {}).get("subject_rule") != "STRICT_PRESERVE_ORIGINAL_PIXELS":
            violations.append("Subject integrity violated: blueprint is not locked to STRICT_PRESERVE_ORIGINAL_PIXELS.")
            repairs.append("Lock subject_rule = STRICT_PRESERVE_ORIGINAL_PIXELS (skip subject color LUTs).")

        # Check typography glyph safety on any planned caption strings
        raw_caps = plan.get("sample_captions") or []
        for c in raw_caps:
            if any(ch in str(c) for ch in ("(", ")", "[", "]", "✓", "✕")):
                violations.append(f"Unsafe fallback glyph in Arabic caption: '{c}'")
                repairs.append(f"Sanitized to: '{sanitize_arabic_display_text(str(c))}'")

        if not plan.get("metaphors") and plan.get("style_id") == "visual_metaphor_cinema":
            violations.append("Selected visual_metaphor_cinema without extracted metaphors.")
            repairs.append("Fallback to depth_masked_typography or zen_luxury_authority.")

        return {
            "ok": len(violations) == 0,
            "violations": violations,
            "auto_repairs": repairs,
        }

    def think_and_direct(
        self,
        transcript: str,
        *,
        duration_sec: float = 30.0,
        beat_count: int = 7,
        sample_captions: Optional[List[str]] = None,
        preserve_subject: bool = True,
    ) -> Dict[str, Any]:
        """Run the full 3-mode cognitive loop: Analytical -> Visually-Fed Creative -> Deductive Logical Audit."""
        from .creative_director_brain import generate_creative_treatments

        # 1. Analytical First-Principles Breakdown
        analysis = self.analytical_decompose(transcript, duration_sec)

        # 2. Pull live Visual-Feeding learned weights
        learned = self.feeder.get_learned_creative_weights()
        style_bonuses = learned.get("style_bonuses") or {}

        # 3. Divergent-Convergent Creative Generation + Visual-Feeding Weight Fusion + Cross-Domain Analogy
        raw_creative = generate_creative_treatments(
            transcript,
            duration_sec=duration_sec,
            beat_count=beat_count,
            n_variants=5,
            preserve_subject=preserve_subject,
        )
        for tr in raw_creative["all_treatments"]:
            bonus = float(style_bonuses.get(tr["style_id"], 0.0))
            tr["visual_feeding_bonus"] = bonus
            tr["final_cognitive_score"] = round(min(1.0, tr["composite_score"] + bonus), 4)
            # Attach matching cross-domain analogy
            analogy = next((a for a in CROSS_DOMAIN_ANALOGIES if a["style_affinity"] == tr["style_id"]), CROSS_DOMAIN_ANALOGIES[0])
            tr["cross_domain_analogy"] = analogy

        raw_creative["all_treatments"].sort(key=lambda x: x["final_cognitive_score"], reverse=True)
        winner = dict(raw_creative["all_treatments"][0])
        winner["sample_captions"] = list(sample_captions or [])

        # 4. Deductive Logical Pre-Render Audit (with automatic Arabic glyph sanitization!)
        logic_audit = self.logical_consistency_audit(winner, preserve_subject=preserve_subject)
        sanitized_captions = [sanitize_arabic_display_text(c) for c in (sample_captions or [])]

        return {
            "analytical_diagnostics": analysis,
            "visual_feeding_state": learned,
            "winning_direction": winner,
            "sanitized_captions": sanitized_captions,
            "logical_audit": logic_audit,
            "all_ranked_directions": [
                {
                    "title": t["title"],
                    "style_id": t["style_id"],
                    "final_cognitive_score": t["final_cognitive_score"],
                    "visual_feeding_bonus": t["visual_feeding_bonus"],
                    "analogy": t["cross_domain_analogy"]["domain"],
                }
                for t in raw_creative["all_treatments"]
            ],
        }
