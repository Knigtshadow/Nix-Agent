"""One server per port, the saved permission mode as default, and read-only that holds on every route."""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]

import claude_agent_engine  # noqa: E402
import server  # noqa: E402
from agent.security_kernel import SecurityKernel  # noqa: E402

# The owner's global hooks (~/.gemini) must not run or decide anything here, and no test may wait for a person.
_isolated = [
    mock.patch.object(server.hooks, "discover_hooks", return_value={}),
    mock.patch.object(server, "wait_approval", side_effect=AssertionError("asked for approval")),
]


def setUpModule():
    for patch in _isolated:
        patch.start()


def tearDownModule():
    for patch in _isolated:
        patch.stop()


class OnePort(unittest.TestCase):
    def test_a_second_server_cannot_take_the_same_port(self):
        first = server.SinglePortHTTPServer(("127.0.0.1", 0), server.Handler)
        self.addCleanup(first.server_close)
        with self.assertRaises(OSError):
            server.SinglePortHTTPServer(first.server_address, server.Handler).server_close()

    def test_the_port_is_free_again_after_closing(self):
        first = server.SinglePortHTTPServer(("127.0.0.1", 0), server.Handler)
        first.server_close()
        server.SinglePortHTTPServer(first.server_address, server.Handler).server_close()


class PermissionDefault(unittest.TestCase):
    def test_the_saved_mode_is_used_when_none_is_named(self):
        with mock.patch.object(server, "_get_permission_mode", return_value="default"):
            self.assertEqual(server._requested_permission_mode({}), "default")
            self.assertEqual(server._requested_permission_mode({"permission_mode": "nonsense"}), "default")
            self.assertEqual(server._requested_permission_mode({"permission_mode": "Auto"}), "auto")


class NativeLoop(unittest.TestCase):
    def test_read_only_refuses_tools_it_did_not_offer(self):
        offered = {"read_file"}
        self.assertTrue(server._unoffered_reason("write_file", offered, True))
        self.assertTrue(server._unoffered_reason("spawn_subagent", offered, True))
        self.assertEqual(server._unoffered_reason("read_file", offered, True), "")
        self.assertEqual(server._unoffered_reason("write_file", offered, False), "")

    def test_gated_tools_never_run_in_the_unchecked_parallel_batch(self):
        self.assertEqual(server.PARALLEL_READS & server.GATED_TOOLS, set())

    def test_a_read_only_run_does_not_execute_a_forced_write(self):
        turns = [[("tool_calls", [{"id": "c1", "type": "function", "function": {
                     "name": "write_file", "arguments": '{"path": "never_written.txt", "content": "x"}'}},
                   {"id": "c2", "type": "function", "function": {"name": "spawn_subagent", "arguments": '{"task": "x"}'}}])],
                 [("content", "done")]]
        seen = []
        with mock.patch.multiple(server, upstream_stream=lambda *a, **k: iter(turns.pop(0)), get_messages=lambda cid: [],
                                 add_message=mock.DEFAULT, touch_conversation=mock.DEFAULT, execute_tool=mock.DEFAULT,
                                 run_subagent=mock.DEFAULT, KI_STORE=mock.DEFAULT, _brain_loop=None) as fakes, \
                mock.patch.object(server.cog, "record_episodic_trace"), mock.patch.object(server.cog, "log_telemetry_span"):
            server.agent_loop("guard-test", "vendor/model", "turbo", lambda kind, data: seen.append((kind, data)),
                              read_only=True, perm_mode="turbo")
        fakes["execute_tool"].assert_not_called()
        fakes["run_subagent"].assert_not_called()
        refused = [d for k, d in seen if k == "tool_result"]
        self.assertEqual([d["ok"] for d in refused], [False, False], seen)


