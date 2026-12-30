import tempfile
import unittest
from pathlib import Path

import token_saver


class TokenSaverTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        token_saver.reset()

    def test_short_output_is_untouched(self):
        self.assertEqual(token_saver.clip("hello", "c1", "search", Path(self.tmp.name)), "hello")
        self.assertEqual(token_saver.saved("c1"), 0)

    def test_long_output_is_clipped_saved_to_disk_and_counted(self):
        text = "A" * 9000 + "B" * 20000 + "C" * 3000
        out = token_saver.clip(text, "c1", "run_command", Path(self.tmp.name))
        self.assertLess(len(out), 13000)
        self.assertTrue(out.startswith("A" * 8000))
        self.assertTrue(out.endswith("C" * 3000))
        full = list((Path(self.tmp.name) / ".cache" / "outputs").glob("*.txt"))
        self.assertEqual(full[0].read_text(encoding="utf-8"), text)
        self.assertIn(full[0].name, out)
        self.assertEqual(token_saver.saved("c1"), (len(text) - len(out)) // 4)

    def test_history_size_decides_compaction(self):
        self.assertFalse(token_saver.needs_compaction([("user", "x" * 100)] * 20))
        self.assertTrue(token_saver.needs_compaction([("user", "x" * 20000)] * 4))
        # nothing older than the latest exchange to summarize
        self.assertFalse(token_saver.needs_compaction([("user", "x" * 90000)] * 2))


if __name__ == "__main__":
    unittest.main()
