"""Orion Router inside /api/chat, with the agent run replaced."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import claude_agent_engine as engine
import orion_router
import server

FREE, GEM = "made/small:free", "gemini-direct/big"
OFFERED = [{"id": i, "name": n, "group": g, "note": ""} for i, n, g in
           (("", "Automatic", ""), (FREE, "Small", "Free"), (GEM, "Big", "Gemini"), ("local:a", "A", "Local"), ("local:b", "B", "Local"), ("gemini-4-hydrogen-high", "Hydrogen", "Antigravity"))]
PICKED = {"lead": FREE, "partner": GEM}
FAIL, PASS = [("done", {"ok": False})], [("delta", {"text": "ok"}), ("done", {"ok": True})]


class Routed(unittest.TestCase):
    def chat(self, level="moderate", runs=(PASS,), body=None, ready=True, during=None):
        """(events, [(message, orchestra, orchestrate)], log rows)"""
        calls = []

        def fake(cid, message, model, preset, emit, **kw):
            calls.append((message, kw["deps"]["orchestra"], kw["deps"]["orchestrate"]))
            for event in runs[min(len(calls), len(runs)) - 1]:
                emit(*event)
            if during:
                during(cid)

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d, \
                mock.patch.object(server, "DB_PATH", Path(d) / "t.db"), \
                mock.patch.object(server, "_agent_sdk_ready", lambda: ready), \
                mock.patch.object(server, "_ensure_anthropic_bridge", lambda: True), \
                mock.patch.object(server, "_bridge_runs_local_models", lambda: True), \
                mock.patch.object(server, "_ensure_local_model", lambda m: None), \
                mock.patch.object(server, "_orchestra_models", lambda: {"lead": OFFERED, "partner": OFFERED}), \
                mock.patch.object(server, "auto_compact", lambda *a: None), \
                mock.patch.object(orion_router, "LOG", Path(d) / "log.jsonl"), \
                mock.patch.object(orion_router, "open_step", lambda f: ""), \
                mock.patch.object(orion_router, "decide", lambda *a, **k: orion_router.Decision(level, ("why",), "coder")), \
                mock.patch.object(engine, "run_claude_agent_sdk_agent", fake):
            server.init_db()
            h = server.Handler.__new__(server.Handler)
            h.wfile, h.headers = io.BytesIO(), {}
            h.send_response = h.send_header = h.end_headers = lambda *a: None
            h.handle_chat({"message": "fix it", "model": "orion-router", "engine": "auto", "orchestra": PICKED, **(body or {})})
            frames = [f.split("\ndata: ", 1) for f in h.wfile.getvalue().decode().split("\n\n") if "\ndata: " in f]
            log = Path(d) / "log.jsonl"
            rows = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
        return [(k.removeprefix("event: "), json.loads(v)) for k, v in frames], calls, rows

    def test_the_entry_is_offered(self):
        row = [m for m in server.list_models() if m["id"] == "orion-router"]
        self.assertEqual([(m["name"], m["usable"]) for m in row], [("Orion Router", True)])

    def test_orions_own_models_answer_without_an_agent_run(self):
        self.assertLessEqual({"orion-alpha", "orion-coder"}, {m["id"] for m in server.list_models()})
        for reader in ("orion-alpha", "orion-coder"):
            with mock.patch.object(orion_router, "reading", lambda b, m: f"{b} read {m}"):
                events, calls, _ = self.chat(body={"model": reader})
            self.assertEqual((calls, dict(events)["delta"]["text"]), ([], f"{reader} read fix it"))
            self.assertTrue(dict(events)["done"]["ok"])

    def test_moderate_runs_on_the_moderate_model(self):
        events, calls, rows = self.chat()
        self.assertEqual(calls, [("fix it", {"lead": FREE, "partner": FREE, "ask": ""}, False)])
        self.assertEqual([d["text"] for k, d in events if k == "router"], ["Moderate · Small · why"])
        self.assertEqual((rows[0]["outcome"], rows[0]["level"], rows[0]["moved_up"]), ("passed", "moderate", False))

    def test_advanced_leads_with_the_moderate_partner(self):
        self.assertEqual(self.chat("advanced")[1][0][1:], ({"lead": GEM, "partner": FREE, "ask": ""}, True))

    def test_a_failure_moves_up_once(self):
        events, calls, rows = self.chat(runs=(FAIL,))
        self.assertEqual([c[1]["lead"] for c in calls], [FREE, GEM])
        self.assertIn("did not pass", calls[1][0])
        self.assertIn("fix it", calls[1][0])
        self.assertEqual([k for k, _ in events].count("done"), 1)
        self.assertEqual((rows[0]["level"], rows[0]["moved_up"]), ("advanced", True))
        self.assertTrue(rows[0]["outcome"].startswith("failed"))

    def test_a_failure_then_a_pass_shows_only_the_pass(self):
        events, calls, rows = self.chat(runs=([("error", {"message": "boom"}), *FAIL], PASS))
        self.assertEqual((len(calls), rows[0]["outcome"]), (2, "passed"))
        self.assertNotIn("error", [k for k, _ in events])
        self.assertTrue(dict(events)["done"]["ok"])

    def test_a_run_going_in_circles_moves_up_with_a_fresh_start(self):
        seen = []

        def circles(cid):
            if not seen:
                server.run_get(cid)["stuck"] = "going in circles"
                server._cancel[cid] = True
            seen.append(server._cancel.get(cid))
        _, calls, rows = self.chat(runs=([("stopped", {})], PASS), during=circles)
        self.assertEqual((len(calls), seen[1], rows[0]["outcome"]), (2, False, "passed"))

    def test_stop_is_not_retried(self):
        _, calls, rows = self.chat(runs=([("stopped", {}), *FAIL],))
        self.assertEqual((len(calls), rows[0]["outcome"]), (1, "stopped"))

    def test_one_model_is_not_retried(self):
        events, calls, _ = self.chat(runs=(FAIL,), body={"orchestra": {"lead": "", "partner": ""}})
        self.assertEqual(len(calls), 1)
        self.assertIn("Not passed", "".join(d["text"] for k, d in events if k == "delta"))
        self.assertEqual([k for k, _ in events if k in ("delta", "done")][-1], "done")

    def test_plan_mode_is_not_retried(self):
        self.assertEqual(len(self.chat(runs=(FAIL,), body={"read_only": True})[1]), 1)

    def test_sdk_not_ready_says_so(self):
        events, calls, _ = self.chat(ready=False)
        self.assertEqual(calls, [])
        self.assertIn("Orion Router", dict(events)["error"]["message"])

    def test_unknown_choice_becomes_automatic(self):
        events, calls, _ = self.chat(body={"orchestra": {"lead": "made-up", "partner": GEM}})
        self.assertIn("made-up", dict(events)["model_fallback"]["reason"])
        self.assertEqual(calls[0][1]["lead"], "")

    def test_two_local_models_never_share_a_turn(self):
        calls = self.chat("advanced", body={"orchestra": {"lead": "local:a", "partner": "local:b"}})[1]
        self.assertEqual(calls[0][1], {"lead": "local:b", "partner": "local:b", "ask": ""})

    def app(self, **kw):
        """A turn whose Advanced model runs on the Orion CLI: (events, agent calls, log, what the CLI was asked)"""
        asked = []

        class Exact:
            def discover_binary(self):
                return "cli"

            def stream_turn(self, cid, ask, **more):
                asked.append((ask, more["model"]))
                yield {"type": "done", "response": "made", "ok": True}

        with mock.patch.object(server, "get_exact_engine", lambda: Exact()), mock.patch.object(server, "_wants_approvals", lambda *a: False), \
                mock.patch.object(server, "_is_model_usable", lambda m: True):
            return *self.chat(body={"orchestra": {"lead": FREE, "partner": "gemini-4-hydrogen-high"}}, **kw), asked

    def test_an_advanced_cli_model_runs_on_the_cli(self):
        events, calls, rows, asked = self.app(level="advanced")
        self.assertEqual((calls, [m for _, m in asked]), ([], ["gemini-4-hydrogen-high"]))
        self.assertEqual((rows[0]["model"], rows[0]["outcome"], rows[0]["moved_up"]), ("Hydrogen", "passed", False))

    def test_a_failure_moves_up_to_the_cli(self):
        events, calls, rows, asked = self.app(runs=(FAIL,))
        self.assertEqual((len(calls), len(asked)), (1, 1))
        self.assertIn("did not pass", asked[0][0])
        self.assertEqual([k for k, _ in events].count("done"), 1)
        self.assertEqual((rows[0]["message"], rows[0]["level"], rows[0]["moved_up"]), ("fix it", "advanced", True))


if __name__ == "__main__":
    unittest.main()
