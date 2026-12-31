"""Local models: what fits this PC, checked downloads, safe unpacking, and the same approvals as any model."""
import hashlib
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

import server  # noqa: E402
from agent import local_runtime as rt  # noqa: E402
from agent.llamacpp_engine import LlamaCppEngine  # noqa: E402

DATA = bytes(range(256)) * 6000


class Files(http.server.BaseHTTPRequestHandler):
    """A small file server that can continue a download."""
    ranges: list = []

    def do_GET(self):
        start = int((self.headers.get("Range") or "bytes=0-").split("=")[1].rstrip("-"))
        self.ranges.append(start)
        self.send_response(206 if start else 200)
        self.send_header("Content-Length", str(len(DATA) - start))
        if start:
            self.send_header("Content-Range", f"bytes {start}-{len(DATA) - 1}/{len(DATA)}")
        self.end_headers()
        self.wfile.write(DATA[start:])

    def log_message(self, *a):
        pass


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.engine = LlamaCppEngine(self.dir / "models")


class Fit(unittest.TestCase):
    def test_levels(self):
        gb = rt.GB
        self.assertEqual(rt.fit(5 * gb, 8 * gb, 16 * gb)[0], "gpu")
        self.assertEqual(rt.fit(10 * gb, 8 * gb, 16 * gb)[0], "split")
        self.assertEqual(rt.fit(16 * gb, 8 * gb, 16 * gb)[0], "no")
        self.assertEqual(rt.fit(5 * gb, 0, 16 * gb)[0], "cpu")

    def test_the_usual_quality_wins_when_it_fits(self):
        files = [{"file": f"m-{q}.gguf", "size": int(s * rt.GB)} for q, s in (("Q8_0", 9), ("Q4_K_M", 5), ("IQ1_S", 2))]
        self.assertEqual(rt.best_file(files, 8 * rt.GB, 16 * rt.GB)["file"], "m-Q4_K_M.gguf")

    def test_a_wrong_name_never_becomes_an_address(self):
        for bad in ("../x", "a/b/c", "http://x/y", "a b/c", ""):
            with self.assertRaises(ValueError):
                rt.files(bad)


class Downloads(Base):
    def _run(self, digest):
        web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Files)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        self.addCleanup(web.server_close)
        self.addCleanup(web.shutdown)
        listed = [{"file": "m.gguf", "size": len(DATA), "sha256": digest}]
        with mock.patch.object(rt, "files", lambda repo: listed), mock.patch.object(rt, "HF", f"http://127.0.0.1:{web.server_port}"):
            res = self.engine.download_file("a/b", "m.gguf")
            for _ in range(100):
                state = self.engine._downloads[res["model_id"]]
                if state["status"] not in ("downloading", "checking"):
                    return state
                time.sleep(0.05)

    def test_it_continues_and_checks(self):
        self.engine.models_dir.mkdir(exist_ok=True)
        (self.engine.models_dir / "m.gguf.part").write_bytes(DATA[:5000])
        Files.ranges.clear()
        state = self._run(hashlib.sha256(DATA).hexdigest())
        self.assertEqual(state["status"], "completed", state["error"])
        self.assertEqual(Files.ranges, [5000])
        self.assertEqual((self.engine.models_dir / "m.gguf").read_bytes(), DATA)

    def test_a_changed_file_is_not_kept(self):
        state = self._run("0" * 64)
        self.assertEqual(state["status"], "error")
        self.assertEqual(list(self.engine.models_dir.glob("m.gguf*")), [])

    def test_only_a_listed_file(self):
        with mock.patch.object(rt, "files", lambda repo: []):
            self.assertFalse(self.engine.download_file("a/b", "../../evil.gguf")["ok"])

    def test_another_apps_model_is_not_deleted(self):
        other = self.dir / "other" / "x.gguf"
        other.parent.mkdir()
        other.write_bytes(b"x")
        self.engine.add_model_dir(other.parent)
        self.assertFalse(self.engine.delete_model("local:x")["ok"])
        self.assertTrue(other.is_file())


class Runtime(Base):
    def _zip(self, name):
        path = self.dir / "a.zip"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr(name, "x")
        return path

    def test_archive_cannot_write_outside(self):
        with self.assertRaises(ValueError):
            rt.unpack(self._zip("../../evil.exe"), self.dir / "out")

    def test_install_needs_the_checksum(self):
        archive = self._zip("llama-server.exe").read_bytes()

        def go(digest):
            plan = {"version": "b1", "assets": [{"name": "r.zip", "url": "", "size": 1, "sha256": digest}]}
            with mock.patch.object(rt, "RUNTIME_DIR", self.dir / "rt"), mock.patch.object(rt, "runtime_assets", lambda n: plan):
                return rt.install(True, lambda asset, path: path.write_bytes(archive))

        with self.assertRaises(RuntimeError):
            go("0" * 64)
        self.assertTrue(Path(go(hashlib.sha256(archive).hexdigest())).is_file())


class Suggested(unittest.TestCase):
    def test_a_build_squeezed_to_one_bit_is_never_picked(self):
        gb = 1024 ** 3
        pick = rt.best_file([{"file": "Big-UD-IQ1_S.gguf", "size": 6 * gb}, {"file": "Big-Q4_K_M.gguf", "size": 17 * gb}], 8 * gb, 16 * gb)
        self.assertEqual(pick["file"], "Big-Q4_K_M.gguf")

    def test_helper_files_are_not_models(self):
        self.assertTrue(rt._SKIP.search("unsloth/dflash-Muse-Glimmer-GGUF"))


class OnePort(unittest.TestCase):
    def test_another_program_on_the_port_is_named_not_stopped(self):
        import socket
        with socket.socket() as other:
            other.bind(("127.0.0.1", 0))
            other.listen()
            self.assertIn("in use", rt.clear_port(other.getsockname()[1]))
        self.assertEqual(rt.clear_port(1), "")

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_the_model_server_goes_when_orion_is_killed(self):
        import psutil
        code = ("import subprocess,sys,time;sys.path.insert(0,'agent');import local_runtime as r;"
                "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);j=r.die_with_orion(p);"
                "print(p.pid,bool(j),flush=True);time.sleep(60)")
        orion = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, cwd=str(ROOT))
        pid, tied = orion.stdout.readline().split()
        child = psutil.Process(int(pid))
        orion.kill()
        orion.wait()
        orion.stdout.close()
        self.assertEqual(tied, "True")
        child.wait(5)


class Chat(unittest.TestCase):
    def test_local_models_use_the_main_agent(self):
        self.assertEqual(server._chat_engine("auto", "local:x"), "claude_agent_sdk")

    def test_no_second_tool_loop_without_approvals(self):
        source = Path(server.__file__).read_text(encoding="utf-8")
        self.assertNotIn("llamacpp_agent", source)

    def test_an_old_bridge_is_noticed(self):
        with mock.patch.object(server.urllib.request, "urlopen", side_effect=OSError):
            self.assertFalse(server._bridge_runs_local_models())


if __name__ == "__main__":
    unittest.main()
