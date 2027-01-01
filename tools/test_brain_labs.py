"""Fast tests for the training labs and the marathon, on a tiny network of the real shape and a few rows.

    .cache/train-env/Scripts/python tools/test_brain_labs.py

The real kill: a training process is ended in the middle of a round, started again, and must end on the same bytes.
Nothing here reads or writes data/models or .orion/brain; everything happens in .cache/wave1_02.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coder_brain_lab as clab  # noqa: E402
import dual_brain_marathon as marathon  # noqa: E402
import motion_brain_lab as mlab  # noqa: E402

TEMP = mlab.schema.ROOT / ".cache" / "wave1_02"
ROUNDS = 4


def tiny_base(folder: Path) -> None:
    """The same kinds of files as the real base, with 24 numbers a word and 5 layers."""
    import torch
    from safetensors.torch import save_file
    from tokenizers import Tokenizer, models, pre_tokenizers

    words = ["<s>", "<pad>", "</s>", "<unk>", "query", ":", *"a slow gold watch film fast neon game promo calm page fix the bug in python add test video فيديو سريع اصلح كود".split()]
    c = {"model_type": "bert", "hidden_act": "gelu", "hidden_size": 24, "num_attention_heads": 2, "intermediate_size": 32, "layer_norm_eps": 1e-12,
         "hidden_dropout_prob": .1, "vocab_size": len(words), "max_position_embeddings": 128, "type_vocab_size": 2, "num_hidden_layers": 5}
    folder.mkdir(parents=True)
    (folder / "config.json").write_text(json.dumps(c), encoding="utf-8")
    t = Tokenizer(models.WordLevel({w: i for i, w in enumerate(words)}, unk_token="<unk>"))
    t.pre_tokenizer = pre_tokenizers.Whitespace()
    t.save(str(folder / "tokenizer.json"))
    g, size, made = torch.Generator().manual_seed(1), 24, {}

    def add(name: str, *shape: int) -> None:
        made[name] = torch.randn(shape, generator=g) * .1

    def norm(name: str) -> None:
        made[f"{name}.weight"], made[f"{name}.bias"] = torch.ones(size), torch.zeros(size)

    add("embeddings.word_embeddings.weight", len(words), size)
    add("embeddings.position_embeddings.weight", 128, size)
    add("embeddings.token_type_embeddings.weight", 2, size)
    norm("embeddings.LayerNorm")
    for i in range(5):
        at = f"encoder.layer.{i}."
        for part, a, b in (("attention.self.query", size, size), ("attention.self.key", size, size), ("attention.self.value", size, size),
                           ("attention.output.dense", size, size), ("intermediate.dense", 32, size), ("output.dense", size, 32)):
            add(f"{at}{part}.weight", a, b)
            add(f"{at}{part}.bias", a)
        norm(f"{at}attention.output.LayerNorm")
        norm(f"{at}output.LayerNorm")
    save_file(made, folder / "model.safetensors")


def few_rows() -> list[dict]:
    styles, kinds, jobs = (mlab.brain.HEADS[h] for h in ("style", "kind", "job"))
    texts = ["a slow gold watch film", "fast neon game promo", "calm page video", "فيديو سريع neon", "slow calm film", "gold promo fast"]
    return [{"text": f"{t} {'the ' * i}test", "lang": "en", "style": styles[(i + j) % 3], "kind": kinds[j % 2], "job": jobs[i % 2], "weight": 1.0}
            for i in range(5) for j, t in enumerate(texts)]


def few_coder_rows() -> list[dict]:
    heads = clab.brain.HEADS
    return [{"text": f"{t} {'the ' * i}test", "lang": "en", "weight": 1.0, **{h: x[(i + j) % 2] for h, x in heads.items()}}
            for i in range(6) for j, t in enumerate(["fix the bug in python", "add test page", "اصلح كود python", "add game"])]


@contextlib.contextmanager
def small_world(home: Path):
    base = home / "base"
    if not base.is_dir():
        tiny_base(base)
    pins = {n: mlab.digest(base / n) for n in mlab.PINNED}
    with mock.patch.multiple(mlab, BASE=base, RUNS=home / "motion", PINNED=pins, threads=lambda: 2), mock.patch.object(clab, "RUNS", home / "coder"), \
            mock.patch.object(mlab.brain, "examples", few_rows), mock.patch.object(clab.brain, "examples", few_coder_rows):
        (home / "motion").mkdir(exist_ok=True)
        if not (home / "motion" / "held.json").is_file():
            mlab.put_json(home / "motion" / "held.json", [r["text"] for r in few_rows()][::7])
        yield


def deep(home: Path, name: str) -> dict:
    """The coder's training without its export and install."""
    with mock.patch.object(clab, "_finish", lambda folder, learn, dev, report: report):
        return clab.deep_tune(name, ROUNDS, lr=1e-3, batch=4)


