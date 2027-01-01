"""FFmpeg and Whisper helpers shared by the video breakdown tool and the video studio."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WHISPER_DIR = ROOT / "data" / "models" / "whisper"


def find(name: str) -> str | None:
    """ffmpeg or ffprobe: ORION_FFMPEG's folder, then PATH, then a winget install."""
    exe = f"{name}.exe" if os.name == "nt" else name
    named = os.environ.get("ORION_FFMPEG")
    if named:
        hit = Path(named).parent / exe
        if hit.is_file():
            return str(hit)
    hit = shutil.which(name)
    if hit:
        return hit
    winget = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    found = sorted(winget.glob(f"Gyan.FFmpeg*/*/bin/{exe}"))
    return str(found[-1]) if found else None


def run(name: str, *args: str, timeout: int = 900, cwd: str | None = None) -> bytes:
    exe = find(name)
    if not exe:
        raise ValueError(f"{name} is not installed. Install FFmpeg, then try again.")
    proc = subprocess.run([exe, *args], capture_output=True, timeout=timeout, cwd=cwd,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if proc.returncode:
        raise ValueError(f"{name} failed: {proc.stderr.decode('utf-8', 'replace')[-800:]}")
    return proc.stdout


@lru_cache(maxsize=4)
def _graph_option(exe: str) -> str:
    out = subprocess.run([exe, "-version"], capture_output=True, timeout=30,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.decode("utf-8", "replace")
    major = re.match(r"ffmpeg version n?(\d+)\.", out)
    return "-filter_complex_script" if major and int(major[1]) < 7 else "-/filter_complex"


def graph_option() -> str:
    """The option that reads a filter graph from a file. FFmpeg 7 brought the new spelling; older ones only know the old."""
    exe = find("ffmpeg")
    return _graph_option(exe) if exe else "-/filter_complex"


def samples(path: Path):
    """The file's sound as 16 kHz mono floats, or None when it has none."""
    import numpy as np

    try:
        raw = run("ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000",
                  "-f", "s16le", "-")
    except ValueError as exc:
        if "does not contain any stream" in str(exc) or "matches no streams" in str(exc):
            return None
        raise
    return np.frombuffer(raw, dtype="<i2").astype("float32") / 32768.0 if raw else None


def transcribe(audio) -> list[dict]:
    """[{start, end, text}] from the local Whisper model; runs on this PC."""
    import voice_live

    if audio is None or not len(audio):
        return []
    model, _ = voice_live.speech_model(str(WHISPER_DIR))
    result = model.transcribe(audio, fp16=False, condition_on_previous_text=False)
    return [{"start": round(float(s["start"]), 2), "end": round(float(s["end"]), 2), "text": s["text"].strip()}
            for s in result.get("segments", [])
            if s.get("text", "").strip() and s.get("no_speech_prob", 0) < 0.6]
