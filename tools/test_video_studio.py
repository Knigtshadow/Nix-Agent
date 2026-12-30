#!/usr/bin/env python3
"""python tools/test_video_studio.py"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import studios  # noqa: E402
import video_studio as vs  # noqa: E402


class Timeline(unittest.TestCase):
    def test_round_trip_bounds_and_rev(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.assertEqual(vs.load(folder)["rev"], "")
            saved = vs.save(folder, {"tracks": {"video": [{"src": "a.mp4", "speed": 99, "out": "x"}, {"src": ""}],
                                                "titles": [{"text": "Hi", "color": "red;}"}]}})
            clip = saved["timeline"]["tracks"]["video"]
            self.assertEqual((len(clip), clip[0]["speed"], clip[0]["out"]), (1, 4, 5))
            self.assertEqual(saved["timeline"]["tracks"]["titles"][0]["color"], "#ffffff")
            self.assertEqual(vs.load(folder)["rev"], saved["rev"])

    def test_broken_file_is_reported_not_replaced(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / vs.TIMELINE
            path.parent.mkdir(parents=True)
            path.write_text("{oops", encoding="utf-8")
            state = vs.load(Path(tmp))
            self.assertIsNone(state["timeline"])
            self.assertIn("cannot be read", state["error"])
            self.assertRaises(ValueError, vs.save, Path(tmp), [1])

    def test_media_lists_project_files_and_skips_hidden(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in ("shot.mp4", "a.txt", ".hidden.mp4", "data/x.mp4"):
                (folder / name).parent.mkdir(exist_ok=True)
                (folder / name).write_bytes(b"1")
            self.assertEqual([m["src"] for m in vs.media(folder, folder / "none")], ["shot.mp4"])

    def test_agent_is_told_about_the_editor(self):
        self.assertIn("video/timeline.json", studios.brief("trim this video"))
        self.assertNotIn("Video studio", studios.brief("fix the login page"))


if __name__ == "__main__":
    unittest.main()
