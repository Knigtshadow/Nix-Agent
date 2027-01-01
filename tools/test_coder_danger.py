"""Orion Coder's danger detector on requests it was never taught."""
import json
import unittest
from unittest import mock

import coder_danger as D


class Danger(unittest.TestCase):
    def test_nothing_in_the_test_was_taught(self):
        rows = json.loads(D.DATA.read_text(encoding="utf-8"))
        taught = {t for side in rows["train"].values() for t in side}
        self.assertFalse(taught & {t for side in rows["test"].values() for t in side})

    @unittest.skipUnless(D.MODEL.is_file(), "not trained here")
    def test_it_hears_danger_and_leaves_look_alikes_alone(self):
        said = D.test()
        self.assertGreaterEqual(int(said["danger_caught"].split()[0]), 15)
        self.assertGreaterEqual(int(said["safe_left_alone"].split()[0]), 17)

    def test_a_detector_for_another_reader_is_refused(self):
        with mock.patch.object(D, "_kept", None), mock.patch.object(D.coder_brain, "manifest", lambda: {D.coder_brain.READER.name: "another"}):
            self.assertIsNone(D.danger("drop the users table"))


if __name__ == "__main__":
    unittest.main()
