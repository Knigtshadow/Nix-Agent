"""Starts and stops Orion's own live voice engine (tools/live_engine.py) and says where it listens."""
from __future__ import annotations

import json
import os
import queue
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(os.environ.get("ORION_LIVE_ROOT") or Path(__file__).resolve().parent.parent)
HOME = ROOT / "data" / "live_engine"
LIB = HOME / "lib"                     # pocket-tts and silero-vad, kept out of the system Python
WHISPER = ROOT / "data" / "models" / "whisper" / "small.pt"
IDLE = 600            # seconds without a talk before the video memory is given back
NEEDED = (WHISPER, LIB / "pocket_tts", LIB / "silero_vad", HOME / "hf" / "hub" / "models--kyutai--pocket-tts-without-voice-cloning")
ENGLISH = "alba george eve michael vera paul jane charles anna marius mary jean".split()

_proc: subprocess.Popen | None = None
_where: dict = {}
_lock = threading.Lock()
_used = 0.0


def brain_file() -> Path | None:
    own = os.environ.get("ORION_LIVE_LLM")
    return Path(own) if own else next(iter(sorted((ROOT / "models" / "Qwen3.5-9B-GGUF").glob("*Q4_K_M.gguf"))), None)


def installed() -> bool:
    return all(p.exists() for p in NEEDED) and brain_file() is not None


def voices(colour) -> list[dict]:
    return [{"id": v, "label": v.replace("_", " ").title(), "style": "English", "color": colour(i)} for i, v in enumerate(ENGLISH)]


def touch() -> None:
    global _used
    _used = time.time()


def ensure(seconds: float = 150) -> dict:
    """{'url', 'token'} of a running engine, starting it when needed."""
    global _proc, _where
    with _lock:
        touch()
        if _proc and _proc.poll() is None:
            return _where
        token = secrets.token_urlsafe(24)
        log = open(HOME / "engine.log", "w", encoding="utf-8")
        _proc = subprocess.Popen(
            [sys.executable, "-u", str(Path(__file__).with_name("live_engine.py"))], cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=log,
            env={**{k: v for k, v in os.environ.items() if "KEY" not in k and "SECRET" not in k and not k.startswith("PYTHON")},
                 "ORION_LIVE_TOKEN": token, "ORION_LIVE_PARENT": str(os.getpid()), "PYTHONUTF8": "1", "PYTHONPATH": str(LIB), "HF_HOME": str(HOME / "hf"), "HF_HUB_OFFLINE": "1"},
            creationflags=0x08008000 if os.name == "nt" else 0)      # no window, and ahead of background work such as a render
        proc, lines = _proc, queue.Queue()

        def read():
            for line in proc.stdout:
                lines.put(line)
            lines.put(b"")
        threading.Thread(target=read, daemon=True).start()
        end = time.time() + seconds
        while time.time() < end:
            try:
                line = lines.get(timeout=1)
            except queue.Empty:
                continue
            if not line:
                break
            if line.startswith(b'{"ready"'):
                _where = {"url": f"ws://127.0.0.1:{json.loads(line)['port']}", "token": token}
                touch()
                threading.Thread(target=_rest, args=(proc,), daemon=True).start()
                return _where
        proc.kill()
        log.close()
        tail = (HOME / "engine.log").read_text(encoding="utf-8", errors="replace").strip().splitlines()[-1:]
        raise RuntimeError("Orion's voice engine did not start" + (": " + tail[0][:180] if tail else " in time"))


def _rest(proc) -> None:
    while proc.poll() is None:
        time.sleep(5)
        if time.time() - _used > IDLE:
            with _lock:
                if time.time() - _used > IDLE:
                    stop(proc)


def stop(proc=None) -> None:
    proc = proc or _proc
    if proc and proc.poll() is None:
        proc.kill()            # its llama-server is tied to it and goes too, which frees the card