def child(home: Path, which: str, batches: int) -> None:
    """Train, and hang for good after some batches, in the middle of a round."""
    real, seen = mlab.pad, [0]

    def pad(codes):
        seen[0] += 1
        if seen[0] == batches:
            (home / "hanging").write_text("x", encoding="utf-8")
            time.sleep(60)
        return real(codes)

    with small_world(home), mock.patch.object(mlab, "pad", pad):
        mlab.tune("cut", rounds=ROUNDS, batch=4, lr=1e-3) if which == "motion" else deep(home, "cut")


def quiet():
    return contextlib.redirect_stdout(io.StringIO())


class Case(unittest.TestCase):
    def setUp(self):
        TEMP.mkdir(parents=True, exist_ok=True)
        self.home = Path(tempfile.mkdtemp(dir=TEMP))
        self.addCleanup(self.tidy)

    def tidy(self) -> None:
        for _ in range(80):   # a step whose marathon was killed keeps its folder until it ends by itself
            shutil.rmtree(self.home, ignore_errors=True)
            if not self.home.exists():
                return
            time.sleep(.1)

    def let_go(self, folder: Path) -> None:
        """Windows ends the real python a moment after the launcher that was killed."""
        for _ in range(50):
            with contextlib.suppress(SystemExit), contextlib.redirect_stderr(io.StringIO()), mlab.alone(folder):
                return
            time.sleep(.1)
        self.fail(f"{folder} is still held")

    def start(self, *args: str) -> subprocess.Popen:
        p = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--child", str(self.home), *args], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                             env=os.environ | {"PYTHONUTF8": "1"})
        self.addCleanup(p.stderr.close)
        self.addCleanup(p.kill)
        return p

    def wait_for(self, path: Path, p: subprocess.Popen) -> None:
        end = time.time() + 40
        while not path.exists():
            if p.poll() is not None or time.time() > end:
                p.kill()
                self.fail(f"the child did not get to {path.name}: {p.stderr.read().decode('utf-8', 'replace')[-1500:]}")
            time.sleep(.03)


class Files(Case):
    def test_a_write_that_fails_leaves_the_old_file_and_no_rest(self):
        target = self.home / "kept.json"
        mlab.put_json(target, {"نص": 1})

        def half(path: Path) -> None:
            path.write_text("{", encoding="utf-8")
            raise OSError("disk full")

        with self.assertRaises(OSError):
            mlab.put(target, half)
        self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"نص": 1})
        self.assertEqual([p.name for p in self.home.iterdir()], ["kept.json"])

    def test_one_process_at_a_time(self):
        with mlab.alone(self.home / "run"), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stop:
            with mlab.alone(self.home / "run"):
                pass
        self.assertEqual(stop.exception.code, mlab.BUSY)
        with mlab.alone(self.home / "run"):   # and free again afterwards
            pass


