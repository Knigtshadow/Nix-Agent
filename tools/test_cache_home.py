"""Scratch and cache files stay inside the app and are cleared after two days."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cache_home

DAY = 86400


def age(path: Path, days: float) -> None:
    then = time.time() - days * DAY
    os.utime(path, (then, then))


class CacheHomeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_children_write_their_scratch_files_inside_the_app(self):
        env = {}
        home = cache_home.redirect(self.root, env)
        self.assertEqual(home, self.root / ".cache")
        for key in ("TEMP", "TMP", "TMPDIR", "PYTHONPYCACHEPREFIX", "PIP_CACHE_DIR",
                    "npm_config_cache", "XDG_CACHE_HOME"):
            self.assertTrue(Path(env[key]).is_relative_to(home), key)
        child = subprocess.run(
            [sys.executable, "-c", "import tempfile; print(tempfile.gettempdir())"],
            env={**os.environ, **env}, capture_output=True, text=True, check=True)
        self.assertEqual(Path(child.stdout.strip()).resolve(), Path(env["TEMP"]).resolve())

    def test_only_files_older_than_two_days_are_removed(self):
        home = self.root / ".cache"
        (home / "tmp" / "old_dir").mkdir(parents=True)
        old, new = home / "tmp" / "old_dir" / "old.bin", home / "tmp" / "new.bin"
        old.write_text("x"), new.write_text("x")
        age(old, 3), age(old.parent, 3)
        removed = cache_home.sweep(home, created_counts=False)
        self.assertEqual(removed, 1)
        self.assertFalse(old.exists())
        self.assertFalse(old.parent.exists())
        self.assertTrue(new.exists())
        self.assertTrue(home.exists())

    def test_a_file_just_unpacked_with_an_old_date_is_kept(self):
        home = self.root / ".cache"
        home.mkdir()
        f = home / "unpacked.txt"
        f.write_text("x")
        age(f, 30)
        self.assertEqual(cache_home.sweep(home), 0)
        self.assertTrue(f.exists())

    @unittest.skipUnless(os.name == "nt", "junctions are a Windows thing")
    def test_a_junction_is_unlinked_without_touching_its_target(self):
        home, outside = self.root / ".cache", self.root / "keep"
        home.mkdir(), outside.mkdir()
        precious = outside / "precious.txt"
        precious.write_text("x")
        age(precious, 30)
        subprocess.run(["cmd", "/c", "mklink", "/J", str(home / "link"), str(outside)],
                       check=True, capture_output=True)
        cache_home.sweep(home, now=time.time() + 3 * DAY)
        self.assertTrue(precious.exists())
        self.assertFalse((home / "link").exists())


if __name__ == "__main__":
    unittest.main()
