"""A chat works in its project's folder: python tools/test_project_folder.py"""
import json, os, sys, tempfile, threading, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
_cache = Path(__file__).resolve().parent.parent / ".cache" / "tmp"   # the system temp folder is private app data
_cache.mkdir(parents=True, exist_ok=True)
_tmp = tempfile.TemporaryDirectory(dir=_cache, ignore_cleanup_errors=True)
os.environ["ORION_WORKSPACE"] = str(Path(_tmp.name, "default").resolve())
Path(os.environ["ORION_WORKSPACE"]).mkdir()

import project_folder as pf
import server
import claude_agent_engine as engine


class ProjectFolder(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(dir=_tmp.name)).resolve()

    def test_tools_use_the_project_folder(self):
        with pf.using(self.dir):
            self.assertEqual(server.safe_path("a.txt"), self.dir / "a.txt")
            self.assertIn(str(self.dir), server.build_system_prompt())
            out = server.tool_run_command({"command": "cd" if os.name == "nt" else "pwd"}, "t")
            self.assertIn(self.dir.name, out)
        self.assertEqual(server.safe_path("a.txt").parent, server.WORKSPACE.resolve())

    def test_pool_work_keeps_the_folder(self):
        with pf.using(self.dir):
            self.assertEqual(server._sub_pool.submit(server.run_folder).result(), self.dir)
        self.assertEqual(server._sub_pool.submit(server.run_folder).result(), server.WORKSPACE)

    def test_files_open_only_while_the_project_is_named(self):
        f = self.dir / "a.txt"; f.write_text("x")
        (self.dir / ".env").write_text("x")
        with pf.using(self.dir):
            self.assertEqual(server.resolve_served_path("a.txt", workspace=True), f)
            for bad in (".env", "../default/../../x.txt"):
                with self.assertRaises(PermissionError):
                    server.resolve_served_path(bad, workspace=True)
        with self.assertRaises(PermissionError):
            server.resolve_served_path(str(f), workspace=True)

    def test_unsafe_folders_are_refused(self):
        home = Path.home()
        for bad in ("", ".", "relative", r"\\host\share", str(Path(home.anchor)), str(home), str(home.parent),
                    str(self.dir / "missing"), str(home / ".claude"), os.environ.get("SystemRoot", "")):
            with self.assertRaises(ValueError, msg=bad):
                pf.check(bad)

    def test_only_a_picked_folder_becomes_a_project(self):
        self.assertFalse(pf.was_picked(self.dir))
        pf._picked.add(os.path.normcase(str(self.dir)))
        self.assertTrue(pf.was_picked(self.dir))

    def test_project_lookup(self):
        rows = [{"name": "One", "path": str(self.dir)}, {"name": "Label", "path": "."}, {"name": "Gone", "path": str(self.dir / "x")}]
        self.assertEqual(pf.of_project(rows, "one"), self.dir)
        self.assertEqual((pf.missing(rows, "one"), pf.missing(rows, "")), ("", ""))
        self.assertIn("no project called", pf.missing(rows, "Somewhere else"))
        for name in ("Label", "Gone", "", "Other"):
            self.assertIsNone(pf.of_project(rows, name))

    def test_one_project_per_folder(self):
        import sqlite3
        db_file = self.dir / "p.db"

        def db():
            c = sqlite3.connect(db_file); c.row_factory = sqlite3.Row; return c
        with db() as c:
            c.execute("CREATE TABLE projects(id TEXT PRIMARY KEY,name TEXT UNIQUE NOT NULL,path TEXT,description TEXT,created REAL,updated REAL)")
        make = lambda name, path: server.ag.create_project(db, threading.Lock(), name, path)
        self.assertEqual(make("Site", "C:/a")["path"], "C:/a")
        self.assertEqual(make("Other", "C:/a")["name"], "Site")
        self.assertEqual(make("Site", "C:/b")["name"], "Site 2")
        self.assertEqual(make("Label", ".")["path"], ".")
        self.assertEqual(make("Label", "C:/c")["path"], "C:/c")

    def test_antigravity_steps_are_kept(self):
        kept = []
        with mock.patch.object(server, "add_message", lambda *a, **k: kept.append((a, k))):
            server._save_step("c", {"id": 1, "name": "write_file", "args": {"Path": "a.py"}, "status": "done", "ok": True, "output": "ok"})
            server._save_step("c", {"id": 2, "name": "run_command", "args": {}, "status": "done", "ok": False, "output": "boom"})
        self.assertEqual(kept[0][1]["tool_calls"][0]["function"], {"name": "write_file", "arguments": '{"Path": "a.py"}'})
        self.assertEqual(kept[1][1]["tool_call_id"], "1")
        self.assertEqual(kept[3][0][2], "error: boom")

    def test_broken_file_is_reported_at_once(self):
        self.assertIn("does not parse (line 1)", server._broken_syntax(Path("a.py"), "def f(:\n"))
        self.assertIn("does not parse", server._broken_syntax(Path("a.json"), "{,}"))
        self.assertEqual(server._broken_syntax(Path("a.py"), "x = 1\n") + server._broken_syntax(Path("a.txt"), "def f(:"), "")

    def test_two_runs_do_not_share_their_settings(self):
        seen, gate = {}, threading.Barrier(2)

        def run(name):
            engine.configure({"workspace": name})
            gate.wait(5)
            seen[name] = engine._DEPS.get("workspace")
        jobs = [threading.Thread(target=run, args=(n,)) for n in ("a", "b")]
        [j.start() for j in jobs]; [j.join(5) for j in jobs]
        self.assertEqual(seen, {"a": "a", "b": "b"})


if __name__ == "__main__":
    unittest.main()
