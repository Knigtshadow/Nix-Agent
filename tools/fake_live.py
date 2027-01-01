"""A stand-in for the Gemini Live service, for tests and offline UI checks. Speaks a tone."""
from __future__ import annotations

import base64
import json
import math
import struct
import threading
import time


def tone(seconds: float, hz: float = 220) -> str:
    n = int(24000 * seconds)
    return base64.b64encode(b"".join(struct.pack("<h", int(9000 * math.sin(6.283 * hz * i / 24000) * (0.55 + 0.45 * math.sin(i / 2600)))) for i in range(n))).decode()


class FakeLive:
    """Loud audio then quiet makes a turn. The nth turn follows `script`: 'talk', 'long' or 'task'."""

    def __init__(self, refuse=(), bad_key=False, script=("talk",)):
        from websockets.sync.server import serve

        self.refuse, self.bad_key, self.script = set(refuse), bad_key, list(script)
        self.setups, self.messages, self.keys, self.sockets = [], [], [], []
        self.turns = 0
        self.server = serve(self._serve, "127.0.0.1", 0, max_size=None)
        self.url = f"ws://127.0.0.1:{self.server.socket.getsockname()[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()

    def _serve(self, ws):
        self.keys.append(ws.request.headers.get("x-goog-api-key"))
        setup = json.loads(ws.recv())["setup"]
        self.setups.append(setup)
        if self.bad_key:
            return ws.close(1007, "API key not valid. Please pass a valid API key.")
        if setup["model"].removeprefix("models/") in self.refuse:
            return ws.close(1008, f"{setup['model']} is not found for API version v1beta")
        self.sockets.append(ws)

        def say(o):
            try:
                ws.send(json.dumps(o))
            except Exception:  # noqa: BLE001 - the other side hung up
                pass

        say({"setupComplete": {}})
        say({"sessionResumptionUpdate": {"resumable": True, "newHandle": f"h{len(self.setups)}"}})
        talking, busy = False, threading.Event()

        def reply(kind):
            busy.set()
            self.turns += 1
            if kind == "task":
                say({"toolCall": {"functionCalls": [{"id": "c1", "name": "start_task", "args": {"instruction": "Make a hello page"}}]}})
            for i in range(60 if kind == "long" else 6):
                if not busy.is_set():
                    return
                say({"serverContent": {"modelTurn": {"parts": [{"inlineData": {"mimeType": "audio/pcm;rate=24000", "data": tone(.1, 180 + 20 * (i % 5))}}]},
                                       "outputTranscription": {"text": ["Sure, ", "working ", "on ", "it. "][i % 4]}}})
                time.sleep(.03)
            say({"serverContent": {"turnComplete": True}})
            busy.clear()

        try:
            for raw in ws:
                m = json.loads(raw)
                rt = m.get("realtimeInput") or {}
                if "audio" not in rt:
                    self.messages.append(m)
                if rt.get("text"):
                    threading.Thread(target=reply, args=("talk",), daemon=True).start()
                if "audio" in rt:
                    pcm = base64.b64decode(rt["audio"]["data"])
                    v = struct.unpack(f"<{len(pcm) // 2}h", pcm)
                    loud = bool(v) and sum(map(abs, v)) / len(v) > 500
                    if loud and busy.is_set():
                        busy.clear()
                        say({"serverContent": {"interrupted": True}})
                    if talking and not loud:
                        say({"serverContent": {"inputTranscription": {"text": "Please make a page"}}})
                        threading.Thread(target=reply, args=(self.script[min(self.turns, len(self.script) - 1)],), daemon=True).start()
                    talking = loud
        except Exception:  # noqa: BLE001
            pass
