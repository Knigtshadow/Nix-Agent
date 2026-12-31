"""Time Orion's live voice engine: milliseconds from the end of speech to the transcript, the words and the sound.

    python tools/bench_live.py [--wav-dir DIR] [--runs 1]

Speech is made with the Windows voice and sent at real-time speed, so no microphone or download is needed.
It uses the real prompt and tools; tool calls are answered "Started." and nothing is run.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import statistics
import subprocess
import tempfile
import threading
import time
import wave

from websockets.sync.client import connect

import gemini_live
import live_local

SAID = ("Hello, can you hear me?", "What is the difference between a list and a tuple in Python?",
        "Give me two ideas for a short video about coffee.", "Please build a landing page for my design portfolio.")
KEYS = ("heard_ms", "first_words_ms", "first_sound_ms")


def make_wavs(folder: str) -> list[str]:
    paths = [os.path.join(folder, f"q{i}.wav") for i in range(len(SAID))]
    if not all(map(os.path.exists, paths)):
        lines = "".join(f"$s.SetOutputToWaveFile('{p}',$f);$s.Speak('{t}');" for p, t in zip(paths, SAID))
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        "Add-Type -AssemblyName System.Speech;$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
                        "$f=New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000,[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,"
                        "[System.Speech.AudioFormat.AudioChannel]::Mono);" + lines + "$s.Dispose()"], check=True)
    return paths


def speech(path: str) -> bytes:
    """The recording up to where the voice really stops."""
    with wave.open(path) as w:
        pcm = w.readframes(w.getnframes())
    return pcm[:max(i for i, v in enumerate(memoryview(pcm).cast("h")) if abs(v) > 500) * 2]


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("--wav-dir", default=os.path.join(tempfile.gettempdir(), "orion-bench"))
    args.add_argument("--runs", type=int, default=1)
    args = args.parse_args()
    os.makedirs(args.wav_dir, exist_ok=True)
    paths = make_wavs(args.wav_dir)

    began = time.time()
    at = live_local.ensure()
    print(json.dumps({"cold_start_s": round(time.time() - began, 1)}))
    ws = connect(at["url"], additional_headers={"x-goog-api-key": at["token"]}, max_size=None, legacy=True) if _legacy() \
        else connect(at["url"], additional_headers={"x-goog-api-key": at["token"]}, max_size=None)
    ws.send(json.dumps(gemini_live.setup_message("orion-local-offline", "alba")))
    events, done = [], threading.Event()

    def read():
        for raw in ws:
            m, now = json.loads(raw), time.time()
            sc = m.get("serverContent") or {}
            if "inputTranscription" in sc:
                events.append(("heard_ms", now, sc["inputTranscription"]["text"]))
            if "outputTranscription" in sc:
                events.append(("first_words_ms", now, sc["outputTranscription"]["text"]))
            if "modelTurn" in sc:
                events.append(("first_sound_ms", now, len(base64.b64decode(sc["modelTurn"]["parts"][0]["inlineData"]["data"])) / 48000))
            if "toolCall" in m:
                calls = m["toolCall"]["functionCalls"]
                events.extend(("tool", now, c["name"]) for c in calls)
                ws.send(json.dumps({"toolResponse": {"functionResponses": [
                    {"id": c["id"], "name": c["name"], "response": {"result": "Started."}} for c in calls]}}))
            if sc.get("turnComplete"):
                done.set()
    threading.Thread(target=read, daemon=True).start()

    def send(block: bytes):
        ws.send(json.dumps({"realtimeInput": {"audio": {"data": base64.b64encode(block).decode()}}}))

    time.sleep(3)          # the engine reads the prompt
    rows = []
    for _ in range(args.runs):
        for i, path in enumerate(paths):
            said = speech(path)
            data = said + bytes(32000 * 30)
            events.clear()
            done.clear()
            due, ended = time.time(), None
            for o in range(0, len(data), 1280):
                send(data[o:o + 1280])
                if ended is None and o + 1280 >= len(said):
                    ended = time.time()
                due += .04
                time.sleep(max(0, due - time.time()))
                if done.is_set():
                    break
            row = {"q": i, **{k: next((round((t - ended) * 1000) for n, t, _ in events if n == k), None) for k in KEYS}}
            row["tools"] = [x for n, _, x in events if n == "tool"]
            row["said"] = "".join(x for n, _, x in events if n == "first_words_ms")[:80]
            rows.append(row)
            print(json.dumps(row))
            time.sleep(sum(x for n, _, x in events if n == "first_sound_ms") + 1.5)
    print(json.dumps({"median": {k: statistics.median([r[k] for r in rows if r[k] is not None] or [0]) for k in KEYS}}))
    ws.close()
    live_local.stop()


def _legacy() -> bool:
    import inspect

    return "legacy" in inspect.signature(connect).parameters


if __name__ == "__main__":
    main()
