"""Swarm workers need a real model, and the agent must be able to wait for them."""
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

import claude_agent_engine as engine  # noqa: E402
import server  # noqa: E402
from agent import swarm_engine  # noqa: E402


class SwarmWorkers(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.swarms = swarm_engine.SwarmEngine(Path(self.dir.name))

    def _tools(self, runner):
        made = {}
        with mock.patch.dict(engine._DEPS, {"swarm_runner": runner, "workspace": self.dir.name, "read_only": False}), \
                mock.patch.object(engine, "_local_tool", lambda name, desc, schema, fn: made.setdefault(name, (desc, fn))):
            engine._build_swarm_tools("chat1")
        return made

    def _start(self, runner):
        tools = self._tools(runner)
        with mock.patch.dict(engine._DEPS, {"workspace": self.dir.name}):
            tools["swarm_start"][1]({"title": "t", "workers": [{"name": "a", "brief": "look"}]})
        return tools, self.swarms.list_swarms()[0]["id"]

    def test_a_worker_without_a_model_gets_the_free_one(self):
        used = []
        with mock.patch.object(swarm_engine, "get_swarm_engine", lambda: self.swarms), \
                mock.patch.object(server, "get_swarm_engine", lambda: self.swarms), \
                mock.patch.object(server, "DEFAULT_MODEL", ""), \
                mock.patch.object(server, "_free_worker_model", lambda: "some/model:free"), \
                mock.patch.object(server, "_is_model_usable", lambda m: bool(m)), \
                mock.patch.object(server, "run_subagent", lambda n, b, model, *a, **k: used.append(model) or "found it"):
            tools, sid = self._start(server._make_swarm_worker_runner())
            board = json.loads(tools["swarm_board"][1]({"swarm_id": sid}))
        self.assertEqual(used, ["some/model:free"])
        self.assertIn("[done] found it", board["reports"][-1]["text"])

    def test_reading_the_board_waits_for_the_workers(self):
        def slow(job):
            time.sleep(0.6)
            self.swarms.post_message(job["swarm_id"], job["name"], "finished")

        with mock.patch.object(swarm_engine, "get_swarm_engine", lambda: self.swarms):
            tools, sid = self._start(slow)
            board = json.loads(tools["swarm_board"][1]({"swarm_id": sid}))
        self.assertEqual(board["reports"][-1]["text"], "finished")
        self.assertEqual(board["still_working"], [])

    def test_a_worker_that_has_not_started_still_counts(self):
        with mock.patch.object(swarm_engine, "get_swarm_engine", lambda: self.swarms):
            tools = self._tools(lambda job: None)
            sid = self.swarms.create_swarm(title="t", cid="chat1", workspace=self.dir.name)["id"]
            self.swarms.add_worker(sid, "late", "look", runner=None)
            with mock.patch.object(engine.time, "monotonic", side_effect=[0, 61, 62, 63]):
                board = json.loads(tools["swarm_board"][1]({"swarm_id": sid}))
        self.assertEqual([w["name"] for w in board["still_working"]], ["late"])

    def test_the_agent_and_the_server_share_one_engine(self):
        self.assertIs(server.get_swarm_engine, swarm_engine.get_swarm_engine)
        source = Path(engine.__file__).read_text(encoding="utf-8")
        self.assertNotIn("from swarm_engine import", source)

    def test_a_failed_worker_is_not_called_done(self):
        with mock.patch.object(swarm_engine, "get_swarm_engine", lambda: self.swarms), \
                mock.patch.object(server, "get_swarm_engine", lambda: self.swarms), \
                mock.patch.object(server, "_is_model_usable", lambda m: True), \
                mock.patch.object(server, "run_subagent", lambda *a, **k: "[a \u00b7 researcher] subagent error: upstream HTTP 404"):
            tools, sid = self._start(server._make_swarm_worker_runner("m"))
            board = json.loads(tools["swarm_board"][1]({"swarm_id": sid}))
        self.assertIn("[failed]", board["reports"][-1]["text"])

    def test_the_tool_says_workers_only_read(self):
        self.assertIn("cannot write files", self._tools(lambda job: None)["swarm_start"][0])


def call(name, **args):
    return "tool_calls", [{"id": f"c{time.monotonic_ns()}", "type": "function",
                           "function": {"name": name, "arguments": json.dumps(args)}}]


class RealWorkers(unittest.TestCase):
    """The whole path from swarm_start to the board, with a scripted model instead of a provider."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.dir.cleanup)
        self.folder = Path(self.dir.name) / "project"
        self.folder.mkdir()
        self.swarms = swarm_engine.SwarmEngine(Path(self.dir.name) / "swarms")
        self.sent, self.answer, self.stop, self.briefs = [], True, [], {}
        for target, name, value in ((swarm_engine, "get_swarm_engine", lambda: self.swarms),
                                    (server, "get_swarm_engine", lambda: self.swarms),
                                    (server, "_is_model_usable", lambda m: True),
                                    (server, "add_artifact", lambda *a, **k: None),
                                    (server, "_RETRY_BASE", 0.01)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def run_swarm(self, script, workers, reads=1, **deps):
        """script(worker, number of the model call, messages) -> events; returns the board."""
        counts = {}

        def stream(model, msgs, tools, max_tokens=0):
            name = msgs[0]["content"].split("'")[1]
            self.briefs[name] = msgs[1]["content"]
            counts[name] = counts.get(name, 0) + 1
            yield from script(name, counts[name], msgs)

        made = {}
        run = {"swarm_runner": server._make_swarm_worker_runner("m"), "workspace": str(self.folder), "read_only": False,
               "permission_check": server._claude_permission, "perm_mode": "default", "auto_approve": False,
               "preset": "default", "emit": lambda kind, data: self.sent.append((kind, data)),
               "wait_approval": lambda cid, aid: self.answer, "cancel": lambda cid: bool(self.stop), **deps}
        with mock.patch.dict(engine._DEPS, run), mock.patch.object(server, "upstream_stream", stream), \
                mock.patch.object(engine, "_local_tool", lambda name, desc, schema, fn: made.setdefault(name, fn)):
            engine._build_swarm_tools("chat1")
            started = made["swarm_start"]({"title": "t", "workers": workers})
            if "error" in started:
                return started
            self.sid = started.split()[1]
            board = json.loads(made["swarm_board"]({"swarm_id": self.sid}))
            if reads > 1:
                self.again = json.loads(made["swarm_board"]({"swarm_id": self.sid, "since": board["since"]}))
            for t in list(self.swarms._get_record(self.sid).threads.values()):
                t.join(5)
        return board

    def texts(self, board):
        return {r["from"]: r["text"] for r in board["reports"]}

    def write_then_report(self, path):
        def script(name, n, msgs):
            yield call("write_file", path=path, content=f"by {name}") if n == 1 else ("content", msgs[-1]["content"])
        return script

    def test_eight_workers_run_at_the_same_time_and_one_failure_stops_nobody(self):
        together = threading.Barrier(8, timeout=10)

        def script(name, n, msgs):
            together.wait()
            yield ("error", "HTTP 400: bad request") if name == "w3" else ("content", "ok")

        board = self.run_swarm(script, [{"name": f"w{i}", "brief": "look"} for i in range(8)], reads=2)
        texts = self.texts(board)
        self.assertEqual(len(texts), 8)
        self.assertEqual([n for n, t in texts.items() if "[failed]" in t], ["w3"])
        self.assertEqual(self.again["reports"], [])
        self.assertIn("error", self.run_swarm(script, [{"name": f"w{i}", "brief": "x"} for i in range(9)]))

    def test_a_busy_provider_is_asked_again(self):
        def script(name, n, msgs):
            yield ("error", "upstream HTTP 429: slow down") if n < 4 else ("content", "got it")

        self.assertIn("[done]", self.texts(self.run_swarm(script, [{"name": "a", "brief": "x"}]))["a"])

    def test_stopping_the_chat_ends_a_worker_that_waits_for_its_model(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def script(name, n, msgs):
            self.stop.append(1)
            release.wait(20)
            yield "content", "too late"

        started = time.monotonic()
        self.run_swarm(script, [{"name": "a", "brief": "x"}, {"name": "b", "brief": "y", "after": ["a"]}])
        self.assertLess(time.monotonic() - started, 5)
        board = self.swarms.read_board(self.sid, limit=50)["messages"]
        self.assertEqual(sum("[failed]" in m["text"] for m in board if m["agent"] != "coordinator"), 2)
        self.assertNotIn("too late", str(board))

    def test_writing_asks_the_user_and_names_the_worker(self):
        self.run_swarm(self.write_then_report("a.txt"), [{"name": "ann", "brief": "x", "can_write": True}])
        self.assertEqual((self.folder / "a.txt").read_text(), "by ann")
        kind, card = self.sent[0]
        self.assertEqual((kind, card["name"], card["args"]["path"]), ("approval", "write_file", "a.txt"))
        self.assertIn("ann", card["summary"])

    def test_nothing_is_written_without_a_yes(self):
        cases = {"declined": {"wait_approval": lambda c, a: False}, "no answer": {"wait_approval": lambda c, a: None},
                 "no emitter": {"emit": None}, "turn over": {"run_live": lambda: False}, "no rule": {"permission_check": None},
                 "read-only chat": {"permission_check": lambda *a: server._claude_permission(*a[:5], True)}}
        for name, deps in cases.items():
            with self.subTest(name):
                board = self.run_swarm(self.write_then_report("no.txt"), [{"name": "ann", "brief": "x", "can_write": True}], **deps)
                self.assertIn("not allowed", self.texts(board)["ann"])
                self.assertFalse((self.folder / "no.txt").exists())

    def test_a_denied_command_never_reaches_the_user(self):
        def script(name, n, msgs):
            yield call("run_command", command="rm -rf /") if n == 1 else ("content", msgs[-1]["content"])

        with mock.patch.object(server, "tool_run_command", side_effect=AssertionError("ran")):
            board = self.run_swarm(script, [{"name": "ann", "brief": "x", "can_write": True}], perm_mode="auto")
        self.assertIn("not allowed", self.texts(board)["ann"])
        self.assertEqual(self.sent, [])

    def test_a_reader_cannot_write_even_if_its_model_tries(self):
        board = self.run_swarm(self.write_then_report("a.txt"), [{"name": "ann", "brief": "x"}], perm_mode="turbo")
        self.assertIn("not available", self.texts(board)["ann"])
        self.assertFalse((self.folder / "a.txt").exists())

    def test_the_first_writer_owns_a_file(self):
        def script(name, n, msgs):
            path = "same.txt" if name == "ann" else str(self.folder / "." / "sub" / ".." / "same.txt")
            yield call("write_file", path=path, content=f"by {name}") if n == 1 else ("content", msgs[-1]["content"])

        board = self.run_swarm(script, [{"name": "ann", "brief": "x", "can_write": True},
                                        {"name": "bob", "brief": "x", "can_write": True, "after": ["ann"]}], permission_check=lambda *a: ("allow", ""))
        self.assertIn("'ann' already owns", self.texts(board)["bob"])
        self.assertEqual((self.folder / "same.txt").read_text(), "by ann")

    def test_a_dependent_gets_the_reports_and_hears_of_a_failure(self):
        def script(name, n, msgs):
            yield ("error", "HTTP 400") if name == "bad" else ("content", f"{name} says hi")

        self.run_swarm(script, [{"name": "last", "brief": "sum up", "after": ["good", "bad"]},
                                {"name": "good", "brief": "x"}, {"name": "bad", "brief": "y"}])
        self.assertIn("good says hi", self.briefs["last"])
        self.assertIn("[bad FAILED", self.briefs["last"])

    def test_impossible_plans_are_refused_before_anything_starts(self):
        for workers, word in (([{"name": "a", "brief": "x", "after": ["b"]}, {"name": "b", "brief": "x", "after": ["a"]}], "circle"),
                              ([{"name": "a", "brief": "x", "after": ["zed"]}], "zed"),
                              ([{"name": "a", "brief": "x"}, {"name": "A", "brief": "x"}], "taken")):
            self.assertIn(word, self.run_swarm(lambda *a: iter(()), workers))
        self.assertEqual(self.swarms.list_swarms(), [])

    def test_the_current_step_is_visible_and_running_out_of_steps_still_reports(self):
        steps = set()

        def script(name, n, msgs):
            steps.add(self.swarms.get_status(self.swarms.list_swarms()[0]["id"])["members"][1]["step"])
            yield ("content", "what I have") if "out of steps" in str(msgs[-1]["content"]) else call("list_dir", path="src")

        real = self.swarms.set_step
        with mock.patch.object(self.swarms, "set_step", lambda s, n, text: (steps.add(text), real(s, n, text))):
            board = self.run_swarm(script, [{"name": "a", "brief": "x"}])
        self.assertTrue({"Thinking", "Listing src"} <= steps, steps)
        self.assertIn("[done]", self.texts(board)["a"])

    def test_local_and_gemini_workers_go_through_the_bridge(self):
        import io
        import local_anthropic_bridge as bridge

        asked = []
        reply = {"choices": [{"message": {"content": "hi", "tool_calls": [{"id": "1", "function": {"name": "list_dir", "arguments": "{}"}}]}}]}
        with mock.patch.object(bridge, "_open_upstream", lambda payload: asked.append(payload["model"]) or io.BytesIO(json.dumps(reply).encode())):
            events = dict(server._bridge_stream("local:x", [], None))
        self.assertEqual((asked, events["content"], events["tool_calls"][0]["id"]), (["local:x"], "hi", "1"))


if __name__ == "__main__":
    unittest.main()
