import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

import capabilities as cap


class Capabilities(unittest.TestCase):
    def test_finds_a_program_already_installed(self):
        self.assertIn("Found", cap.need("python"))

    def test_missing_known_program_offers_an_install_without_doing_it(self):
        said = cap.need("gimp", which=lambda _: None, drives=())
        self.assertIn("install_capability", said)
        self.assertIn("GIMP.GIMP", said)

    def test_paid_apps_are_never_installed(self):
        calls = []
        self.assertIn("cannot install", cap.install("after-effects", run=calls.append))
        self.assertEqual(calls, [])

    def test_only_listed_names_can_be_installed(self):
        calls = []
        for name in ("evil-package", "ffmpeg --source http://x", "../x"):
            self.assertIn("Not in the install list", cap.install(name, run=calls.append))
        self.assertEqual(calls, [])

    def test_install_uses_the_exact_listed_package(self):
        calls = []

        def run(command):
            calls.append(command)
            return 0, "ok"

        self.assertIn("Installed", cap.install("ffmpeg", run=run))
        self.assertIn("Gyan.FFmpeg", calls[0])
        self.assertIn("--exact", calls[0])
        cap.install("pyautogui", run=run)
        self.assertEqual(calls[1][:4], [sys.executable, "-m", "pip", "install"])

    def test_clear_cache_keeps_fresh_files_and_stays_inside_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".cache" / "tmp").mkdir(parents=True)
            old, fresh, work = root / ".cache/tmp/old", root / ".cache/tmp/fresh", root / "work.txt"
            for path in (old, fresh, work):
                path.write_text("x")
            past = time.time() - 7200
            os.utime(old, (past, past))
            os.utime(work, (past, past))
            said = cap.clear_cache(root, hours=1, now=time.time(), created_counts=False)
            self.assertIn("1 file", said)
            self.assertFalse(old.exists())
            self.assertTrue(fresh.exists() and work.exists())

    def test_install_always_asks_even_in_turbo(self):
        import server

        for mode in ("turbo", "auto", "default", "review"):
            self.assertEqual(server.evaluate_local_permission(mode, "install_capability", {"name": "gimp"})[0], "ask", mode)
        self.assertEqual(server.evaluate_local_permission("plan", "install_capability", {"name": "gimp"}, True)[0], "deny")
        self.assertIn("install_capability", server.GATED_TOOLS)


if __name__ == "__main__":
    unittest.main()
