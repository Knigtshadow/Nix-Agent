"""Antigravity models use Antigravity's agent; everything else stays on the local agent."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import server  # noqa: E402


class RoutingTests(unittest.TestCase):
    def test_local_and_free_models_are_not_antigravity(self):
        for model in ("claude-agent-sdk-local", "upstage/solar-mini-4-5:free", "local:qwen", ""):
            self.assertFalse(server._is_antigravity_choice(model), model)

    def test_antigravity_model_is_recognised_when_cli_installed(self):
        exact = server.get_exact_engine()
        if not exact.discover_binary():
            self.skipTest("Antigravity CLI not installed")
        self.assertTrue(server._is_antigravity_choice("gemini-4-neon-medium"))
        self.assertTrue(server.nix_cli.find_nix_cli_binary())

    def test_gemini_picks_go_to_gemini(self):
        self.assertEqual(server._chat_engine("auto", "gemini-desktop/gemini-app"), "gemini_desktop")
        self.assertEqual(server._chat_engine("auto", "gemini-cli/gemini-2.5-pro"), "gemini_cli")

    def test_other_picks_stay_on_the_local_agent(self):
        for model in ("upstage/solar-mini-4-5:free", "claude-agent-sdk-local"):
            self.assertEqual(server._chat_engine("auto", model), "claude_agent_sdk", model)

    def test_gemini_cli_only_auto_approves_tools_when_asked(self):
        gcli = server.gcli_brain
        for approve in (True, False):
            with mock.patch.object(gcli, "find_gemini_cli", return_value=["gemini"]), \
                    mock.patch.object(gcli.subprocess, "Popen", side_effect=OSError("stop")) as popen:
                gcli.stream_with_gemini_cli("hi", model="gemini-cli/gemini-2.5-pro", approve_all=approve)
            self.assertEqual("--yolo" in popen.call_args[0][0], approve)

    def test_gemini_cli_that_is_not_signed_in_is_reported_not_started(self):
        with mock.patch.object(server.gcli_brain, "gemini_cli_status", return_value={"oauth_authenticated": False}):
            self.assertIn("sign", server._gemini_cli_blocker().lower())
        with mock.patch.object(server.gcli_brain, "gemini_cli_status", return_value={"oauth_authenticated": True}):
            self.assertEqual(server._gemini_cli_blocker(), "")

    def test_desktop_chat_returns_the_task_answer(self):
        with mock.patch.object(server.helpers, "gemini_reply", return_value="ANSWER") as ask:
            ok, reply, error, _stats = server._gemini_desktop_chat("question")
        self.assertEqual((ok, reply, error), (True, "ANSWER", ""))
        self.assertEqual(ask.call_args[0][0], "question")
        with mock.patch.object(server.helpers, "gemini_reply", side_effect=RuntimeError("no window")):
            ok, _reply, error, _stats = server._gemini_desktop_chat("question")
        self.assertFalse(ok)
        self.assertIn("no window", error)


if __name__ == "__main__":
    unittest.main()
