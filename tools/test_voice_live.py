import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import voice_live


class VoiceTurnTest(unittest.TestCase):
    def turn(self, reply, **payload):
        seen = []

        def complete(messages):
            seen.extend(messages)
            return reply

        return voice_live.plan_turn({"text": "hello", **payload}, complete), seen

    def test_a_command_becomes_a_task(self):
        out, _ = self.turn('```json\n{"say": "On it.", "action": "task", "task": "Build a landing page"}\n```')
        self.assertEqual(out, {"say": "On it.", "action": "task", "task": "Build a landing page"})

    def test_plain_text_is_only_spoken(self):
        out, _ = self.turn("It is about halfway.")
        self.assertEqual(out, {"say": "It is about halfway.", "action": "none", "task": ""})

    def test_side_questions_never_start_work(self):
        out, _ = self.turn(json.dumps({"say": "Sure", "action": "task", "task": "rm"}), mode="side")
        self.assertEqual(out["action"], "none")

    def test_a_task_without_text_does_nothing(self):
        out, _ = self.turn('{"say": "ok", "action": "task", "task": ""}')
        self.assertEqual(out["action"], "none")

    def test_task_status_reaches_the_model(self):
        _, seen = self.turn("{}", task={"running": True, "steps": ["write_file index.html"]})
        self.assertIn("write_file index.html", seen[0]["content"])

    def test_unknown_voice_falls_back_to_the_default(self):
        self.assertEqual(voice_live.voice_id("nope"), voice_live.VOICES[0]["id"])


class SpeechModelTest(unittest.TestCase):
    def test_concurrent_callers_load_the_model_once(self):
        loads = []

        def load(name, download_root):
            time.sleep(0.05)
            loads.append(name)
            return object()

        with tempfile.TemporaryDirectory() as d, mock.patch.dict(sys.modules, {"whisper": mock.Mock(load_model=load)}), mock.patch.object(voice_live, "_speech_model", None):
            (Path(d) / "small.pt").write_bytes(b"x")
            got = []
            threads = [threading.Thread(target=lambda: got.append(voice_live.speech_model(Path(d)))) for _ in range(3)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(loads, ["small"])
        self.assertEqual(len({id(m) for m, _ in got}), 1)

    def test_a_missing_model_is_never_downloaded(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(voice_live, "_speech_model", None):
            with self.assertRaisesRegex(RuntimeError, "not installed"):
                voice_live.speech_model(Path(d))


if __name__ == "__main__":
    unittest.main()
