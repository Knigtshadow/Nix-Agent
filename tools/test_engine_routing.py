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
        self.assertTrue(server.orion_cli.find_orion_cli_binary())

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

    def _desktop(self, events):
        sent = []
        with mock.patch.object(server.gemini_app_driver, "stream_reply", return_value=iter(events)) as ask, \
                mock.patch.object(server, "_gemini_chats", return_value={}):
            result = server._gemini_desktop_chat("question", "", "gemini-desktop/helium", "low",
                                                 lambda kind, data: sent.append((kind, data)))
        return result, sent, ask

    def test_desktop_chat_streams_the_reply_with_the_picked_model_and_level(self):
        (ok, reply, error, _stats), sent, ask = self._desktop([
            {"type": "status", "text": "Gemini Helium Low is thinking"},
            {"type": "delta", "text": "AN"}, {"type": "delta", "text": "SWER"},
            {"type": "done", "text": "ANSWER", "chat_url": ""},
        ])
        self.assertEqual((ok, reply, error), (True, "ANSWER", ""))
        self.assertEqual([k for k, _ in sent], ["status", "delta", "delta"])
        self.assertEqual((ask.call_args.kwargs["mode"], ask.call_args.kwargs["level"]), ("Helium", "Low"))

    def test_desktop_chat_reports_why_gemini_failed(self):
        (ok, _reply, error, _stats), _sent, _ask = self._desktop([{"type": "error", "text": "no window"}])
        self.assertFalse(ok)
        self.assertIn("no window", error)


class GeminiSurfaceTests(unittest.TestCase):
    def test_work_gets_a_task_and_questions_a_chat(self):
        self.assertEqual(server._gemini_surface("hello", None, False), ("chat", ""))
        self.assertEqual(server._gemini_surface("make a reel", None, False), ("task", ""))
        self.assertEqual(server._gemini_surface("make a reel", None, True), ("chat", ""))

    def test_follow_ups_stay_in_the_task(self):
        saved = {"url": "u", "surface": "task"}
        self.assertEqual(server._gemini_surface("what did you change?", saved, False), ("task", "u"))

    def test_work_after_a_chat_opens_a_task(self):
        self.assertEqual(server._gemini_surface("now build it as a web page", "u", False), ("task", ""))


if __name__ == "__main__":
    unittest.main()
