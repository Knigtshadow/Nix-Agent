"""Declining one tool call must not abort the whole run."""
import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import claude_agent_engine as engine


class DeclinedToolTests(unittest.TestCase):
    def test_the_agent_hears_no_and_carries_on(self):
        saved = dict(engine._DEPS), engine._permission_decision
        try:
            engine._DEPS.clear()
            engine._DEPS.update(cid="t", wait_approval=lambda cid, aid: False)
            engine._permission_decision = lambda *a: ("ask", "")
            for name in ("mcp__orion__write_file", "mcp__after-effects__create_composition"):
                result = asyncio.run(engine._can_use_tool(name, {}, None))
                self.assertFalse(result.interrupt, name)
                self.assertIn("declined", result.message, name)
        finally:
            engine._DEPS.clear()
            engine._DEPS.update(saved[0])
            engine._permission_decision = saved[1]

    def test_tools_from_elsewhere_are_refused(self):
        result = asyncio.run(engine._can_use_tool("mcp__cua-driver__click", {}, None))
        self.assertEqual(type(result).__name__, "PermissionResultDeny")

    def test_a_policy_block_does_not_end_the_run_either(self):
        saved = dict(engine._DEPS), engine._permission_decision
        try:
            engine._DEPS.clear()
            engine._DEPS.update(cid="t", read_only=True)
            engine._permission_decision = lambda *a: ("deny", "read-only")
            result = asyncio.run(engine._can_use_tool("mcp__orion__ask_gemini", {}, None))
            self.assertEqual((result.behavior, result.interrupt), ("deny", False))
        finally:
            engine._DEPS.clear()
            engine._DEPS.update(saved[0])
            engine._permission_decision = saved[1]


if __name__ == "__main__":
    unittest.main()