class Resume(Case):
    def cut_and_continue(self, which: str, batches: int, train) -> tuple[Path, Path]:
        p = self.start(which, str(batches))
        self.wait_for(self.home / "hanging", p)
        p.kill()
        p.wait()
        runs = self.home / which
        self.let_go(runs / "cut")
        self.assertTrue((runs / "cut" / mlab.POINT).is_file())
        self.assertFalse((runs / "cut" / "net.safetensors").exists())
        with small_world(self.home), contextlib.redirect_stdout(io.StringIO()) as said:
            train("cut")
            self.assertIn("continuing after round 2", said.getvalue())
            train("whole")
        self.assertFalse((runs / "cut" / mlab.POINT).exists())
        return runs / "cut", runs / "whole"

    def test_a_killed_motion_training_ends_bit_for_bit_the_same(self):
        rounds = len(few_rows()) - len(few_rows()[::7])
        per_round = -(-rounds // 4)
        a, b = self.cut_and_continue("motion", 2 * per_round + 2 + 1, lambda n: mlab.tune(n, rounds=ROUNDS, batch=4, lr=1e-3))   # + 1: the marks after round 2
        self.assertEqual((a / "net.safetensors").read_bytes(), (b / "net.safetensors").read_bytes())
        self.assertEqual(mlab.get_json(a / "report.json")["held_out"], mlab.get_json(b / "report.json")["held_out"])
        with np.load(a / "held.npz") as x, np.load(b / "held.npz") as y:
            self.assertTrue(np.array_equal(x["said"], y["said"]))

    def test_a_killed_coder_training_ends_bit_for_bit_the_same_and_teaches_the_top_layers(self):
        learn = len(few_coder_rows()) - len(few_coder_rows()) // 8
        a, b = self.cut_and_continue("coder", 1 + 2 * -(-learn // 4) + 2, lambda n: deep(self.home, n))   # 1: the base reads every row once
        self.assertEqual((a / "net.safetensors").read_bytes(), (b / "net.safetensors").read_bytes())
        from safetensors.torch import load_file

        was, now = load_file(self.home / "base" / "model.safetensors"), load_file(a / "net.safetensors")
        moved = [not np.array_equal(was[k].numpy(), now[f"body.{k}"].numpy()) for k in (f"encoder.layer.{i}.output.dense.weight" for i in range(5))]
        self.assertEqual(moved, [False, True, True, True, True])

    def test_other_settings_or_rows_are_refused(self):
        class Stop(Exception):
            pass

        def stop_after(*args) -> None:
            real(*args)
            raise Stop

        real, go = mlab.save_point, lambda **o: mlab.tune("cut", **{"rounds": 2, "batch": 8} | o)
        with small_world(self.home), quiet():
            with mock.patch.object(mlab, "save_point", stop_after), self.assertRaises(Stop):
                go()
            point = self.home / "motion" / "cut" / mlab.POINT
            before = mlab.digest(point)
            with self.assertRaisesRegex(SystemExit, "lr was 6e-05 and is now 0.001"):
                go(lr=1e-3)
            with mock.patch.object(mlab.brain, "examples", lambda: few_rows()[:-1]), self.assertRaisesRegex(SystemExit, "training rows"):
                go()
            with self.assertRaisesRegex(SystemExit, "no such setting: round"):
                go(round=3)
            self.assertEqual(mlab.digest(point), before)
            go()
            net = self.home / "motion" / "cut" / "net.safetensors"
            stamp = net.stat().st_mtime_ns
            go()   # finished: nothing to do
            with self.assertRaisesRegex(SystemExit, "choose another name"):
                go(seed=1)
            self.assertEqual(net.stat().st_mtime_ns, stamp)

    def test_a_damaged_checkpoint_is_named(self):
        point = self.home / "motion" / "cut" / mlab.POINT
        point.parent.mkdir(parents=True)
        point.write_bytes(b"half a file")
        with small_world(self.home), quiet(), self.assertRaisesRegex(SystemExit, "cannot be read"):
            mlab.tune("cut", rounds=2)


class Installing(Case):
    """settle() with stand-ins for the brain and for the security suite."""

    def setUp(self):
        super().setUp()
        live, self.run = self.home / "live", self.home / "runs" / "new"
        live.mkdir()
        self.run.mkdir(parents=True)
        self.who = types.SimpleNamespace(READER=live / "reader.onnx", READER_TOKENS=live / "words.json", MANIFEST=live / "manifest.json", _reader=None, HEADS={"kind": ("a", "b")})
        self.who.manifest = lambda: mlab.get_json(self.who.MANIFEST)
        self.who._open_reader = lambda: (1,) if mlab.fitting(self.who, self.who.READER.parent) else ()
        self.who.deep = lambda text: (None, {"kind": np.array([.5, .5])})
        self.fill(live, b"old")
        (self.run / "v.onnx").write_bytes(b"new")
        (self.run / "tokens.json").write_bytes(b"words")
        self.staged = mlab.stage(self.who, self.run, "v", {"heat": 1})
        self.security = mock.Mock(return_value=0)
        p = mock.patch.dict(sys.modules, {"test_dual_brain_security_compression": types.SimpleNamespace(main=self.security)})
        p.start()
        self.addCleanup(p.stop)

    def fill(self, where: Path, reader: bytes) -> None:
        (where / "reader.onnx").write_bytes(reader)
        (where / "words.json").write_bytes(b"words")
        mlab.put_json(where / "manifest.json", {n: mlab.digest(where / n) for n in ("reader.onnx", "words.json")})

    def settle(self, new: float, old: float) -> dict:
        return mlab.settle(self.who, self.run, self.staged, lambda: ({"kind": new, "job": 1}, {"kind": old, "job": 1}), ("kind", "job"))

    def test_only_a_better_one_goes_in(self):
        for new, old in ((.8, .8), (.7, .8)):
            self.assertEqual(self.settle(new, old)["status"], "kept")
        self.assertEqual(self.who.READER.read_bytes(), b"old")
        self.security.assert_not_called()
        self.assertEqual(self.settle(.9, .8)["status"], "installed")
        self.assertEqual(self.who.READER.read_bytes(), b"new")
        self.assertEqual((self.run / "replaced" / "reader.onnx").read_bytes(), b"old")
        self.assertIn("worse at a", mlab.verdict({"a": .7, "b": 1}, {"a": .8, "b": .5}, ("a", "b")))

    def test_an_unsafe_one_stays_out(self):
        for self.security.side_effect, self.security.return_value in ((AssertionError("tamper"), 0), (None, 1)):
            with self.assertRaisesRegex(SystemExit, "security suite"):
                self.settle(.9, .8)
            self.assertEqual(self.who.READER.read_bytes(), b"old")
            self.assertEqual(mlab.get_json(self.run / "decision.json")["status"], "refused")
            self.assertEqual(self.who.READER.parent.name, "live")

    def test_a_half_done_install_is_finished(self):
        real = mlab.swap

        def crash(temp: Path, target: Path) -> None:
            if target == self.who.READER_TOKENS:
                raise KeyboardInterrupt
            real(temp, target)

        with mock.patch.object(mlab, "swap", crash), mock.patch.object(mlab, "fitting", lambda w, f: f.name != "replaced" and fit(w, f)), self.assertRaises(KeyboardInterrupt):
            self.settle(.9, .8)   # as in a crash: nobody puts the old one back
        self.assertFalse(mlab.fitting(self.who, self.who.READER.parent))
        self.assertEqual(self.settle(0, 1)["status"], "installed")   # already decided, so not judged again
        self.assertTrue(mlab.fitting(self.who, self.who.READER.parent))

    def test_one_that_does_not_open_is_taken_back(self):
        self.who._open_reader = lambda: ()
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaisesRegex(SystemExit, "does not open"):
            self.settle(.9, .8)
        self.assertEqual(self.who.READER.read_bytes(), b"old")
        self.assertTrue(mlab.fitting(self.who, self.who.READER.parent))


fit = mlab.fitting


def chain(home: Path) -> list[dict]:
    """Three steps that count how often they ran; the second hangs the first time."""
    def note(n: int, more: str = "") -> list[str]:
        return ["-c", f"import pathlib, time; p = pathlib.Path('ran{n}'); k = len(p.read_bytes()) if p.exists() else 0; p.write_bytes(b'x' * (k + 1)); print('نص'); {more}"]

    return [{"label": "one", "args": note(1), "timeout": 20}, {"label": "two", "args": note(2, "time.sleep(0 if k else 5)"), "timeout": 40, "needs": ["one"]},
            {"label": "three", "args": note(3), "timeout": 20, "needs": ["two"]}]


def go(home: Path, todo: list[dict]) -> int:
    return marathon.run(todo, home / "state", home / "log.txt", home / "report.json", Path(sys.executable), home)


class Marathon(Case):
    def ran(self) -> list[int]:
        return [len(p.read_bytes()) if (p := self.home / f"ran{n}").exists() else 0 for n in (1, 2, 3)]

    def test_a_killed_marathon_goes_on_from_the_step_it_was_in(self):
        p = self.start("marathon", "0")
        self.wait_for(self.home / "ran2", p)
        time.sleep(.2)
        p.kill()
        p.wait()
        self.let_go(self.home / "state")
        self.assertEqual(mlab.get_json(self.home / "state" / "02_two.json")["status"], "running")
        with quiet():
            self.assertEqual(go(self.home, chain(self.home)), 0)
            self.assertEqual(self.ran(), [1, 2, 1])
            self.assertEqual(go(self.home, chain(self.home)), 0)
        self.assertEqual(self.ran(), [1, 2, 1])
        self.assertEqual(mlab.get_json(self.home / "report.json")["unfinished"], [])
        self.assertIn("نص", (self.home / "state" / "03_three.log").read_text(encoding="utf-8"))

    def test_a_failed_or_hanging_step_is_reported_and_what_needs_it_is_skipped(self):
        todo = chain(self.home)
        todo[1]["timeout"] = 1
        todo[0]["args"] = ["-c", "raise SystemExit('no')"]
        with quiet():
            self.assertEqual(go(self.home, todo), 1)
            self.assertEqual(mlab.get_json(self.home / "report.json")["unfinished"], ["one", "two", "three"])
            todo[0]["args"] = ["-c", "pass"]
            self.assertEqual(go(self.home, todo), 1)   # silent and hanging: ended by the clock
        self.assertEqual(mlab.get_json(self.home / "state" / "02_two.json")["status"], "stopped: out of time")
        self.assertEqual(self.ran(), [0, 1, 0])

    def test_the_exams_choose_nothing(self):
        for step in marathon.steps("fourth", "second"):
            self.assertNotIn("train", step["args"])
            self.assertNotIn("install", step["args"])


if __name__ == "__main__":
    if "--child" in sys.argv:
        where, what, count = sys.argv[2:5]
        if what == "marathon":
            sys.exit(go(Path(where), chain(Path(where))))
        child(Path(where), what, int(count))
    else:
        unittest.main()
