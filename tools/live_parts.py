"""The models behind tools/live_engine.py. Imported only by the engine's own process."""
from __future__ import annotations

import asyncio
import glob
import json
import math
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from live_local import ENGLISH, HOME, WHISPER, brain_file

import numpy as np
import torch

from live_engine import is_arabic

HIDDEN = 0x08000000 if os.name == "nt" else 0
EGYPTIAN = (("ar-EG-SalmaNeural", 3), ("ar-EG-SalmaNeural", 4), ("ar-EG-ShakirNeural", 8))      # and seconds to wait for each
# Whisper writes formal Arabic unless it is shown the everyday kind, with the words people say to Orion.
GUIDE = {"ar": "إنت بتعمل إيه دلوقتي؟ قوللي وصلت لفين في الشغل؟ وقف الشغل. وقف كل حاجة. افتح الملف. عايز أعدل الموقع وأشغل البرنامج.", "en": None}
UNSURE, NOISE = -.5, -1.2          # average log probability of a word: usable speech measured -0.37 or better, noise under -2


def log(*a) -> None:
    print(*a, file=sys.stderr, flush=True)


def with_us(proc) -> None:
    """Have Windows end proc when this process ends, however that happens, so it cannot keep the video memory."""
    if os.name != "nt":
        return
    import ctypes
    from ctypes import wintypes as w

    class Limits(ctypes.Structure):       # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [("times", ctypes.c_int64 * 2), ("flags", w.DWORD), ("sizes", ctypes.c_size_t * 2), ("count", w.DWORD), ("affinity", ctypes.c_size_t),
                    ("classes", w.DWORD * 2), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = w.HANDLE
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    job, limits = k.CreateJobObjectW(None, None), Limits(flags=0x2000)      # KILL_ON_JOB_CLOSE; the handle is left open on purpose
    if not (k.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)) and k.AssignProcessToJobObject(job, int(proc._handle))):
        log("could not tie llama-server to this process:", ctypes.get_last_error())


class Dropped(Exception):
    """The user went on talking, so this transcript is no longer wanted."""


