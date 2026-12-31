import os
import tempfile
import unittest
from pathlib import Path

import brain


class BrainTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["ORION_BRAIN_DIR"] = self.tmp.name
        Path(self.tmp.name, "motion-graphics.md").write_text("# Motion\n- Ease out into place.", encoding="utf-8")

    def tearDown(self):
        os.environ.pop("ORION_BRAIN_DIR", None)
        self.tmp.cleanup()

    def test_notes_follow_the_kind_of_work(self):
        self.assertIn("Ease out", brain.for_kind("motion"))
        self.assertNotIn("Ease out", brain.for_kind("code"))
        self.assertEqual(brain.note_files("motion"), [".orion/brain/motion-graphics.md"])

    def test_a_lesson_is_kept_once_and_read_back(self):
        self.assertEqual(brain.learn("motion", "Titles need 1.5 seconds to read."), "Learned.")
        self.assertEqual(brain.learn("motion", "Titles need 1.5 seconds to read."), "Already known.")
        self.assertIn("1.5 seconds", brain.for_kind("motion"))
        self.assertIn("1.5 seconds", brain.search("titles read"))

    def test_secrets_and_unknown_kinds_are_refused(self):
        self.assertIn("Not saved", brain.learn("code", "the api_key = abc123 works"))
        self.assertIn("Unknown kind", brain.learn("../x", "something long enough here"))

    def test_missing_brain_is_harmless(self):
        os.environ["ORION_BRAIN_DIR"] = str(Path(self.tmp.name, "nope"))
        self.assertEqual(brain.for_kind("video"), "")
        self.assertIn("Nothing", brain.search("anything"))


if __name__ == "__main__":
    unittest.main()
