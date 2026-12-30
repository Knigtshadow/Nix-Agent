"""Approvals over the agent protocol, against a fake agent."""
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path[:0] = [str(TOOLS), str(TOOLS.parent / "agent")]

import antigravity_acp_engine as acp  # noqa: E402
import server  # noqa: E402


def turn(answer, **extra):
    events = acp.stream_turn("chat", "hi", binary="", model="m", cwd=TOOLS,
                             approve=lambda call_id: answer,
                             command=[sys.executable, str(TOOLS / "fake_acp_agent.py")], **extra)
    return list(events)


class AcpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        acp.SESSIONS_FILE = Path(self.tmp.name) / "sessions.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_approved_command_runs(self):
        events = turn(True)
        kinds = [e["type"] for e in events]
        self.assertLess(kinds.index("approval"), kinds.index("token"))
        finished = [e for e in events if e["type"] == "tool" and e["status"] == "done"][0]
        self.assertTrue(finished["ok"])
        self.assertEqual(events[-1]["response"], "done")

    def test_rejected_or_unanswered_command_does_not_run(self):
        for answer in (False, None):
            finished = [e for e in turn(answer) if e["type"] == "tool" and e["status"] == "done"][0]
            self.assertFalse(finished["ok"])
            self.assertEqual(finished["output"], "Rejected by you.")

    def test_stop_ends_the_turn(self):
        events = turn(True, is_cancelled=lambda: True)
        self.assertEqual(events[-1]["type"], "done")
        self.assertFalse(events[-1]["ok"])

    def test_session_is_remembered(self):
        turn(True)
        self.assertEqual(acp._load_sessions()["chat"], "s1")

    def test_which_modes_ask(self):
        self.assertTrue(server._wants_approvals("default", None))
        self.assertTrue(server._wants_approvals("auto", None))
        self.assertFalse(server._wants_approvals("turbo", None))
        self.assertFalse(server._wants_approvals("default", ["img"]))


if __name__ == "__main__":
    unittest.main()
