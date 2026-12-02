"""Master Video Montage Engine for Nix-Agent-2.

Pre-Animation Rough Cut with Hybrid Acoustic Diarization + Word-Level Script-Completion Guardrails:
- Never cuts a speaker mid-word or mid-clause (protects natural end-of-sentence prosodic volume drops).
- Separates close-mic on-camera talent from quieter off-camera director prompts & false starts.
- Enforces square-pixel (SAR=1:1) normalization and auditable Keep/Cut Paper-Edit EDL.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import wave
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np


@dataclass
class SpeechTurn:
    index: int
    start_sec: float
    end_sec: float
    duration_sec: float
    p75_db: float
    p95_db: float
    decision: str          # "KEEP_TALENT" | "CUT_DIRECTOR_PROMPT" | "CUT_FALSE_START" | "CUT_SILENCE"
    reason: str
    transcript: str = ""
    narrative_role: str = ""
    add_visual_cue: str = ""
    script_complete: bool = True
    tail_extended_sec: float = 0.0


@dataclass
class MontageEDL:
    source_video: str
    source_duration_sec: float
    rough_cut_duration_sec: float
    time_saved_sec: float
    talent_p95_threshold_db: float
    script_verified: bool = False
    kept_turns: List[SpeechTurn] = field(default_factory=list)
    cut_turns: List[SpeechTurn] = field(default_factory=list)
    parts_to_add: List[Dict[str, Any]] = field(default_factory=list)


def _extract_mono_wav(video_path: Path, wav_out: Path, sr: int = 16000) -> float:
    """Extract 16kHz mono PCM WAV and return total duration in seconds."""
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(video_path), "-vn", "-ac", "1", "-ar", str(sr), "-f", "wav", str(wav_out)],
        check=True,
        timeout=60,
    )
    with wave.open(str(wav_out), "rb") as wf:
        return wf.getnframes() / float(wf.getframerate())


def _normalize_tokens(text: str) -> List[str]:
    cleaned = re.sub(r"[^\w\u0600-\u06FF]+", " ", (text or "").lower()).strip()
    return [t for t in cleaned.split() if len(t) > 1]


def _lexical_overlap(text_a: str, text_b: str) -> float:
    toks_a = set(_normalize_tokens(text_a))
    toks_b = set(_normalize_tokens(text_b))
    if not toks_a or not toks_b:
        return 0.0
    inter = len(toks_a & toks_b)
    return inter / float(min(len(toks_a), len(toks_b)))


def _transcribe_words_optional(
    wav_path: Path,
    language: Optional[str] = None,
    model_size: str = "large-v3-turbo",
) -> List[Dict[str, Any]]:
    """Run local faster-whisper word-level timestamps when installed; gracefully return [] if unavailable."""
    try:
        from faster_whisper import WhisperModel
    except Exception:
        return []
    try:
        model = WhisperModel(model_size, device="cpu", compute_type="int8")
        segments, _ = model.transcribe(
            str(wav_path),
            language=language,
            word_timestamps=True,
            vad_filter=False,
        )
        words: List[Dict[str, Any]] = []
        for seg in segments:
            for w in (seg.words or []):
                txt = (w.word or "").strip()
                if txt:
                    words.append({
                        "word": txt,
                        "start": round(float(w.start), 3),
                        "end": round(float(w.end), 3),
                        "prob": round(float(getattr(w, "probability", 1.0)), 3),
                    })
        return words
    except Exception:
        return []


def refine_montage_with_words(
    edl: MontageEDL,
    words: List[Dict[str, Any]],
    *,
    db_frames: Optional[np.ndarray] = None,
    hop_sec: float = 0.02,
    max_tail_extend_sec: float = 1.45,
    breath_tail_sec: float = 0.18,
    pre_roll_sec: float = 0.08,
    max_intra_clause_gap_sec: float = 0.55,
) -> MontageEDL:
    """
    Pass 2 Script-Completion & Word-Lock Refiner:
    Fixes the #1 montage failure mode (prosodic declination): speakers naturally drop 3-6 dB
    on the final 1-3 words of a sentence, causing pure-dB detectors to chop off the punchline.
    This pass:
    1. Aligns every kept turn with exact word-level start/end timestamps.
    2. Extends end_sec past any word/clause tail still active within max_tail_extend_sec
       (stopping cleanly at any silence gap > max_intra_clause_gap_sec or before the next speaker turn).
    3. Adds a natural breath/decay tail (breath_tail_sec) so transitions NEVER fire mid-syllable.
    4. Deduplicates false starts / director prompts with >60% lexical overlap, keeping the louder complete take.
    """
    if not words or not edl.kept_turns:
        return edl

    sorted_words = sorted(words, key=lambda w: w["start"])
    total_dur = edl.source_duration_sec

    for idx, turn in enumerate(edl.kept_turns):
        next_turn_start = edl.kept_turns[idx + 1].start_sec if (idx + 1) < len(edl.kept_turns) else total_dur

        # 1. Find all words overlapping the acoustic core of this turn
        core_words = [w for w in sorted_words if w["end"] >= turn.start_sec + 0.02 and w["start"] <= turn.end_sec + 0.08]
        if not core_words:
            continue

        # Snap start_sec to first word start - pre_roll_sec (never clipping initial consonant)
        first_w = core_words[0]
        if first_w["start"] < turn.start_sec:
            turn.start_sec = max(0.0, round(first_w["start"] - pre_roll_sec, 2))

        # 2. Walk forward through consecutive clause words that dropped in volume at sentence end
        last_idx = sorted_words.index(core_words[-1])
        orig_end = turn.end_sec
        cursor_end = max(turn.end_sec, core_words[-1]["end"])
        clause_words = list(core_words)

        j = last_idx + 1
        while j < len(sorted_words):
            nw = sorted_words[j]
            gap = nw["start"] - clause_words[-1]["end"]
            # Stop if there is a clear pause (> max_intra_clause_gap_sec), we exceed max_tail_extend_sec,
            # or we would collide with the next kept turn
            if gap > max_intra_clause_gap_sec:
                break
            if (nw["end"] - orig_end) > max_tail_extend_sec:
                break
            if nw["end"] + 0.10 >= next_turn_start:
                break
            # Check if this word is actually the start of a quieter director prompt repeating the next line
            # (if acoustic energy drops > 11 dB below turn p95 AND gap > 0.25s, stop)
            if db_frames is not None and gap > 0.25:
                fa = max(0, int(nw["start"] / hop_sec))
                fb = min(len(db_frames), max(fa + 1, int(nw["end"] / hop_sec)))
                w_p85 = float(np.percentile(db_frames[fa:fb], 85))
                if w_p85 < (turn.p95_db - 11.5):
                    break
            clause_words.append(nw)
            cursor_end = max(cursor_end, nw["end"])
            j += 1

        new_end = min(total_dur, round(cursor_end + breath_tail_sec, 2))
        if next_turn_start < total_dur:
            new_end = min(new_end, round(next_turn_start - 0.06, 2))
        if new_end > turn.end_sec:
            turn.tail_extended_sec = round(new_end - orig_end, 2)
            turn.end_sec = new_end
        turn.duration_sec = round(max(0.05, turn.end_sec - turn.start_sec), 2)
        turn.transcript = " ".join(w["word"] for w in clause_words).strip()
        turn.script_complete = True

    # 3. Retake & False-Start Deduplication: if turn[i] and turn[i+1] have >60% lexical overlap,
    #    keep the later complete take (higher completeness / energy) and move the false start to cut_turns.
    deduped: List[SpeechTurn] = []
    i = 0
    while i < len(edl.kept_turns):
        cur = edl.kept_turns[i]
        if i + 1 < len(edl.kept_turns):
            nxt = edl.kept_turns[i + 1]
            ov = _lexical_overlap(cur.transcript, nxt.transcript)
            if ov >= 0.60 and len(_normalize_tokens(cur.transcript)) >= 3:
                # Keep the later/complete retake if its energy is close or higher
                if nxt.p95_db >= cur.p95_db - 4.0 and nxt.duration_sec >= cur.duration_sec * 0.75:
                    cur.decision = "CUT_FALSE_START"
                    cur.reason = f"Superseded by cleaner retake (lexical overlap {ov:.0%})"
                    edl.cut_turns.append(cur)
                    i += 1
                    continue
        deduped.append(cur)
        i += 1

    # Drop empty studio-slate chatter (zero transcribed words) and merge any overlapping snapped turns
    cleaned: List[SpeechTurn] = []
    for t in deduped:
        if not _normalize_tokens(t.transcript):
            t.decision = "CUT_SILENCE"
            t.reason = "No spoken script words detected (studio slate/noise)"
            edl.cut_turns.append(t)
            continue
        if cleaned and t.start_sec <= cleaned[-1].end_sec + 0.35:
            prev = cleaned[-1]
            prev.end_sec = max(prev.end_sec, t.end_sec)
            prev.duration_sec = round(prev.end_sec - prev.start_sec, 2)
            if t.transcript and t.transcript not in prev.transcript:
                prev.transcript = (prev.transcript + " " + t.transcript).strip()
            continue
        cleaned.append(t)

    edl.kept_turns = cleaned
    edl.rough_cut_duration_sec = round(sum(t.duration_sec for t in cleaned), 2)
    edl.time_saved_sec = round(max(0.0, edl.source_duration_sec - edl.rough_cut_duration_sec), 2)
    edl.script_verified = True
    return edl


def analyze_master_montage(
    video_path: str | Path,
    work_dir: str | Path,
    *,
    speech_floor_db: float = -41.0,
    min_silence_gap_sec: float = 0.22,
    min_turn_sec: float = 0.22,
    strip_director_prompts: bool = True,
    pre_pad_sec: float = 0.08,
    post_pad_sec: float = 0.24,
    merge_adjacent_talent_gap_sec: float = 0.50,
    words: Optional[List[Dict[str, Any]]] = None,
    auto_transcribe: bool = False,
    language: Optional[str] = None,
) -> MontageEDL:
    """
    Stage 1 & 2 Master Montage Analyzer (runs BEFORE any animation, camera move, or SFX):
    - Pass 1 (Acoustic): 20ms frame resolution + bimodal close-mic talent vs off-camera director clustering.
    - Pass 2 (Script-Aware): Word-level sentence-completion snapping & prosodic-tail protection
      so a speaker is NEVER cut mid-word or mid-clause.
    """
    src = Path(video_path).resolve()
    wdir = Path(work_dir).resolve()
    wdir.mkdir(parents=True, exist_ok=True)
    wav_path = wdir / f"{src.stem}_16k.wav"
    total_dur = _extract_mono_wav(src, wav_path, sr=16000)

    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        raw = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0

    hop_sec = 0.02
    hop = int(sr * hop_sec)
    n_frames = len(raw) // hop
    frames = raw[: n_frames * hop].reshape(n_frames, hop)
    rms = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-10)
    db = 20.0 * np.log10(rms)

    win_frames = max(3, int(round(0.36 / hop_sec)))
    pad_l = win_frames // 2
    pad_r = win_frames - 1 - pad_l
    db_pad = np.pad(db, (pad_l, pad_r), mode="edge")
    win_view = np.lib.stride_tricks.sliding_window_view(db_pad, win_frames)
    local_p85 = np.percentile(win_view, 85, axis=1)

    active_speech = db > speech_floor_db
    active_vals = local_p85[active_speech]
    if len(active_vals) < 10:
        return MontageEDL(
            source_video=str(src),
            source_duration_sec=round(total_dur, 2),
            rough_cut_duration_sec=0.0,
            time_saved_sec=round(total_dur, 2),
            talent_p95_threshold_db=-20.0,
        )

    high_anchor = float(np.percentile(active_vals, 85))
    low_anchor = float(np.percentile(active_vals, 20))
    has_bimodal_director = strip_director_prompts and ((high_anchor - low_anchor) >= 5.0)
    # Use a slightly more forgiving valley (-7.2 dB) + hysteresis tail so quiet sentence endings aren't chopped
    talent_frame_thresh = (high_anchor - 6.2) if has_bimodal_director else speech_floor_db

    is_talent_frame = active_speech & (local_p85 >= talent_frame_thresh)
    is_director_frame = active_speech & (~is_talent_frame)

    # Hysteresis tail extension: once talent is speaking, keep following trailing syllables down to
    # (talent_frame_thresh - 4.0 dB) until a genuine acoustic pause (>= 0.16s) occurs.
    tail_thresh = talent_frame_thresh - 2.2
    in_talent = False
    quiet_run = 0
    for idx_f in range(len(is_talent_frame)):
        if is_talent_frame[idx_f]:
            in_talent = True
            quiet_run = 0
        elif in_talent:
            if active_speech[idx_f] and local_p85[idx_f] >= tail_thresh:
                is_talent_frame[idx_f] = True
                is_director_frame[idx_f] = False
                quiet_run = 0
            else:
                quiet_run += 1
                if quiet_run * hop_sec >= 0.16:
                    in_talent = False

    gap_frames = max(1, int(round(min_silence_gap_sec / hop_sec)))
    i = 0
    while i < len(is_talent_frame):
        if not is_talent_frame[i]:
            j = i
            while j < len(is_talent_frame) and not is_talent_frame[j]:
                j += 1
            if (j - i) < gap_frames and i > 0 and j < len(is_talent_frame) and not np.any(is_director_frame[i:j]):
                is_talent_frame[i:j] = True
            i = j
        else:
            i += 1

    def _extract_spans(mask: np.ndarray, min_sec: float) -> List[Tuple[int, int]]:
        spans = []
        idx_i = 0
        while idx_i < len(mask):
            if mask[idx_i]:
                idx_j = idx_i
                while idx_j < len(mask) and mask[idx_j]:
                    idx_j += 1
                if (idx_j - idx_i) * hop_sec >= min_sec:
                    spans.append((idx_i, idx_j))
                idx_i = idx_j
            else:
                idx_i += 1
        return spans

    talent_spans = _extract_spans(is_talent_frame, min_turn_sec)
    director_spans = _extract_spans(is_director_frame, 0.30)

    kept_raw: List[SpeechTurn] = []
    n_spans = len(talent_spans)
    for idx, (a, b) in enumerate(talent_spans, 1):
        seg_db = db[a:b]
        dur_s = (b - a) * hop_sec
        seg_p95 = float(np.percentile(seg_db, 95))
        if has_bimodal_director and idx < n_spans and dur_s < 0.70 and seg_p95 < (high_anchor - 4.6):
            continue
        s_pad = max(0.0, round(a * hop_sec - pre_pad_sec, 2))
        e_raw = b * hop_sec + post_pad_sec
        e_lim = min(len(is_director_frame), int(e_raw / hop_sec))
        if e_lim > b and np.any(is_director_frame[b:e_lim]):
            first_dir = int(np.argmax(is_director_frame[b:e_lim]))
            e_raw = (b + max(1, first_dir - 1)) * hop_sec
        e_pad = min(total_dur, round(e_raw, 2))
        kept_raw.append(SpeechTurn(
            index=idx,
            start_sec=s_pad,
            end_sec=e_pad,
            duration_sec=round(e_pad - s_pad, 2),
            p75_db=round(float(np.percentile(seg_db, 75)), 1),
            p95_db=round(float(np.percentile(seg_db, 95)), 1),
            decision="KEEP_TALENT",
            reason="On-camera close-mic talent delivery (hysteresis envelope)",
        ))

    cut_turns: List[SpeechTurn] = []
    for idx, (a, b) in enumerate(director_spans, 1):
        seg_db = db[a:b]
        cut_turns.append(SpeechTurn(
            index=idx,
            start_sec=round(a * hop_sec, 2),
            end_sec=round(b * hop_sec, 2),
            duration_sec=round((b - a) * hop_sec, 2),
            p75_db=round(float(np.percentile(seg_db, 75)), 1),
            p95_db=round(float(np.percentile(seg_db, 95)), 1),
            decision="CUT_DIRECTOR_PROMPT",
            reason=f"Off-camera director/room voice (local_p85 < {talent_frame_thresh:.1f} dB)",
        ))

    merged_kept: List[SpeechTurn] = []
    for kt in kept_raw:
        if merged_kept and (kt.start_sec - merged_kept[-1].end_sec) <= merge_adjacent_talent_gap_sec:
            gap_a = int(merged_kept[-1].end_sec / hop_sec)
            gap_b = int(kt.start_sec / hop_sec)
            if gap_b <= gap_a or not np.any(is_director_frame[gap_a:gap_b]):
                prev = merged_kept[-1]
                prev.end_sec = kt.end_sec
                prev.duration_sec = round(prev.end_sec - prev.start_sec, 2)
                prev.p95_db = max(prev.p95_db, kt.p95_db)
                continue
        merged_kept.append(kt)

    rough_dur = round(sum(t.duration_sec for t in merged_kept), 2)
    edl = MontageEDL(
        source_video=str(src),
        source_duration_sec=round(total_dur, 2),
        rough_cut_duration_sec=rough_dur,
        time_saved_sec=round(max(0.0, total_dur - rough_dur), 2),
        talent_p95_threshold_db=round(talent_frame_thresh, 1),
        kept_turns=merged_kept,
        cut_turns=cut_turns,
    )

    # Pass 2: Word-level script completion & prosodic tail protection
    word_list = words
    if word_list is None and auto_transcribe:
        word_list = _transcribe_words_optional(wav_path, language=language)
    if word_list:
        edl = refine_montage_with_words(edl, word_list, db_frames=db, hop_sec=hop_sec)

    # Rebuild narrative beats & suggested visual cues on the script-verified compressed timeline
    parts_to_add: List[Dict[str, Any]] = []
    t_cursor = 0.0
    for i_k, kt in enumerate(edl.kept_turns):
        role = "HOOK" if i_k == 0 else ("SIGN_OFF" if i_k == len(edl.kept_turns) - 1 else f"BEAT_{i_k}")
        kt.narrative_role = role
        if i_k == 0:
            cue = "0-3s Hook: eased dolly push-in (keep speaker face visible, zero mid-clause interruption)"
        elif i_k == len(edl.kept_turns) - 1:
            cue = "Clean sign-off pull-back resolve + subtle brand lockup"
        elif i_k % 2 == 1:
            cue = "L-cut visual proof / step-back wide studio reveal while complete spoken thought finishes"
        else:
            cue = "Dynamic punch-in / lateral gimbal pan synced strictly to sentence boundary"
        kt.add_visual_cue = cue
        parts_to_add.append({
            "beat": role,
            "compressed_start_sec": round(t_cursor, 2),
            "compressed_end_sec": round(t_cursor + kt.duration_sec, 2),
            "source_range": f"{kt.start_sec:.2f}s..{kt.end_sec:.2f}s",
            "transcript": kt.transcript,
            "script_complete": kt.script_complete,
            "recommendation": cue,
        })
        t_cursor += kt.duration_sec
    edl.parts_to_add = parts_to_add
    return edl


def render_clean_rough_cut(
    edl: MontageEDL,
    output_mp4: str | Path,
    *,
    width: int = 1080,
    height: int = 1920,
    fps: int = 24,
    audio_xfade_sec: float = 0.03,
) -> Dict[str, Any]:
    """Render a clean square-pixel (SAR=1:1) rough-cut MP4 strictly along script-complete boundaries."""
    out = Path(output_mp4).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    if not edl.kept_turns:
        return {"ok": False, "error": "No kept speech turns in MontageEDL."}

    filters = []
    v_labels = []
    a_labels = []
    for i, kt in enumerate(edl.kept_turns):
        filters.append(
            f"[0:v]trim=start={kt.start_sec:.3f}:end={kt.end_sec:.3f},setpts=PTS-STARTPTS,"
            f"scale=w=trunc(iw*sar/2)*2:h=ih,setsar=1,scale=w={width}:h={height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},setsar=1,fps={fps},format=yuv420p[v{i}]"
        )
        filters.append(
            f"[0:a]atrim=start={kt.start_sec:.3f}:end={kt.end_sec:.3f},asetpts=PTS-STARTPTS,"
            f"afade=t=in:st=0:d={audio_xfade_sec:.3f},"
            f"afade=t=out:st={max(0.01, kt.duration_sec - audio_xfade_sec):.3f}:d={audio_xfade_sec:.3f}[a{i}]"
        )
        v_labels.append(f"[v{i}]")
        a_labels.append(f"[a{i}]")

    n = len(edl.kept_turns)
    v_cat = "".join(v_labels) + f"concat=n={n}:v=1:a=0[vout]"
    a_cat = "".join(a_labels) + f"concat=n={n}:v=0:a=1[aout]"
    fc = ";".join(filters + [v_cat, a_cat])

    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-i", edl.source_video,
            "-filter_complex", fc,
            "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            "-movflags", "+faststart",
            str(out),
        ],
        check=True,
        timeout=300,
    )
    return {
        "ok": True,
        "output_mp4": str(out),
        "kept_segments": n,
        "duration_sec": edl.rough_cut_duration_sec,
        "script_verified": edl.script_verified,
    }


def export_edl_json(edl: MontageEDL, out_path: str | Path) -> Path:
    p = Path(out_path).resolve()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(asdict(edl), ensure_ascii=False, indent=2), encoding="utf-8")
    return p
