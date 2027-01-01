"""Unit tests for Orion P0 security fixes, CoALA Memory Bank, and Claude Agent SDK helpers."""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent import cognitive_core as cc
from agent.memory_fts import UnifiedCoalaMemory, sanitize_fts_query
from tools import claude_agent_engine as cae


class TestPolicyGate(unittest.TestCase):
    def setUp(self) -> None:
        self._prev = cc.get_autonomy_level()["id"]

    def tearDown(self) -> None:
        cc.set_autonomy_level(self._prev)

    def test_l4_and_l2_require_approval_for_mutations(self) -> None:
        for level in ("L2", "L4"):
            cc.set_autonomy_level(level)
            self.assertEqual(cc.evaluate_policy_gate("c1", "write_file", {"path": "a.py"}, "review")[0], "ask")
            self.assertEqual(cc.evaluate_policy_gate("c1", "run_command", {"command": "echo hi"}, "review")[0], "ask")
            self.assertEqual(cc.evaluate_policy_gate("c1", "read_file", {"path": "a.py"}, "review")[0], "allow")
            self.assertEqual(cc.evaluate_policy_gate("c1", "memory_recall", {"query": "x"}, "review")[0], "allow")

    def test_l3_allows_write_but_asks_shell(self) -> None:
        cc.set_autonomy_level("L3")
        self.assertEqual(cc.evaluate_policy_gate("c1", "write_file", {"path": "a.py"}, "review")[0], "allow")
        self.assertEqual(cc.evaluate_policy_gate("c1", "run_command", {"command": "echo hi"}, "review")[0], "ask")

    def test_l1_gates_non_read_only(self) -> None:
        cc.set_autonomy_level("L1")
        self.assertEqual(cc.evaluate_policy_gate("c1", "read_file", {"path": "a.py"}, "review")[0], "allow")
        self.assertEqual(cc.evaluate_policy_gate("c1", "write_file", {"path": "a.py"}, "review")[0], "ask")
        self.assertEqual(cc.evaluate_policy_gate("c1", "memory_store", {"key": "k", "content": "v"}, "review")[0], "ask")


