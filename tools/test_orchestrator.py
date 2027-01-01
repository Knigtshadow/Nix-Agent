"""The Orchestrator pick runs the local agent as a lead that delegates to subagents."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import claude_agent_engine as engine  # noqa: E402
import server  # noqa: E402


class OrchestratorTest(unittest.TestCase):
    def test_the_pick_runs_the_local_agent_in_lead_mode(self):
        self.assertEqual(server._split_orchestrator("orion-orchestrator"), (server.CLAUDE_AGENT_SDK_PUBLIC_MODEL, True))
        self.assertEqual(server._split_orchestrator("gemini-cli/gemini-2.5-pro"), ("gemini-cli/gemini-2.5-pro", False))
        self.assertEqual(server._chat_engine("auto", "orion-orchestrator"), "claude_agent_sdk")

    def test_the_model_list_offers_it(self):
        entry = server._orchestrator_model_entry()
        self.assertEqual((entry["id"], entry["name"], entry["usable"]), ("orion-orchestrator", "Orchestrator", True))

    def _system_prompt(self, orchestrate):
        seen = []

        async def fake_run(*args):
            seen.append(args[-1])

        with mock.patch.object(engine, "_run_async", fake_run), mock.patch.object(engine, "_compile_memory_prefix", return_value=""):
            engine.run_claude_agent_sdk_agent("t", "build a site", "claude-agent-sdk-local", "turbo", lambda *a: None,
                                              deps={"system_prompt": "BASE", "orchestrate": orchestrate, "workspace": "."})
        return seen[0]

    def test_only_the_lead_is_told_to_delegate(self):
        self.assertIn("[Orchestrator mode]", self._system_prompt(True))
        self.assertNotIn("[Orchestrator mode]", self._system_prompt(False))


FREE, PAID, GEM, AGY = "up/solar:free", "anthropic/claude-opus", "gemini-direct/gemini-4-neon", "gemini-4-neon-high"
MODELS = [{"id": FREE, "name": "Solar", "provider_group": "nous", "role": "Free"},
          {"id": PAID, "name": "Paid", "provider_group": "nous"},
          {"id": GEM, "name": "Gemini API", "provider_group": "gemini"},
          {"id": "gemini-cli/x", "name": "CLI", "provider_group": "gemini"},
          {"id": AGY, "name": "Neon", "provider_group": "antigravity"},
          {"id": "local:one", "name": "One", "provider_group": "local"},
          {"id": "local:two", "name": "Two", "provider_group": "local"}]


class TwoModels(unittest.TestCase):
    def setUp(self):
        for name, value in (("list_models", lambda: MODELS), ("_is_model_usable", lambda m: True),
                            ("_is_antigravity_choice", lambda m: m == AGY)):
            patch = mock.patch.object(server, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_only_models_the_loop_can_run_are_offered(self):
        offered = server._orchestra_models()
        self.assertEqual([m["id"] for m in offered["lead"]], ["", FREE, GEM, "local:one", "local:two"])
        self.assertEqual({m["id"] for m in offered["partner"]} - {m["id"] for m in offered["lead"]}, {AGY})
        self.assertEqual({m["group"] for m in offered["partner"]}, {"", "Free", "Gemini", "Local", "Antigravity"})

    def test_an_unlisted_model_falls_back_and_says_so(self):
        for bad in (PAID, AGY, "openai/gpt", 7):
            picks, names, notes = server._pick_orchestra({"lead": bad, "partner": FREE})
            self.assertEqual((picks["lead"], names["lead"], len(notes)), ("", "Automatic", 1))
            self.assertEqual(picks["partner"], FREE)

    def test_antigravity_partner_is_asked_not_run(self):
        picks, names, notes = server._pick_orchestra({"lead": GEM, "partner": AGY})
        self.assertEqual(picks, {"lead": GEM, "partner": GEM, "ask": AGY})
        self.assertEqual((names["partner"], notes), ("Neon", []))

    def test_one_local_model_at_a_time(self):
        picks, _, notes = server._pick_orchestra({"lead": "local:one", "partner": "local:two"})
        self.assertEqual((picks["partner"], len(notes)), ("local:one", 1))

    def _run(self, orchestra, model="claude-agent-sdk-local"):
        seen = {}

        async def fake_run(*args):
            tools = {}
            with mock.patch.object(engine, "_local_tool", lambda name, desc, schema, fn: tools.setdefault(name, fn)):
                engine._build_helper_tools("t")
            seen.update(lead=engine._cli_model(), subagents={a.model for a in engine._build_agents().values()},
                        tools=tools, prompt=args[-1])
            if "ask_partner" in tools:
                import helpers
                with mock.patch.object(helpers, "ask_antigravity", lambda *a: seen.update(asked=a)):
                    tools["ask_partner"]({"prompt": "why?"})

        with mock.patch.object(engine, "_run_async", fake_run), mock.patch.object(engine, "_compile_memory_prefix", return_value=""):
            engine.run_claude_agent_sdk_agent("t", "build a site", model, "turbo", lambda *a: None,
                                              deps={"system_prompt": "BASE", "orchestrate": True, "workspace": ".", "orchestra": orchestra})
        return seen

    def test_lead_and_partner_reach_the_loop_and_the_subagents(self):
        seen = self._run({"lead": GEM, "partner": FREE, "ask": ""})
        self.assertEqual((seen["lead"], seen["subagents"]), (GEM, {FREE}))
        self.assertNotIn("ask_partner", seen["tools"])
        seen = self._run({"lead": GEM, "partner": "", "ask": ""})   # an automatic partner is the free model, not the lead's
        self.assertEqual(seen["subagents"], {"claude-sonnet-5"})

    def test_the_antigravity_partner_gets_its_own_tool(self):
        seen = self._run({"lead": "", "partner": "", "ask": AGY})
        self.assertEqual((seen["asked"][0], seen["asked"][-1]), ("why?", AGY))
        self.assertIn(AGY, seen["prompt"])

    def test_without_a_pick_nothing_changes(self):
        for empty in ({}, None):
            seen = self._run(empty)
            self.assertEqual((seen["lead"], seen["subagents"]), ("claude-sonnet-5", {"claude-sonnet-5"}))
            self.assertNotIn("ask_partner", seen["tools"])
        self.assertEqual(self._run(None, "local:one")["subagents"], {"local:one"})

    def _chat(self, body, ensure=lambda m: None):
        """One /api/chat request with the agent run replaced; returns (events, deps the agent got)."""
        import io
        import tempfile
        got = {}
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d, \
                mock.patch.object(server, "DB_PATH", Path(d) / "t.db"), \
                mock.patch.object(server, "_agent_sdk_ready", lambda: True), \
                mock.patch.object(server, "_ensure_anthropic_bridge", lambda: True), \
                mock.patch.object(server, "_ensure_local_model", ensure), \
                mock.patch.object(server, "auto_compact", lambda *a: None), \
                mock.patch.object(engine, "run_claude_agent_sdk_agent", lambda *a, **k: got.update(k["deps"], live=k["deps"]["run_live"]())):
            server.init_db()
            handler = server.Handler.__new__(server.Handler)
            handler.wfile, handler.headers = io.BytesIO(), {}
            handler.send_response = handler.send_header = handler.end_headers = lambda *a: None
            handler.handle_chat({"message": "hello", "model": "orion-orchestrator", "engine": "auto", **body})
            text = handler.wfile.getvalue().decode()
        import json
        frames = [f.split("\ndata: ", 1) for f in text.split("\n\n") if "\ndata: " in f]
        return [(kind.removeprefix("event: "), json.loads(data)) for kind, data in frames], got

    def test_the_chat_names_both_models_and_hands_them_over(self):
        events, got = self._chat({"orchestra": {"lead": GEM, "partner": PAID}})
        self.assertEqual(dict(events)["start"]["orchestra"], {"lead": "Gemini API", "partner": "Automatic"})
        self.assertIn("not available as partner", dict(events)["model_fallback"]["reason"])
        self.assertEqual((got["orchestra"], got["live"]), ({"lead": GEM, "partner": "", "ask": ""}, True))
        events, got = self._chat({})
        self.assertNotIn("orchestra", dict(events)["start"])
        self.assertEqual(got["orchestra"], {})

    def test_a_local_model_is_loaded_first_and_never_swapped_for_an_online_one(self):
        loaded = []
        self._chat({"orchestra": {"lead": "", "partner": "local:one"}}, loaded.append)
        self.assertEqual(loaded, ["local:one"])
        events, got = self._chat({"orchestra": {"lead": "local:one"}}, mock.Mock(side_effect=RuntimeError("no memory")))
        self.assertEqual((dict(events)["error"]["message"], got), ("no memory", {}))

    def test_asking_the_partner_needs_the_same_permission_as_asking_antigravity(self):
        import asyncio
        asked = []
        with mock.patch.dict(engine._DEPS, {"permission_check": lambda *a: asked.append(a[3]) or ("deny", "no"), "cid": "t"}):
            asyncio.run(engine._can_use_tool("mcp__orion__ask_partner", {"prompt": "x"}, None))
        self.assertEqual(asked, ["ask_antigravity"])

    def test_the_helper_command_uses_the_chosen_model(self):
        import helpers
        self.assertIn(AGY, helpers.antigravity_command("agy", "hi", AGY))
        self.assertIn(helpers.ANTIGRAVITY_MODEL, helpers.antigravity_command("agy", "hi"))
        self.assertIn("plan", helpers.antigravity_command("agy", "hi", AGY))


if __name__ == "__main__":
    unittest.main()
