import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ae_approvals as ae  # noqa: E402


def call(name, server="after-effects-bridge", **arguments):
    return {"ServerName": server, "ToolName": name, "Arguments": arguments}


class ApprovalTests(unittest.TestCase):
    def test_first_approval_covers_ordinary_steps_in_that_chat_only(self):
        self.assertFalse(ae.covered("a", call("create-composition")))
        ae.remember("a", call("create-composition"), True)
        self.assertTrue(ae.covered("a", call("batch", steps=["create-text-layer"])))
        self.assertFalse(ae.covered("b", call("batch")))

    def test_destructive_and_foreign_calls_always_ask(self):
        ae.remember("c", call("batch"), True)
        for args in (call("new-project"), call("delete-item"), call("call-tool", tool="run-extendscript"),
                     call("batch", steps=[{"tool": "remove-layer"}]), call("x", server="windows-mcp"),
                     {"CommandLine": "dir"}):
            self.assertFalse(ae.covered("c", args), args)

    def test_a_rejection_grants_nothing(self):
        ae.remember("d", call("batch"), False)
        self.assertFalse(ae.covered("d", call("batch")))


if __name__ == "__main__":
    unittest.main()