class TestPlanReminder(unittest.TestCase):
    def test_a_task_list_nobody_ticks_is_brought_up(self) -> None:
        steps = ["Study the brand", "Write the story"]
        self.addCleanup(cae._PLANS.pop, "c_plan", None)
        self.assertEqual(cae._plan_reminder("c_none"), "")
        for plan, wanted in (({"steps": steps, "status": "active"}, "step 1 of 2, 'Study the brand'"), ({"steps": steps, "status": "active", "done": 1}, "step 2 of 2"),
                             ({"steps": steps, "status": "completed"}, "")):
            cae._PLANS["c_plan"] = dict(plan)
            said = [cae._plan_reminder("c_plan") for _ in range(cae.PLAN_QUIET)]
            self.assertEqual("".join(said[:-1]), "")
            self.assertIn(wanted, said[-1])
            self.assertEqual(bool(said[-1]), bool(wanted))

    def test_a_long_job_that_uses_all_its_steps_says_what_is_left(self) -> None:
        import claude_agent_sdk

        class ResultMessage:
            subtype, is_error, result, num_turns, usage, total_cost_usd, errors = "error_max_turns", True, None, 80, {}, 0, ["Reached maximum number of turns (80)"]

        async def turns(**kw):
            yield ResultMessage()
        seen, saved = [], []
        self.addCleanup(cae._PLANS.pop, "c_long", None)
        cae._PLANS["c_long"] = {"steps": ["Story", "Pictures", "Sound"], "status": "active", "done": 1}
        deps = {"cid": "c_long", "workspace": Path(tempfile.gettempdir()), "add_message": lambda *a, **k: saved.append(a)}
        with mock.patch.dict(cae._DEPS, deps), mock.patch.object(claude_agent_sdk, "query", turns), mock.patch.object(cae, "_mcp_servers", lambda *a: {}), \
                mock.patch.object(cae, "_build_tools", lambda cid: []):
            asyncio.run(cae._run_async("c_long", "go", lambda kind, data: seen.append((kind, data)), False, "High", 80, None, "x"))
        self.assertNotIn("error", [kind for kind, _ in seen])   # an error would only offer Retry, from the start
        self.assertTrue(dict(seen)["done"]["ok"])
        for part in ("all its 80 steps", "1 of 3", "Pictures; Sound", "continue"):
            self.assertIn(part, dict(seen)["delta"]["text"])
        self.assertIn("Pictures; Sound", saved[-1][2])

    def test_what_the_user_writes_during_a_run_reaches_the_next_step_once(self) -> None:
        self.addCleanup(cae.not_read, "c_now")
        runs = lambda: asyncio.run(cae._tool("read_file", "x", {}, "c_now").handler({"path": "a"}))["content"][0]["text"]
        with mock.patch.dict(cae._DEPS, {"execute_tool": lambda name, args, cid: "file text"}):
            self.assertEqual(runs(), "file text")
            self.assertTrue(cae.say_now("c_now", "the floor must be black"))
            self.assertTrue(cae.say_now("c_other", "not for this chat"))
            self.addCleanup(cae.not_read, "c_other")
            said = runs()
            self.assertTrue(said.startswith("file text"))
            self.assertRegex(said, r"from them, not from the tool.*\n.*floor must be black")
            self.assertNotIn("not for this chat", said)
            self.assertEqual(runs(), "file text")
        self.assertFalse(cae.say_now("c_now", "  "))
        self.assertTrue(all(cae.say_now("c_now", "x") for _ in range(5)))
        self.assertFalse(cae.say_now("c_now", "a sixth"))
        self.assertEqual(len(cae.not_read("c_now")), 5)   # the next turn gets what was not read
        self.assertEqual(cae.not_read("c_now"), [])

    def test_shell_note_asks_for_quoted_paths(self) -> None:
        if os.name == "nt":
            self.assertIn("double quotes", cae._SHELL_NOTE)


