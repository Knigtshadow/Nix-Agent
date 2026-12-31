"""Live voice session: decide what a spoken sentence means, and speak the reply.

The talk runs beside the chat: only a clear request to do work becomes a task.
"""
from __future__ import annotations

import asyncio
import json
import re
import threading
import urllib.request

# Multilingual voices also read Arabic. Each voice has the colour the screen glows with.
VOICES = [
    {"id": "en-US-AndrewMultilingualNeural", "label": "Andrew", "color": "#ff9d2e"},
    {"id": "en-US-AvaMultilingualNeural", "label": "Ava", "color": "#ff6fae"},
    {"id": "en-US-BrianMultilingualNeural", "label": "Brian", "color": "#ffc93c"},
    {"id": "en-US-EmmaMultilingualNeural", "label": "Emma", "color": "#b58cff"},
    {"id": "ar-EG-ShakirNeural", "label": "شاكر (Egyptian)", "color": "#3ccf8e"},
    {"id": "ar-EG-SalmaNeural", "label": "سلمى (Egyptian)", "color": "#2ed3c6"},
]

SYSTEM = """You are Orion, talking with the user by voice while work may be running.
Reply in the user's language, in one to three short spoken sentences, no markdown.
Return only JSON: {"say": "...", "action": "none"|"task"|"stop", "task": "..."}
- "task": the user clearly asks for work to be done or changes the running work.
  Put a complete written instruction in "task".
- "stop": the user asks to stop the running work.
- "none": questions, chat, or anything unclear. Ask when unsure.
Never claim work is finished unless the status below says so."""


_speech_model = None
_speech_lock = threading.Lock()


def speech_model(model_dir):
    """Offline speech model as (model, name), loaded once. Never downloads."""
    global _speech_model
    with _speech_lock:
        if _speech_model is None:
            name = next((n for n in ("small", "base") if (model_dir / f"{n}.pt").is_file()), None)
            if not name:
                raise RuntimeError("speech model not installed (data/models/whisper)")
            import whisper

            _speech_model = (whisper.load_model(name, download_root=str(model_dir)), name)
    return _speech_model


def preload_speech_model(model_dir) -> None:
    """Load it in the background so the first spoken sentence does not wait."""

    def run():
        try:
            print(f"speech model ready: {speech_model(model_dir)[1]}", flush=True)
        except Exception as exc:  # no model or no whisper: voice reports it when used
            print(f"speech model not preloaded: {exc}", flush=True)

    threading.Thread(target=run, name="speech-preload", daemon=True).start()


def voice_id(wanted: str) -> str:
    ids = [v["id"] for v in VOICES]
    return wanted if wanted in ids else ids[0]


def plan_turn(payload: dict, complete) -> dict:
    """complete(messages) -> model text."""
    side = payload.get("mode") == "side"
    task = payload.get("task") or {}
    status = "A task is running." if task.get("running") else "No task is running."
    steps = [str(s)[:160] for s in (task.get("steps") or [])][-6:]
    if steps:
        status += " Recent steps: " + "; ".join(steps)
    if task.get("answer"):
        status += " Latest answer: " + str(task["answer"])[:900]
    if side:
        status += " This is a typed side question: answer it, action must be none."
    messages = [{"role": "system", "content": f"{SYSTEM}\n\nStatus: {status}"}]
    for turn in (payload.get("history") or [])[-8:]:
        role = "assistant" if turn.get("role") == "assistant" else "user"
        messages.append({"role": role, "content": str(turn.get("text") or "")[:600]})
    messages.append({"role": "user", "content": str(payload.get("text") or "")[:2000]})

    raw = (complete(messages) or "").strip()
    found = re.search(r"\{.*\}", raw, re.S)
    try:
        data = json.loads(found.group(0)) if found else {}
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    say = str(data.get("say") or ("" if found else raw)).strip()
    action = data.get("action") if data.get("action") in ("task", "stop") else "none"
    work = str(data.get("task") or "").strip()
    if side or (action == "task" and not work):
        action = "none"
    return {"say": say, "action": action, "task": work if action == "task" else ""}


def complete_via_bridge(messages: list[dict], url: str = "http://127.0.0.1:8646") -> str:
    """Ask the same free model the chats use, through the local Anthropic-shaped bridge."""
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    turns = [m for m in messages if m["role"] != "system"]
    body = json.dumps({"model": "claude-sonnet-5", "max_tokens": 700, "system": system, "messages": turns}).encode()
    req = urllib.request.Request(url + "/v1/messages", data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=45) as resp:
        data = json.loads(resp.read().decode("utf-8", "replace"))
    return "".join(b.get("text", "") for b in data.get("content") or [] if b.get("type") == "text")


def wav_samples(data: bytes):
    """16-bit mono WAV from the browser to the float array Whisper takes (no ffmpeg)."""
    import io
    import wave

    import numpy as np

    with wave.open(io.BytesIO(data)) as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 1 or w.getframerate() != 16000:
            raise ValueError("expected 16 kHz 16-bit mono WAV")
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype("float32") / 32768.0


async def _speak(text: str, voice: str) -> bytes:
    import edge_tts

    audio = bytearray()
    async for chunk in edge_tts.Communicate(text, voice).stream():
        if chunk["type"] == "audio":
            audio += chunk["data"]
    return bytes(audio)


def speak(text: str, voice: str) -> bytes:
    """MP3 bytes. Sends the text to Microsoft's online voice service."""
    return asyncio.run(asyncio.wait_for(_speak(text[:1500], voice_id(voice)), 30))
