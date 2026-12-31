import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import gemini_live as gl
from fake_live import FakeLive

LOUD, QUIET = b"\x00\x20" * 1600, b"\x00\x00" * 1600


class LiveTest(unittest.TestCase):
    def open(self, voice="Puck", **kw):
        fake = FakeLive(**kw)
        self.addCleanup(fake.stop)
        s = gl.LiveSession("secret-key", "c1", voice, url=fake.url)
        self.addCleanup(s.close)
        return fake, s

    def until(self, s, kind, seconds=5):
        seen, end = [], time.time() + seconds
        while time.time() < end:
            try:
                seen.append(s.events.get(timeout=.2))
            except Exception:
                continue
            if seen[-1][0] == kind:
                return seen
        self.fail(f"no {kind}; saw {[k for k, _ in seen]}")

    def wait(self, cond):
        end = time.time() + 5
        while time.time() < end and not cond():
            time.sleep(.02)
        self.assertTrue(cond())

    def test_a_spoken_turn_streams_back(self):
        fake, s = self.open()
        s.start(); s.audio(LOUD); s.audio(QUIET)
        kinds = [k for k, _ in self.until(s, "turn")]
        self.assertIn("heard", kinds); self.assertIn("audio", kinds)
        self.assertEqual([x["role"] for x in s.lines], ["user", "voice"])
        self.assertEqual(fake.setups[0]["generationConfig"]["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"], "Puck")
        self.assertEqual(fake.keys, ["secret-key"])

    def test_speaking_over_it_interrupts(self):
        _, s = self.open(script=("long",))
        s.start(); s.audio(LOUD); s.audio(QUIET); self.until(s, "audio"); s.audio(LOUD)
        self.until(s, "interrupted")

    def test_a_refused_model_moves_to_the_next(self):
        _, s = self.open(refuse=["gemini-live-1"])
        self.assertEqual(s.start().model, "gemini-4-live")

    def test_a_bad_key_stops_at_once_and_is_not_repeated(self):
        fake, s = self.open(bad_key=True)
        with self.assertRaises(gl.LiveError) as e:
            s.start()
        self.assertEqual(e.exception.code, "key"); self.assertNotIn("secret-key", str(e.exception)); self.assertEqual(len(fake.setups), 1)

    def test_a_tool_call_and_its_answer(self):
        fake, s = self.open(script=("task",))
        s.start(); s.audio(LOUD); s.audio(QUIET)
        name, call = self.until(s, "tool")[-1]
        self.assertEqual(call["args"]["instruction"], "Make a hello page")
        s.tool_result({**call, "result": "started"})
        self.wait(lambda: any("toolResponse" in m for m in fake.messages))
        sent = next(m for m in fake.messages if "toolResponse" in m)["toolResponse"]["functionResponses"][0]
        self.assertEqual((sent["id"], sent["response"]), ("c1", {"result": "started"}))

    def test_a_dropped_connection_resumes(self):
        fake, s = self.open()
        s.start(); self.wait(lambda: s.handle == "h1")
        fake.sockets[0].close(); self.until(s, "ready")
        self.assertEqual(fake.setups[1]["sessionResumption"], {"handle": "h1"})

    def test_changing_voice_keeps_the_talk_and_speaks(self):
        fake, s = self.open()
        s.start(); self.wait(lambda: s.handle == "h1"); s.change("Kore")
        self.until(s, "ready"); self.until(s, "audio")
        self.assertEqual(fake.setups[1]["generationConfig"]["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"], "Kore")

    def test_goaway_waits_for_the_pause(self):
        fake, s = self.open()
        s.start(); s._open_line = True; s._take({"goAway": {"timeLeft": "5s"}})
        self.assertEqual(len(fake.setups), 1)
        fake.sockets[0].send(json.dumps({"serverContent": {"turnComplete": True}})); self.until(s, "ready")

    def test_a_lost_page_ends_the_session(self):
        _, s = self.open()
        s.start(); s.events.put(("beat", {}))
        gl.stream(s, mock.Mock(side_effect=BrokenPipeError))
        self.assertTrue(s.closed)

    def test_the_record_is_kept_even_without_a_summary(self):
        s = gl.LiveSession("k", "c1"); s.lines = [{"role": "user", "text": "أهلا", "time": 1}]
        with tempfile.TemporaryDirectory() as d:
            gl.finish(s, Path(d), mock.Mock(side_effect=OSError))
            self.assertEqual(gl.chats(Path(d), "c1")[0]["lines"][0]["text"], "أهلا")
            self.assertEqual(gl.chats(Path(d), "other"), [])

    def test_thirty_distinct_voices_and_a_safe_default(self):
        self.assertEqual(len({v["id"] for v in gl.VOICES}), 30); self.assertEqual(gl.voice_id("nope"), "Kore")


if __name__ == "__main__":
    unittest.main()
