import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chat_recap
import claude_agent_engine as engine
import loop_guard
import omni_tools

CHAT = [{"role": "user", "content": "how to update Orion Alpha", "created": 10}, {"role": "assistant", "content": "It sees no video request.", "created": 11},
        {"role": "tool", "name": "mcp__orion__studio_look", "content": "x", "created": 12}, {"role": "user", "content": "try", "created": 20}]


class Recap(unittest.TestCase):
    def test_a_late_engine_hears_what_was_said_before(self):
        said = chat_recap.recap(CHAT)
        self.assertIn("how to update Orion Alpha", said)
        self.assertIn("studio_look x1", said)
        self.assertNotIn("User: try", said)

    def test_nothing_missed_says_nothing(self):
        self.assertEqual(chat_recap.recap(CHAT, since=15), "")
        self.assertEqual(chat_recap.recap(CHAT[-1:]), "")
        self.assertEqual(chat_recap.recap([]), "")

    def test_a_long_chat_keeps_its_first_request_and_stays_short(self):
        rows = [CHAT[0]] + [{"role": r, "content": f"{i} " + "word " * 400, "created": 20 + i} for i in range(30) for r in ("user", "assistant")]
        said = chat_recap.recap(rows + [CHAT[-1]])
        self.assertIn("how to update Orion Alpha", said)
        self.assertLess(len(said), 8000)


class OldAnswers(unittest.TestCase):
    def test_a_file_that_quotes_a_failure_was_still_read(self):
        old = "studio_blender failed: Blender: 0 of 90 done, working."
        self.assertFalse(engine._did_not_work("mcp__orion__read_file", old))
        self.assertTrue(engine._did_not_work("mcp__orion__studio_blender", old))
        self.assertTrue(engine._did_not_work("mcp__orion__read_file", "tool error: no such file"))
        self.assertTrue(engine._did_not_work("mcp__orion__web_search", "web_search failed: offline"))

    def test_old_answers_go_out_of_sight_and_fresh_ones_stay(self):
        with tempfile.TemporaryDirectory() as d:
            box = Path(d) / "omni" / "requests"
            box.mkdir(parents=True)
            for name in ("old.txt", "busy.txt", "busy.json", "new.txt", "guide.md"):
                (box / name).write_text(name, encoding="utf-8")
                if name != "new.txt":
                    os.utime(box / name, (time.time() - 5000,) * 2)
            self.assertEqual(omni_tools.tidy(Path(d)), 1)
            self.assertEqual(sorted(p.name for p in box.iterdir()), [".old", "busy.json", "busy.txt", "guide.md", "new.txt"])
            self.assertEqual((box / ".old" / "old.txt").read_text(encoding="utf-8"), "old.txt")

    def test_a_folder_without_films_is_left_alone(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(omni_tools.tidy(Path(d)), 0)
            self.assertEqual(list(Path(d).iterdir()), [])


class Looks(unittest.TestCase):
    def look(self, text):
        guard, said = loop_guard.LoopGuard(), []
        for i, args in enumerate(({}, {"wait": True}, {"agent": "Orion"}, {"agent": "Orion", "export": True})):
            guard.see("tool", {"id": i, "name": "mcp__orion__studio_look", "args": args})
            said.append(guard.see("tool_result", {"id": i, "ok": True, "output": text.format(i + 2)}))
        return said

    def test_the_same_look_asked_four_ways_is_a_circle(self):
        said = self.look("NOTHING CHANGED since your last look (look {} at the same composition)")
        self.assertEqual(said[:3], [None] * 3)
        self.assertIn("same unchanged film", said[3])

    def test_waiting_for_blender_is_not(self):
        self.assertEqual(self.look("NOTHING CHANGED since your last look (look {} at the same composition) Blender: 3 of 90 done, working."), [None] * 4)


if __name__ == "__main__":
    unittest.main()
