"""The benchmark's own checks: untouched files must fail, a correct solution must pass."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "bench"))

import tasks  # noqa: E402

RENAMED = {k: v.replace("import calc", "import gross_price").replace("calc(", "gross_price(") for k, v in tasks.RENAME.items()}
SOLVED = {
    "fix_bug": ({"ranges.py": "def merge(r):\n    out = []\n    for a, b in sorted(r):\n        if out and a <= out[-1][1]:\n"
                 "            out[-1] = (out[-1][0], max(b, out[-1][1]))\n        else:\n            out.append((a, b))\n    return out\n"}, ""),
    "add_feature": ({"todo.py": tasks.FEATURE["todo.py"].replace("    else:\n", "    elif args[:1] == ['done']:\n        n = int(args[1])\n"
                     "        if not 1 <= n <= len(items):\n            return 1\n        del items[n - 1]\n"
                     "        STORE.write_text('\\n'.join(items) + '\\n', encoding='utf-8')\n    else:\n")}, ""),
    "rename": (RENAMED, ""),
    "write_tests": ({"test_slug.py": "import unittest\nfrom slug import slug\n\n\nclass T(unittest.TestCase):\n    def test_it(self):\n"
                     "        self.assertEqual(slug('  Hello, World! '), 'hello-world')\n"}, ""),
    "find_code": ({}, "`expire_sessions` in app/cache/handlers.py"),
    "big_file": ({"rules.py": tasks._BIG.replace("return x * 3 + 1121\n", "return x * 50 + 1121\n")}, ""),
    "plan_only": ({}, "Step one: add the three functions. " * 4),
    "recover": ({"settings.json": "{}", "out/report.txt": "Weekly\nday,hours,note\n"}, ""),
}


class Checks(unittest.TestCase):
    def run_check(self, task, extra, reply):
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in {**task.files, **extra}.items():
                path = Path(tmp) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8", newline="\n")
            return task.check(Path(tmp), reply)

    def test_every_task(self):
        for task in tasks.TASKS:
            with self.subTest(task.name):
                self.assertTrue(self.run_check(task, {}, ""), "an untouched folder must not pass")
                self.assertEqual(self.run_check(task, *SOLVED[task.name]), "")


if __name__ == "__main__":
    unittest.main()
