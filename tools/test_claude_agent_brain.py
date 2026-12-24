"""Unit tests for Nix-Agent-2 P0 security fixes, CoALA Memory Bank, and Claude Agent SDK helpers."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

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
            self.assertEqual(env.get("ANTHROPIC_API_KEY"), "nix-agent")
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
        from nix_mcp.auth import OAuthCredentialStore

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