class TurnBudget(unittest.TestCase):
    """12 commands per turn means per turn of one chat, not per server lifetime."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.kernel = SecurityKernel(tmp.name)
        self.kernel.update_policy({"action_budgets": {"commands_per_turn": 2}})
        patch = mock.patch.object(server, "SECURITY_KERNEL", self.kernel)
        patch.start()
        self.addCleanup(patch.stop)

    def ask(self, cid):
        return server._claude_permission("turbo", True, "turbo", "run_command", {"command": "echo hi"}, False, cid=cid)[0]

    def test_each_chat_has_its_own_budget_and_a_new_turn_resets_it(self):
        self.assertEqual([self.ask("a"), self.ask("a"), self.ask("a"), self.ask("b")], ["allow", "allow", "ask", "allow"])
        server.run_begin("a")
        self.addCleanup(server.run_end, "a")
        self.assertEqual(self.ask("a"), "allow")

    def test_a_chat_that_read_the_web_asks_before_writing(self):
        self.kernel.quarantine_untrusted_text("page", cid="a")
        write = lambda cid: server._claude_permission("turbo", True, "turbo", "write_file", {"path": "x.txt"}, False, cid=cid)[0]
        self.assertEqual([write("a"), write("b")], ["ask", "allow"])

    def test_read_only_refuses_even_when_the_budget_would_ask(self):
        call = lambda name, args: server._claude_permission("turbo", True, "turbo", name, args, True, cid="a")[0]
        self.assertEqual({call("run_command", {"command": "echo hi"}) for _ in range(4)}, {"deny"})
        self.assertEqual(call("fetch_url", {"url": "https://example.com"}), "deny")

    def test_the_native_loop_names_its_chat(self):
        turns = [[("tool_calls", [{"id": "c1", "type": "function", "function": {"name": "run_command", "arguments": '{"command": "echo hi"}'}}])],
                 [("content", "done")]]
        with mock.patch.multiple(server, upstream_stream=lambda *a, **k: iter(turns.pop(0)), get_messages=lambda cid: [],
                                 add_message=mock.DEFAULT, touch_conversation=mock.DEFAULT, execute_tool=lambda *a: "ok",
                                 KI_STORE=mock.DEFAULT, _brain_loop=None), \
                mock.patch.object(server.cog, "record_episodic_trace"), mock.patch.object(server.cog, "log_telemetry_span"):
            server.agent_loop("budget-test", "vendor/model", "turbo", lambda *a: None, perm_mode="turbo", auto_approve=True)
        self.assertEqual(self.kernel._turn_counts["budget-test"]["cmd"], 1)


class GeminiDesktopPlan(unittest.TestCase):
    def test_plan_is_read_only_there_too(self):
        # a wrong route must fail here, never start a real agent
        guard = mock.patch.object(server, "_agent_sdk_ready", side_effect=AssertionError("wrong engine"))
        guard.start()
        self.addCleanup(guard.stop)
        handler = mock.Mock()
        with mock.patch.multiple(server, _is_model_usable=lambda m: True, create_conversation=lambda *a: "guard-test",
                                 add_message=mock.DEFAULT, touch_conversation=mock.DEFAULT, run_begin=mock.DEFAULT,
                                 run_end=mock.DEFAULT, _record_usage_event=mock.DEFAULT, _gemini_desktop_chat=mock.DEFAULT) as fakes:
            fakes["_gemini_desktop_chat"].return_value = (True, "ok", "", {})
            for message, expected in (("/plan add a page", True), ("add a page", False)):
                server.Handler.handle_chat(handler, {"message": message, "model": "gemini-desktop/neon",
                                                            "engine": "auto", "perm_mode": "turbo"})
                self.assertIs(fakes["_gemini_desktop_chat"].call_args.kwargs["read_only"], expected, message)


class SilentRefusal(unittest.TestCase):
    """Antigravity ends its turn after a refused step; the chat must still say why."""
    def test_only_a_refused_step_counts(self):
        denied = "error: permission check failed for unsandboxed 'dir': user denied permission to run command"
        self.assertTrue(server._was_refused({"ok": False, "output": denied}))
        self.assertFalse(server._was_refused({"ok": False, "output": "exit 1"}))
        self.assertFalse(server._was_refused({"ok": True, "output": denied}))  # e.g. a file quoting that text

    def test_the_reply_names_plan_mode_only_when_it_is_the_cause(self):
        self.assertEqual(server._refused_reply(False, True), "")
        self.assertIn("plan mode", server._refused_reply(True, True))
        self.assertNotIn("plan mode", server._refused_reply(True, False))


class ClaudePlan(unittest.TestCase):
    """Claude Code's plan mode ends only through ExitPlanMode, which Orion does not offer: the run looped."""
    def test_a_read_only_run_can_finish(self):
        for args in (("turbo", True), ("plan", False)):
            self.assertEqual(claude_agent_engine._permission_mode(*args), "default", args)
        self.assertEqual(claude_agent_engine._permission_mode("turbo", False), "bypassPermissions")

    def test_changes_are_still_refused(self):
        def verdict(tool, **run):
            deps = {"permission_check": lambda *a: server._claude_permission(*a, cid="plan-test"), "auto_approve": True, "cid": "plan-test", **run}
            with mock.patch.dict(claude_agent_engine._DEPS, deps, clear=True):
                return asyncio.run(claude_agent_engine._can_use_tool("mcp__orion__" + tool, {"path": "x.txt", "command": "echo hi"}, None)).behavior
        for run in ({"read_only": True, "perm_mode": "turbo"}, {"read_only": False, "perm_mode": "plan"}):
            for tool in ("write_file", "edit_file", "run_command", "delete_path"):
                self.assertEqual(verdict(tool, **run), "deny", (tool, run))
            self.assertEqual(verdict("read_file", **run), "allow", run)


if __name__ == "__main__":
    unittest.main()