class TestCoalaMemoryFts(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test_coala.db"
        self.mem = UnifiedCoalaMemory(self.db_path)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_sanitize_filters_stopwords_and_supports_modes(self) -> None:
        q_and = sanitize_fts_query("how do we fix the memory bank?", mode="and")
        q_or = sanitize_fts_query("how do we fix the memory bank?", mode="or")
        self.assertIn("AND", q_and)
        self.assertIn("OR", q_or)
        self.assertNotIn('"the"', q_and)
        self.assertNotIn('"how"', q_and)

    def test_hybrid_recall_and_invalidation(self) -> None:
        self.mem.upsert(tier="semantic", key="arch/port", content="Default server port is 127.0.0.1:8082", confidence=0.95)
        self.mem.upsert(tier="procedural", key="fix/sqlite", content="Use WAL once at init and close connections", confidence=0.9)
        hits = self.mem.search("default server port")
        self.assertGreaterEqual(len(hits), 1)
        self.assertEqual(hits[0]["key"], "arch/port")

        inv = self.mem.invalidate(key="arch/port", tier="semantic")
        self.assertGreaterEqual(inv, 1)
        after = self.mem.search("default server port")
        self.assertTrue(all(h["key"] != "arch/port" for h in after))

    def test_compile_cache_stable_blocks(self) -> None:
        self.mem.upsert(tier="semantic", key="agent/primary", content="Claude Agent SDK is the sole background agent", confidence=0.95)
        out = self.mem.compile_cache_stable_blocks(query="Claude Agent SDK", max_chars=2000)
        self.assertIn("static_prefix", out["layer1_static"])
        self.assertIn("Claude Agent SDK", out["combined"])


class TestClaudeAgentHelpers(unittest.TestCase):
    def test_build_safe_env_scrubs_secrets(self) -> None:
        os.environ["OPENAI_API_KEY"] = "sk-secret-test-value"
        try:
            env = cae._build_safe_env()
            self.assertNotIn("OPENAI_API_KEY", env)
            self.assertEqual(env.get("PYTHONUTF8"), "1")
            self.assertEqual(env.get("ANTHROPIC_API_KEY"), "orion")
        finally:
            os.environ.pop("OPENAI_API_KEY", None)

    def test_format_tool_error_includes_hints(self) -> None:
        msg = cae._format_tool_error("read_file", FileNotFoundError("File not found"))
        self.assertIn("glob_files", msg)
        msg2 = cae._format_tool_error("edit_file", ValueError("old_text did not match"))
        self.assertIn("read_file", msg2)

    def test_resolve_workspace_path_blocks_escape(self) -> None:
        with tempfile.TemporaryDirectory() as ws:
            cae.configure({"workspace": ws})
            inside = cae._resolve_workspace_path("sub/file.py")
            self.assertTrue(str(inside).startswith(str(Path(ws).resolve())))
            with self.assertRaises(PermissionError):
                cae._resolve_workspace_path("../../outside.txt")


class TestAuthDpapiStorage(unittest.TestCase):
    def test_oauth_store_encrypts_tokens_on_windows_and_roundtrips(self) -> None:
        from orion_mcp.auth import OAuthCredentialStore

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "auth.json"
            store = OAuthCredentialStore(p)
            store.save({"access_token": "tok_abc_123", "refresh_token": "ref_xyz_789", "email": "u@example.com"})
            raw_text = p.read_text(encoding="utf-8")
            if os.name == "nt":
                self.assertNotIn("tok_abc_123", raw_text)
                self.assertNotIn("ref_xyz_789", raw_text)
                self.assertIn("dpapi:", raw_text)
            loaded = store.load()
            self.assertEqual(loaded["access_token"], "tok_abc_123")
            self.assertEqual(loaded["refresh_token"], "ref_xyz_789")
            self.assertEqual(loaded["email"], "u@example.com")


class TestClaudeOnlyBackgroundRouting(unittest.TestCase):
    def test_server_routes_background_purely_to_claude_agent_sdk(self) -> None:
        if str(ROOT / "tools") not in sys.path:
            sys.path.insert(0, str(ROOT / "tools"))
        import server as srv

        self.assertEqual(srv.DEFAULT_ENGINE, "claude_agent_sdk")
        self.assertTrue(srv.CLAUDE_ONLY_AGENT)
        self.assertTrue(callable(getattr(srv, "_run_claude_agent_sdk_background", None)))

        captured: dict = {}
        orig_bg = srv._run_claude_agent_sdk_background
        orig_create = srv.create_conversation
        orig_add = srv.add_message
        try:
            srv.create_conversation = lambda title, model, preset, engine="auto": "cid_test_bg"
            srv.add_message = lambda cid, role, content: None

            def _fake_bg(**kwargs):
                captured.update(kwargs)
                return {"ok": True, "stopped": False, "error": "", "response": "done"}

            srv._run_claude_agent_sdk_background = _fake_bg
            res = srv._run_heavy_job(
                tid="t1",
                title="BgCheck",
                goal="Verify pure routing",
                workspace_dir="",
                model="gemini-4-neon",
                effort="High",
                engine="gemini_cli",
                on_event=lambda k, d: None,
                is_cancelled=lambda: False,
            )
            self.assertTrue(res["ok"])
            self.assertEqual(captured.get("cid"), "cid_test_bg")
            self.assertIn("Verify pure routing", captured.get("prompt", ""))
        finally:
            srv._run_claude_agent_sdk_background = orig_bg
            srv.create_conversation = orig_create
            srv.add_message = orig_add


if __name__ == "__main__":
    unittest.main(verbosity=2)
