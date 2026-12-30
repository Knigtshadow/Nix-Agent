"""Commands with a lot of output finish normally, and a slow one is kept, never run twice."""
import asyncio, pathlib, sys, tempfile, time, unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT)]
import claude_agent_engine as engine
import server


class RunCommand(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix="orion-run-"))
        # the sandbox keeps commands inside the workspace, so the test folder is the workspace
        patch = mock.patch.object(server, "WORKSPACE", self.dir)
        patch.start()
        self.addCleanup(patch.stop)

    def run_script(self, code, **args):
        (self.dir / "job.py").write_text(code, encoding="utf-8")
        return server.tool_run_command({"command": f'"{sys.executable}" job.py', "cwd": str(self.dir), **args})

    def test_large_output_does_not_stall(self):
        t0 = time.time()
        out = self.run_script("import sys\nprint('x' * 300000)\nprint('e' * 300000, file=sys.stderr)", timeout=30)
        self.assertLess(time.time() - t0, 15)
        self.assertTrue(out.startswith("exit 0\n"), out[:80])

    def test_exit_code_and_both_streams(self):
        out = self.run_script("import sys\nprint('hello')\nprint('oops', file=sys.stderr)\nsys.exit(3)")
        self.assertTrue(out.startswith("exit 3\n"), out)
        self.assertIn("hello", out)
        self.assertIn("[stderr]\noops", out)

    def test_a_slow_command_keeps_running_and_is_not_started_again(self):
        out = self.run_script(
            "import time\nopen('runs.txt','a').write('run\\n')\nprint('early', flush=True)\ntime.sleep(7)\nprint('late', flush=True)",
            timeout=5)
        self.assertIn("moved to background task", out)
        tid = out.split("background task ")[1].split(" ")[0]
        self.assertEqual(server._bg_tasks.status(tid)["status"], "running")
        for _ in range(60):
            if server._bg_tasks.status(tid)["status"] != "running":
                break
            time.sleep(0.2)
        st = server._bg_tasks.status(tid)
        self.assertEqual(st["status"], "done")
        self.assertIn("early", st["logs"])
        self.assertIn("late", st["logs"])
        self.assertEqual((self.dir / "runs.txt").read_text().split(), ["run"])

    @unittest.skipUnless(sys.platform == "win32", "cmd.exe only")
    def test_a_command_cmd_would_cut_short_is_refused_with_advice(self):
        out = server.tool_run_command({"command": 'python -c "\nprint(1)\n"', "cwd": str(self.dir)})
        self.assertTrue(out.startswith("command failed:"), out)
        self.assertIn("script file", out)
        # a trailing line break is harmless
        self.assertIn("hi", server.tool_run_command({"command": "echo hi\n", "cwd": str(self.dir)}))

    def test_search_inside_one_file(self):
        (self.dir / "index.html").write_text('<p>\n<b id="pulse"></b>\n', encoding="utf-8")
        self.assertIn('index.html:2:', server.tool_search({"pattern": "id=", "path": str(self.dir / "index.html")}))
        self.assertIn('index.html:2:', server.tool_search({"pattern": "id="}))


class WebSearch(unittest.TestCase):
    def test_a_results_feed_is_read(self):
        feed = ("<rss><channel><item><title>http.server</title><link>https://docs.python.org/3/</link>"
                "<description>HTTP &lt;b&gt;servers&lt;/b&gt;</description></item>"
                "<item><title>bad</title><link>javascript:1</link></item></channel></rss>")
        self.assertEqual(server._feed_results(feed, 5), ["1. http.server\n   https://docs.python.org/3/\n   HTTP servers"])
        self.assertEqual(server._feed_results("<!DOCTYPE x><rss/>", 5), [])


class EngineTools(unittest.TestCase):
    def tools(self, **deps):
        with mock.patch.dict(engine._DEPS, deps):
            return {t.name: t for t in engine._build_tools("c1")}

    def test_the_agent_can_search_the_web_and_follow_its_background_tasks(self):
        names = set(self.tools())
        self.assertLessEqual({"web_search", "fetch_url", "manage_task"}, names)
        agents = engine._build_agents()
        self.assertIn("mcp__orion__web_search", agents["researcher"].tools)

    def test_two_tool_calls_run_at_the_same_time(self):
        def slow(name, args, cid):
            time.sleep(0.6)
            return "ok"

        async def both(tool):
            await asyncio.gather(tool.handler({"path": "a"}), tool.handler({"path": "b"}))

        with mock.patch.dict(engine._DEPS, {"execute_tool": slow}):
            tool = self.tools(execute_tool=slow)["read_file"]
            t0 = time.time()
            asyncio.run(both(tool))
        self.assertLess(time.time() - t0, 1.1)


if __name__ == "__main__":
    unittest.main()
