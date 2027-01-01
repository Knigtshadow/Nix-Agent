"""Orion's own live voice engine: listens, thinks and speaks without any key.

Runs as a separate process, so its memory is given back when nobody talks. It answers in the
same message format as the Gemini Live service, so tools/gemini_live.py drives either one.
Loopback only, token required.

Listening: Whisper small on the processor. Thinking: a local GGUF model through llama-server on
the NVIDIA card. Speaking: Pocket TTS on the processor for English, and Microsoft's online
Egyptian voice for Arabic. Only that Arabic reply text leaves this computer, and never in offline mode.
"""
from __future__ import annotations

import base64
import collections
import hmac
import json
import os
import queue
import re
import sys
import threading
import time
import uuid

RATE_IN, RATE_OUT, FRAME = 16000, 24000, 512          # 32 ms frames
START, BARGE, GUESS, STOP = 3, 8, 5, 15                # voiced frames to begin, to interrupt; quiet frames to start writing down, to answer
MISHEARD = "\nThe user's words come from speech recognition and can contain misheard words. Work out what they meant from the sound and the situation, and ask only if it stays unclear."
EGYPTIAN, ENGLISH = " [Answer in everyday Egyptian Arabic.]", " [They spoke English now: answer in English only.]"
LOST, LOST_FRAMES = "[The app: the user said something that could not be made out. Ask them, in a few words, to say it again.]", 25
PROMISED = ("[The app: no tool was called, so nothing has started. If your last reply said you are doing or will do the work the user asked for, "
            "call that tool now. If it was only talk, a question, or about work that an earlier start_task already began, call nothing_to_do.]")
NOTHING = {"type": "function", "function": {"name": "nothing_to_do", "description": "No work was promised.", "parameters": {"type": "object", "properties": {}}}}
HARD = " [The app: this was hard to hear and is probably wrong. Do not guess: say you did not catch it and ask them to say it again.]"
ARABIC = re.compile(r"[\u0600-\u06ff]")
ASKING = re.compile(r"^\W*(how|what|why|when|where|who|is|are|did|do)\b|(?<!\w)(إيه|ايه|ليه|إزاي|ازاي|فين|لفين|إمتى|امتى|مين|كام)(?!\w)", re.I)      # asks about something, so promises nothing


