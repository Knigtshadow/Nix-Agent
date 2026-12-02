"""All-Language (99+) Word-Level Speech-to-Text & Caption Engine for Nix-Agent-2 (Faster-Whisper Large-v3-Turbo / Large-v3)."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

_MODEL_CACHE: Dict[str, Any] = {}


def _detect_device_and_compute() -> tuple[str, str]:
    """Select optimal runtime: CUDA FP16 when GPU exists, else CPU INT8 (fast on Windows, Linux, Termux)."""
    try:
        import ctranslate2  # type: ignore

        if ctranslate2.get_cuda_device_count() > 0:
            return "cuda", "float16"
    except Exception:
        pass
    return "cpu", "int8"


def load_whisper_model(
    model_name: str = "large-v3-turbo",
    models_dir: str | Path | None = None,
) -> Any:
    """Load & cache a Faster-Whisper model (large-v3-turbo, large-v3, medium, or local path)."""
    from faster_whisper import WhisperModel  # type: ignore

    device, compute_type = _detect_device_and_compute()
    local_override: Optional[str] = None
    if models_dir:
        slug = f"faster_whisper_{model_name.replace('-', '_')}"
        cand = Path(models_dir) / slug
        if cand.is_dir() and (cand / "model.bin").exists():
            local_override = str(cand)

    key = f"{local_override or model_name}:{device}:{compute_type}"
    if key not in _MODEL_CACHE:
        _MODEL_CACHE[key] = WhisperModel(
            local_override or model_name,
            device=device,
            compute_type=compute_type,
            download_root=str(models_dir) if models_dir else None,
            cpu_threads=max(2, (os.cpu_count() or 4) // 2),
        )
    return _MODEL_CACHE[key]


def transcribe_video_words(
    media_path: str | Path,
    *,
    model_name: str = "large-v3-turbo",
    language: str | None = None,  # None = auto-detect across all 99+ languages!
    models_dir: str | Path | None = None,
    beam_size: int = 5,
    vad_filter: bool = True,
) -> Dict[str, Any]:
    """
    Transcribe any video/audio in 99+ languages with exact word-level timestamps.
    Returns language, probability, full text, segments, and flat word list [{word, start, end, prob}].
    """
    src = Path(media_path).resolve()
    if not src.exists():
        return {"ok": False, "error": f"Media not found: {src}"}

    # Extract 16kHz mono WAV first for deterministic, zero-codec-error inference
    wav_tmp = src.with_suffix(".stt16k.wav")
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-f", "wav", str(wav_tmp)],
            check=True,
            timeout=60,
        )
        model = load_whisper_model(model_name=model_name, models_dir=models_dir)
        segments_iter, info = model.transcribe(
            str(wav_tmp),
            language=language,
            beam_size=beam_size,
            vad_filter=vad_filter,
            word_timestamps=True,
            condition_on_previous_text=True,
        )
        segments_out: List[Dict[str, Any]] = []
        words_out: List[Dict[str, Any]] = []
        for seg in segments_iter:
            seg_words = []
            for w in getattr(seg, "words", None) or []:
                item = {
                    "word": str(w.word).strip(),
                    "start": round(float(w.start), 3),
                    "end": round(float(w.end), 3),
                    "prob": round(float(getattr(w, "probability", 1.0)), 3),
                }
                if item["word"]:
                    seg_words.append(item)
                    words_out.append(item)
            segments_out.append({
                "start": round(float(seg.start), 3),
                "end": round(float(seg.end), 3),
                "text": str(seg.text).strip(),
                "words": seg_words,
            })

        full_text = " ".join(s["text"] for s in segments_out).strip()
        return {
            "ok": True,
            "model": model_name,
            "language": str(getattr(info, "language", language or "unknown")),
            "language_probability": round(float(getattr(info, "language_probability", 0.0)), 3),
            "duration_sec": round(float(getattr(info, "duration", 0.0)), 2),
            "text": full_text,
            "segments": segments_out,
            "words": words_out,
        }
    except Exception as exc:
        return {"ok": False, "model": model_name, "error": str(exc)}
    finally:
        if wav_tmp.exists():
            try:
                wav_tmp.unlink(missing_ok=True)
            except Exception:
                pass


def build_karaoke_cues(words: List[Dict[str, Any]], max_words_per_cue: int = 3) -> List[Dict[str, Any]]:
    """Group word-level timestamps into viral 2-4 word active-highlight karaoke cues."""
    cues: List[Dict[str, Any]] = []
    buf: List[Dict[str, Any]] = []
    for w in words:
        if buf and (len(buf) >= max_words_per_cue or (w["start"] - buf[-1]["end"]) > 0.45):
            cues.append({
                "start": buf[0]["start"],
                "end": buf[-1]["end"],
                "text": " ".join(x["word"] for x in buf),
                "words": list(buf),
            })
            buf = []
        buf.append(w)
    if buf:
        cues.append({
            "start": buf[0]["start"],
            "end": buf[-1]["end"],
            "text": " ".join(x["word"] for x in buf),
            "words": list(buf),
        })
    return cues


def export_srt(cues: List[Dict[str, Any]], srt_path: str | Path) -> Path:
    """Write standard UTF-8 .srt subtitles for Premiere Pro, CapCut, DaVinci Resolve, and FFmpeg."""
    def _fmt(t: float) -> str:
        ms = int(round(max(0.0, t) * 1000))
        h, rem = divmod(ms, 3_600_000)
        m, rem = divmod(rem, 60_000)
        s, ms = divmod(rem, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    lines: List[str] = []
    for i, c in enumerate(cues, 1):
        lines.append(f"{i}\n{_fmt(c['start'])} --> {_fmt(c['end'])}\n{c['text']}\n")
    out = Path(srt_path)
    out.write_text("\n".join(lines), encoding="utf-8")
    return out
