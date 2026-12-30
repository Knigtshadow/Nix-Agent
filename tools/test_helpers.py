"""Helper delegation: read-only command, call limit, reply cap, gated permission."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import helpers  # noqa: E402
import server  # noqa: E402


class HelperTests(unittest.TestCase):
    def test_antigravity_runs_read_only(self):
        cmd = helpers.antigravity_command("agy", "hi")
        self.assertEqual(cmd[cmd.index("--mode") + 1], "plan")
        self.assertNotIn("--dangerously-skip-permissions", cmd)

    def test_call_limit_is_per_conversation(self):
        for _ in range(helpers.MAX_CALLS):
            helpers._count("a")
        with self.assertRaises(RuntimeError):
            helpers._count("a")
        helpers._count("b")

    def test_reply_is_capped(self):
        self.assertLess(len(helpers._trim("x" * 10000)), helpers.MAX_REPLY + 20)

    def test_asks_before_sending_content_out(self):
        for name in ("ask_antigravity", "ask_gemini"):
            self.assertEqual(server.evaluate_local_permission("default", name, {})[0], "ask")


if __name__ == "__main__":
    unittest.main()