def is_arabic(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum(bool(ARABIC.match(c)) for c in letters) * 2 >= len(letters)


def pieces(buf: str, final: bool = False, first: bool = False) -> tuple[list[str], str]:
    """Cut finished sentences off a growing reply. Long clauses are cut at commas too, so the voice can start sooner,
    and a reply in Arabic, whose voice takes longest to start, opens with its first few words."""
    out, at = [], 0
    for m in re.finditer(r"[.!?؟…]+[\"')\]]*(?=\s)|\n+|[،,;؛:](?=\s)", buf):
        part = buf[at:m.end()].strip()
        least = (4 if is_arabic(part) else 12) if first and not out else 24
        if m.group()[0] in "،,;؛:" and len(part) < least:
            continue
        if part:
            out.append(part)
        at = m.end()
    rest = buf[at:]
    if final and rest.strip():
        out.append(rest.strip())
        rest = ""
    return out, rest


def spoken(text: str) -> str:
    """What can be read aloud: no markdown, links or emoji."""
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[*_`#~|<>\[\]{}]+", "", text)
    return re.sub(r"\s+", " ", re.sub(r"[\U0001f000-\U0001faff\u2600-\u27bf\ufe0f]", "", text)).strip()


class Talk:
    """One conversation over one connection. parts: vad(), listen(), ready(), think(), speak()."""

    memory: "collections.OrderedDict[str, list]" = collections.OrderedDict()

    def __init__(self, ws, parts, setup: dict):
        self.ws, self.parts = ws, parts
        text = "".join(p.get("text", "") for p in (setup.get("systemInstruction") or {}).get("parts") or [])
        speech = ((setup.get("generationConfig") or {}).get("speechConfig") or {}).get("voiceConfig") or {}
        self.voice = (speech.get("prebuiltVoiceConfig") or {}).get("voiceName") or ""
        self.tools = [{"type": "function", "function": {"name": f["name"], "description": f.get("description", ""), "parameters": lower(f.get("parameters") or {"type": "object", "properties": {}})}}
                      for t in setup.get("tools") or [] for f in t.get("functionDeclarations") or []]
        self.handle = (setup.get("sessionResumption") or {}).get("handle") or uuid.uuid4().hex
        self.history = Talk.memory.setdefault(self.handle, [])
        while len(Talk.memory) > 8:
            Talk.memory.popitem(last=False)
        self.system = {"role": "system", "content": text + MISHEARD}
        self.online = not str(setup.get("model") or "").endswith("-offline")
        self.vad = parts.vad()
        self.left = b""
        self.before = collections.deque(maxlen=10)
        self.voiced = self.quiet = 0
        self.ear = None
        self.stop = threading.Event()
        self.turn = None
        self.playing_until = 0.0
        self.voiced_lines: list = []       # [sentence, seconds of sound] of the latest reply
        self.asked_at = None               # the user entry that reply answers
        self.heard_for = None              # seconds of it the user heard, when they cut it off
        self.answers: queue.Queue = queue.Queue()
        self.lock = threading.Lock()
        self.timing: dict = {}

    def say(self, obj: dict) -> None:
        try:
            self.ws.send(json.dumps(obj))
        except Exception:  # noqa: BLE001 - the page hung up; the reader ends the talk
            self.stop.set()

    def run(self) -> None:
        self.read_ahead()
        self.say({"setupComplete": {}})
        self.say({"sessionResumptionUpdate": {"resumable": True, "newHandle": self.handle}})
        try:
            for raw in self.ws:
                m = json.loads(raw)
                rt = m.get("realtimeInput") or {}
                if "audio" in rt:
                    self.hear(base64.b64decode(rt["audio"]["data"]))
                if "played" in rt:
                    self.heard_for = float(rt["played"])
                if rt.get("text"):
                    self.note(str(rt["text"]))
                for r in (m.get("toolResponse") or {}).get("functionResponses") or []:
                    self.answers.put(r)
        finally:
            self.stop.set()
            if self.ear:
                self.ear.cancel()

    # -- hearing ------------------------------------------------------------ #
    def busy(self) -> bool:
        return bool(self.turn and self.turn.is_alive()) or time.time() < self.playing_until

    def hear(self, pcm: bytes) -> None:
        self.left += pcm
        while len(self.left) >= FRAME * 2:
            frame, self.left = self.left[:FRAME * 2], self.left[FRAME * 2:]
            loud = self.vad(frame) > 0.5
            if self.ear is None:
                self.before.append(frame)
                self.voiced = self.voiced + 1 if loud else 0
                if self.voiced >= (BARGE if self.busy() else START):
                    self.interrupt()
                    self.ear, self.quiet = self.parts.listen(), 0
                    self.ear.voiced = self.voiced
                    self.ear.feed(b"".join(self.before))
                    self.before.clear()
                    self.read_ahead()
                continue
            self.ear.feed(frame)
            self.ear.voiced += loud
            if loud and self.quiet >= GUESS:
                self.ear.cancel()
            self.quiet = 0 if loud else self.quiet + 1
            if self.quiet == GUESS:
                self.ear.guess()
            if self.quiet >= STOP:
                ear, self.ear, self.voiced = self.ear, None, 0
                self.begin(ear.finish, time.time() - STOP * FRAME / RATE_IN, ear=ear)

    def read_ahead(self) -> None:
        """Let the model take in the talk so far while the user is still speaking."""
        old = self.turn

        def run():
            if old:
                old.join(5)
            try:
                self.parts.ready([self.system, *self.history], self.offered())
            except Exception as exc:  # noqa: BLE001 - only speed is lost
                print("reading ahead failed:", repr(exc), file=sys.stderr, flush=True)
        threading.Thread(target=run, daemon=True).start()

    def offered(self) -> list:
        """One tool list for every call: a different list makes the model read the whole talk again."""
        return [*self.tools, NOTHING] if self.tools else []

    def interrupt(self) -> None:
        if not self.busy():
            return
        self.stop.set()
        self.playing_until = 0.0
        self.say({"serverContent": {"interrupted": True}})

    def _forget_unheard(self) -> None:
        """After an interruption the talk so far holds only what was actually heard."""
        left, self.heard_for = self.heard_for, None
        start = next((i for i, m in enumerate(self.history) if m is self.asked_at), None)
        if left is None or start is None or left >= sum(sec for _, sec in self.voiced_lines) - .2:
            return
        kept = []
        for line, seconds in self.voiced_lines:
            words = line.split()
            kept += words[:round(len(words) * max(0.0, min(1.0, left / seconds)))] if seconds else []
            left -= seconds
        said = [m for m in self.history[start + 1:] if m["role"] == "assistant" and m["content"]]
        for m in said:
            m["content"] = ""
        if said:
            said[0]["content"] = " ".join([*kept, "(interrupted)"])
        self.history[:] = [m for m in self.history if m["role"] != "assistant" or m["content"] or m.get("tool_calls")]

    def note(self, text: str) -> None:
        if self.ear is None:           # a note from the app never talks over the user
            last = next((m["content"] for m in reversed(self.history) if m["role"] == "user" and not m["content"].startswith("[")), "")
            tongue = "everyday Egyptian Arabic" if is_arabic(last) else "English"
            self.begin(lambda: f"{text} [Answer in {tongue}.]", time.time(), heard=False)

    # -- answering ---------------------------------------------------------- #
    def begin(self, words, ended: float, heard: bool = True, ear=None) -> None:
        old, self.stop = self.turn, threading.Event()
        self.turn = threading.Thread(target=self._answer, args=(words, self.stop, old, ended, heard, ear), daemon=True)
        self.turn.start()

    def _answer(self, words, stop, old, ended, heard, ear=None) -> None:
        if old:
            old.join(20)
        self._forget_unheard()
        text = words().strip()
        times = {"ended": ended, "text": time.time()}
        if not text:
            print("heard nothing usable", file=sys.stderr, flush=True)
            if getattr(ear, "voiced", 0) < LOST_FRAMES:
                return               # a cough or a click, not words
            last = next((m["content"] for m in reversed(self.history) if m["role"] == "user"), "")
            text, heard = LOST + (EGYPTIAN if EGYPTIAN in last else ENGLISH), False
        if heard:
            self.say({"serverContent": {"inputTranscription": {"text": text}}})
        unsure = text.startswith(LOST) or bool(getattr(ear, "unsure", False))
        self.voiced_lines = []
        self.history.append({"role": "user", "content": text + HARD * unsure + (EGYPTIAN if is_arabic(text) else ENGLISH) * heard})
        self.asked_at = self.history[-1]
        lines: queue.Queue = queue.Queue()
        voice = threading.Thread(target=self._voice, args=(lines, stop, times), daemon=True)
        voice.start()
        promised = False
        try:
            for i in range(4):
                if not self._round(lines, stop, times, [] if unsure else self.offered()):   # never act on words nobody is sure of
                    promised = i == 0 and heard and not unsure and not ASKING.search(text)
                    break
        except Exception as exc:  # noqa: BLE001 - one failed answer must not end the talk
            print("answer failed:", repr(exc), file=sys.stderr, flush=True)
            if not stop.is_set():
                lines.put("Sorry, I could not answer that. Please try again.")
        lines.put(None)
        voice.join()
        del self.history[:-40]
        while self.history and self.history[0]["role"] != "user":   # never start on half an exchange
            self.history.pop(0)
        if not stop.is_set():
            self.timing = {k: round((v - ended) * 1000) for k, v in times.items() if k != "ended"}
            print("timing ms after speech:", json.dumps(self.timing), file=sys.stderr, flush=True)
            self.say({"serverContent": {"turnComplete": True}})
        if promised and not stop.is_set():       # after the reply, so nobody waits for it
            try:
                self._keep_promise(stop)
            except Exception as exc:  # noqa: BLE001
                print("checking the promise failed:", repr(exc), file=sys.stderr, flush=True)

    def _round(self, lines, stop, times, tools) -> bool:
        """One reply from the model. True when it used a tool and should go on."""
        buf, said, calls, cut = "", "", [], False
        for kind, value in self.parts.think([self.system, *self.history], tools, stop):
            if stop.is_set():
                break
            if kind == "calling":          # a tool call is being written: say what came before it now
                for p in pieces(buf, True)[0]:
                    cut = True
                    lines.put(p)
                buf = ""
            elif kind == "text":
                times.setdefault("thought", time.time())
                said += value
                done, buf = pieces(buf + value, first=not cut)
                for p in done:
                    cut = True
                    lines.put(p)
            elif value["name"] != "nothing_to_do":
                calls.append(value)
        if not stop.is_set():
            for p in pieces(buf, True)[0]:
                lines.put(p)
        if stop.is_set():
            calls = []
            said += " (interrupted)" if said else ""
        entry = {"role": "assistant", "content": said}
        if calls:
            entry["tool_calls"] = as_calls(calls)
        if said or calls:
            self.history.append(entry)
        return bool(calls) and self._use(calls, stop)

    def _keep_promise(self, stop) -> None:
        """A small model sometimes says it is starting work and forgets to. Ask once more, silently."""
        names = ("start_task", "stop_task")
        if not any(t["function"]["name"] in names for t in self.tools):
            return
        ask = [self.system, *self.history, {"role": "user", "content": PROMISED}]
        calls = [v for kind, v in self.parts.think(ask, self.offered(), stop, must=True) if kind == "tool" and v["name"] in names]
        if calls and not stop.is_set():
            self.history[-1]["tool_calls"] = as_calls(calls)
            self._use(calls, stop)

    def _use(self, calls, stop) -> bool:
        """Have Orion run the tools and note what came back."""
        while not self.answers.empty():
            self.answers.get_nowait()
        self.say({"toolCall": {"functionCalls": calls}})
        got, until = {}, time.time() + 15
        while len(got) < len(calls) and time.time() < until and not stop.is_set():
            try:
                r = self.answers.get(timeout=.1)
                got[r.get("id")] = (r.get("response") or {}).get("result")
            except queue.Empty:
                pass
        for c in calls:
            r = got.get(c["id"], "No answer from the app.")
            if c["name"] == "stop_task":
                r = f"{r} (The work was cut short, so it is not finished or ready. Say only that it is stopped.)"
            self.history.append({"role": "tool", "tool_call_id": c["id"], "content": r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)})
        return not stop.is_set()

    def _voice(self, lines, stop, times) -> None:
        while (line := lines.get()) is not None:
            text = spoken(line)
            if not text or stop.is_set():
                continue
            self.say({"serverContent": {"outputTranscription": {"text": text + " "}}})
            if is_arabic(text) and not self.online:
                continue               # its voice is online; the words stay on screen
            try:
                sounded = [text, 0.0]
                self.voiced_lines.append(sounded)
                for pcm in self.parts.speak(text, self.voice, stop):
                    if stop.is_set():
                        break
                    times.setdefault("sound", time.time())
                    sounded[1] += len(pcm) / 2 / RATE_OUT
                    self.playing_until = max(self.playing_until, time.time()) + len(pcm) / 2 / RATE_OUT
                    self.say({"serverContent": {"modelTurn": {"parts": [{"inlineData": {"mimeType": f"audio/pcm;rate={RATE_OUT}", "data": base64.b64encode(pcm).decode()}}]}}})
            except Exception as exc:  # noqa: BLE001 - the words are still on screen
                print("voice failed:", repr(exc), file=sys.stderr, flush=True)


def as_calls(calls) -> list[dict]:
    return [{"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": json.dumps(c["args"], ensure_ascii=False)}} for c in calls]


def lower(schema):
    """Gemini writes types in capitals; everyone else in lower case."""
    if isinstance(schema, dict):
        return {k: v.lower() if k == "type" and isinstance(v, str) else lower(v) for k, v in schema.items()}
    return [lower(v) for v in schema] if isinstance(schema, list) else schema


def serve(parts, port: int, token: str):
    from websockets.sync.server import serve as listen

    def talk(ws):
        given = ws.request.headers.get("x-goog-api-key") or ""
        if ws.request.headers.get("Origin") or not hmac.compare_digest(given.encode(), token.encode()):
            return ws.close(1008, "not allowed")
        Talk(ws, parts, json.loads(ws.recv(timeout=10)).get("setup") or {}).run()

    return listen(talk, "127.0.0.1", port, max_size=None, compression=None)


def leave_with(pid: int) -> None:
    """End this process when Orion's ends. llama-server goes with us, see live_parts.with_us.

    Orion's process is watched rather than our stdin: on Windows a waiting read on stdin freezes the loading of libraries.
    """
    if os.name == "nt":
        import ctypes

        k = ctypes.WinDLL("kernel32")
        k.OpenProcess.restype = ctypes.c_void_p
        k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        handle = k.OpenProcess(0x00100000, False, pid)       # SYNCHRONIZE
        if handle:
            k.WaitForSingleObject(handle, 0xFFFFFFFF)
    else:
        while os.getppid() == pid:
            time.sleep(2)
    os._exit(0)


def main() -> None:
    import live_parts

    token = os.environ.pop("ORION_LIVE_TOKEN")

    threading.Thread(target=leave_with, args=(int(os.environ["ORION_LIVE_PARENT"]),), daemon=True).start()
    parts = live_parts.Parts()
    server = serve(parts, 0, token)
    print(json.dumps({"ready": True, "port": server.socket.getsockname()[1]}), flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