def once(text: str) -> str:
    """Whisper can get stuck and write the same words over and over. A phrase of three words or more is kept once."""
    words = text.split()
    plain = [re.sub(r"\W", "", w).replace("ة", "ه").lower() for w in words]
    for n in range(3, len(words) // 2 + 1):
        cut_off = plain[(len(plain) - 1) % n].startswith(plain[-1])      # the loop may stop in the middle of a word
        if cut_off and all(w == plain[i % n] for i, w in enumerate(plain[:-1])):
            return " ".join(words[:n])
    return text


class Whisper:
    """OpenAI Whisper small on the processor, with its 30 second window cut to the length of the speech."""

    def __init__(self):
        import whisper

        self.w = whisper
        self.model = whisper.load_model("small", device="cpu", download_root=str(WHISPER.parent)).eval()
        self.places = self.model.encoder.positional_embedding.clone()
        self.lock, self.job = threading.Lock(), None
        self.model.decoder.register_forward_pre_hook(self._check)

    def _check(self, *_):
        if self.job is not None and self.job.is_set():
            raise Dropped

    def text(self, audio, dropped: threading.Event) -> tuple[str, bool]:
        """Everything said, and whether it was hard to hear. Long speech is cut at its quietest moments."""
        out = []
        while len(audio) > 28 * 16000:
            tail = audio[22 * 16000:28 * 16000]
            quiet = np.square(tail[:len(tail) // 1600 * 1600]).reshape(-1, 1600).mean(1).argmin()
            cut = 22 * 16000 + int(quiet) * 1600 + 800
            out.append(self._part(audio[:cut], dropped))
            audio = audio[cut:]
        out.append(self._part(audio, dropped))
        return " ".join(x for x, _ in out if x), any(bad for x, bad in out if x)

    def _part(self, audio, dropped) -> tuple[str, bool]:
        from whisper.decoding import DecodingOptions, DecodingTask
        from whisper.tokenizer import get_tokenizer

        with self.lock, torch.inference_mode():
            self.job = dropped
            torch.set_num_threads(8)
            size = min(1500, max(100, math.ceil((len(audio) / 320 + 100) / 50) * 50))
            self.model.encoder.positional_embedding = self.places[:size]
            mel = self.w.log_mel_spectrogram(self.w.pad_or_trim(torch.from_numpy(audio), size * 320), self.model.dims.n_mels)[None]
            heard = self.model.encoder(mel)
            tok = get_tokenizer(True, num_languages=self.model.num_languages)
            odds = self.model.decoder(torch.tensor([[tok.sot]]), heard)[0, 0]
            language = max(GUIDE, key=lambda c: odds[tok.to_language_token(c)].item())
            for guide in dict.fromkeys((GUIDE[language], None)):      # the guide helps, but now and then it leads astray
                task = DecodingTask(self.model, DecodingOptions(language=language, without_timestamps=True, fp16=False, prompt=guide,
                                                                sample_len=min(200, 16 + int(len(audio) / 16000 * 14))))
                task._get_audio_features = lambda _: heard
                r = task.run(mel)[0]
                said = once(r.text.strip())
                stuck = r.compression_ratio > 2.4 and said == r.text.strip()      # a loop that could not be cut back to one phrase
                bad = r.avg_logprob < NOISE or stuck or not said
                if not bad:
                    break
        if bad:
            log(f"not used: {r.avg_logprob:.2f} {r.compression_ratio:.1f} {len(audio) / 16000:.1f}s {r.text[:80]}")
            return "", False              # noise, or a loop
        return said, r.avg_logprob < UNSURE


class Ear:
    """Gathers one stretch of speech. guess() starts writing it down at the first pause, before the pause is long enough to answer."""

    def __init__(self, whisper: Whisper):
        self.whisper, self.blocks = whisper, []
        self.job, self.unsure = None, False

    def feed(self, pcm: bytes) -> None:
        self.blocks.append(pcm)

    def guess(self) -> None:
        self.cancel()
        audio = np.frombuffer(b"".join(self.blocks), dtype="<i2").astype("float32") / 32768
        dropped, out = threading.Event(), []

        def run():
            try:
                out.append(self.whisper.text(audio, dropped))
            except Dropped:
                pass
            except Exception as exc:  # noqa: BLE001
                log("listening failed:", repr(exc))
        thread = threading.Thread(target=run, daemon=True)
        self.job = (thread, dropped, out)
        thread.start()

    def finish(self) -> str:
        if self.job is None:
            self.guess()
        thread, _, out = self.job
        thread.join(30)
        text, self.unsure = out[0] if out else ("", False)
        return text

    def cancel(self) -> None:
        """Forget the guess: the user went on talking, or left."""
        if self.job:
            self.job[1].set()
            self.job = None


def egyptian(text: str, stop):
    """Microsoft's online Egyptian voice (edge-tts) as 24 kHz sound, passed on while it arrives."""
    import edge_tts

    for voice, patience in EGYPTIAN:
        dec = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-probesize", "32", "-analyzeduration", "0", "-f", "mp3", "-i", "pipe:0",
                                "-f", "s16le", "-ar", "24000", "-ac", "1", "-flush_packets", "1", "pipe:1"],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=HIDDEN)
        sound: queue.Queue = queue.Queue()

        async def fetch():
            async for c in edge_tts.Communicate(text, voice, connect_timeout=5, receive_timeout=10).stream():
                if stop.is_set():
                    return
                if c["type"] == "audio":
                    try:
                        dec.stdin.write(c["data"])
                        dec.stdin.flush()
                    except (OSError, ValueError):      # nobody is listening any more
                        return

        def send():
            try:
                asyncio.run(fetch())
            except Exception as exc:  # noqa: BLE001 - the next voice is tried, and the words are on screen
                log("Arabic voice:", voice, repr(exc)[:200])
            finally:
                try:
                    dec.stdin.close()
                except OSError:
                    pass

        def read():
            while data := dec.stdout.read(4800):
                sound.put(data)
            sound.put(None)
        threading.Thread(target=send, daemon=True).start()
        threading.Thread(target=read, daemon=True).start()
        any_sound, until = False, time.time() + patience
        try:
            while not stop.is_set():
                try:
                    data = sound.get(timeout=.05)
                except queue.Empty:
                    if not any_sound and time.time() > until:
                        log("Arabic voice:", voice, "took too long")
                        break
                    continue
                if data is None:
                    break
                any_sound = True
                yield data[:len(data) // 2 * 2]
        finally:
            dec.kill()
        if any_sound or stop.is_set():
            return
    raise RuntimeError("no Arabic voice answered")


class Brain:
    """llama-server on the NVIDIA card, with the reply streamed back."""

    def __init__(self, model: Path):
        exe = os.environ.get("ORION_LLAMA_SERVER") or shutil.which("llama-server") or next(iter(glob.glob(
            os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\ggml.llamacpp*\llama-server.exe"))), None)
        if not exe:
            raise RuntimeError("llama-server is not installed (winget install ggml.llamacpp)")
        found = re.search(r"(\w+): NVIDIA", subprocess.run([exe, "--list-devices"], capture_output=True, text=True, creationflags=HIDDEN).stdout)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        self.log = open(HOME / "llama.log", "w", encoding="utf-8")
        self.proc = subprocess.Popen([exe, "-m", str(model), "-ngl", "99", "-c", "8192", "-np", "1", "--load-mode", "none", "--cache-ram", "0", "--ctx-checkpoints", "8", "--jinja", "--host", "127.0.0.1", "--port", str(port),
                                      *(["--device", found.group(1)] if found else [])], stdout=self.log, stderr=subprocess.STDOUT, creationflags=HIDDEN)
        with_us(self.proc)

    def wait(self, seconds: float = 90) -> None:
        end = time.time() + seconds
        while time.time() < end:
            if self.proc.poll() is not None:
                raise RuntimeError("llama-server stopped while loading; see data/live_engine/llama.log")
            try:
                urllib.request.urlopen(self.url + "/health", timeout=2)
                return
            except OSError:
                time.sleep(.2)
        raise RuntimeError("llama-server took too long to load")

    def think(self, messages, tools, stop, must=False):
        body = {"messages": messages, "stream": True, "temperature": .3, "max_tokens": 400, "cache_prompt": True, "chat_template_kwargs": {"enable_thinking": False}}
        if tools:
            body["tools"] = tools
        if must:
            body["tool_choice"] = "required"
        req = urllib.request.Request(self.url + "/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
        calls: dict[int, dict] = {}
        with urllib.request.urlopen(req, timeout=60) as r:
            for line in r:
                if stop.is_set():
                    return
                if not line.startswith(b"data: {"):
                    continue
                d = (json.loads(line[6:]).get("choices") or [{}])[0].get("delta") or {}
                if d.get("content"):
                    yield "text", d["content"]
                if d.get("tool_calls") and not calls:
                    yield "calling", None
                for c in d.get("tool_calls") or []:
                    t = calls.setdefault(c.get("index", 0), {"id": "", "name": "", "args": ""})
                    f = c.get("function") or {}
                    t["id"], t["name"], t["args"] = c.get("id") or t["id"], t["name"] + (f.get("name") or ""), t["args"] + (f.get("arguments") or "")
        for i, t in calls.items():
            try:
                args = json.loads(t["args"] or "{}")
            except ValueError:
                args = {}
            yield "tool", {"id": t["id"] or f"call{i}", "name": t["name"], "args": args if isinstance(args, dict) else {}}


class Parts:
    def __init__(self):
        t = time.time()
        self.brain = Brain(brain_file())
        try:
            import edge_tts  # noqa: F401 - slow to load, so not left for the first Arabic answer
            from pocket_tts import TTSModel
            from silero_vad import load_silero_vad

            load_silero_vad(onnx=False)
            self.whisper = Whisper()
            self.pocket = TTSModel.load_model(language="english_18m_2026-10")
            self.pocket_lock, self.states = threading.Lock(), {}
            self.brain.wait()
            self._warm()
        except BaseException:
            self.close()
            raise
        log(f"ready in {time.time() - t:.1f} s")

    def close(self) -> None:
        self.brain.proc.kill()

    def _warm(self):
        stop = threading.Event()
        self.whisper.text(np.zeros(32000, "float32"), stop)
        for _ in self.speak("Ready.", "", stop):
            pass
        for _ in self.think([{"role": "user", "content": "Hi"}], [], stop):
            pass

    def vad(self):
        from silero_vad import load_silero_vad

        model = load_silero_vad(onnx=False)

        def loud(frame: bytes) -> float:
            with torch.inference_mode():
                return model(torch.from_numpy(np.frombuffer(frame, dtype="<i2").astype("float32") / 32768), 16000).item()
        return loud

    def listen(self) -> Ear:
        return Ear(self.whisper)

    def think(self, messages, tools, stop, must=False):
        return self.brain.think(messages, tools, stop, must)

    def ready(self, messages, tools):
        for _ in self.brain.think([*messages, {"role": "user", "content": "Hm"}], tools, threading.Event()):
            break                  # reading is all that is wanted; hanging up ends the reply

    def speak(self, text: str, voice: str, stop):
        if is_arabic(text):
            yield from egyptian(text, stop)
            return
        voice = voice if voice in ENGLISH else ENGLISH[0]
        with self.pocket_lock:
            torch.set_num_threads(4)
            if voice not in self.states:
                self.states[voice] = self.pocket.get_state_for_audio_prompt(voice)
            for wave in self.pocket.generate_audio_stream(self.states[voice], text, stop=stop):
                a = wave.detach().float().cpu().numpy().reshape(-1)
                if len(a):
                    yield (np.clip(a, -1, 1) * 32767).astype("<i2").tobytes()
