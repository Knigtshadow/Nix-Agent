"""Orion Router: the level, a failed turn, the log."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import orion_router as R


def route(name, job="fix_change", conf=0.9):
    labels = {b: {"job": (job, conf)} for b in ("motion", "coder") if name in (b, "both")}
    return lambda m: NS(route=name, labels=labels)


def coder(risk="low", job="fix_bug", conf=0.9):
    return lambda m: {"risk": [(risk, conf)], "job": [(job, conf)]}


def decide(name="coder", message="fix the typo", **kw):
    kw.setdefault("route", route(name))
    kw.setdefault("predict", coder())
    kw.setdefault("about_code", lambda m: 0.0)
    kw.setdefault("danger", lambda m: 0.0)
    return R.decide(message, **kw)


class Level(unittest.TestCase):
    def test_a_simple_step_is_moderate(self):
        d = decide()
        self.assertEqual((d.level, d.reasons, d.brains), ("moderate", ("simple step",), "coder"))
        self.assertEqual(decide("none", "hi").level, "moderate")

    def test_each_rule_raises_the_level(self):
        new = route("motion", "create")
        cases = [
            (decide(predict=coder(risk="high")), "high risk"),
            (decide(message="rewrite the login and payment code", danger=lambda m: 0.9), "touches login"),
            (decide(message="make sure a tenant only reads its own rows", danger=lambda m: 0.9), "real harm"),
            (decide(message="rewrite the login and payment code", danger=lambda m: None), "touches login"),   # no detector: the words decide
            (decide(message="هل ممكن مستخدم يدخل على بيانات مستخدم تاني؟", danger=lambda m: None), "touches"),
            (decide(predict=coder(conf=0.44)), "unsure about the code change"),
            (decide("motion", "make a promo video for my cafe", route=new), "new video"),
            (decide("motion", "اعمل فيديو اعلان للكافيه", route=new), "new video"),
            (decide("both"), "code and video"),
            (decide(files=["a", "b", "c"]), "3 attached files"),
            (decide(last_level="advanced"), "this chat is already advanced"),
            (decide(predict=lambda m: {}), "a brain could not be read"),
        ]
        for d, reason in cases:
            self.assertEqual(d.level, "advanced", reason)
            self.assertTrue(any(reason in r for r in d.reasons), (reason, d.reasons))

    def test_a_still_design_is_not_a_new_video(self):
        self.assertEqual(decide("motion", "design a poster for my cafe", route=route("motion", "create")).level, "moderate")

    def test_the_coder_is_asked_when_the_words_say_nothing(self):
        d = decide("none", "the list jumps when I scroll", about_code=lambda m: 0.95)
        self.assertEqual(d.brains, "coder")
        self.assertEqual(decide("motion", "a website with an intro video", about_code=lambda m: 0.95).brains, "both")
        self.assertEqual(decide("motion", "slow the second clip", about_code=lambda m: 0.95).brains, "motion")

    def test_a_risky_word_in_a_harmless_request_does_not_count(self):
        self.assertEqual(decide(message="change the colour of the login button").level, "moderate")

    def test_risky_words_outside_code_do_not_count(self):
        self.assertEqual(decide("none", "how do I pay my electricity bill").level, "moderate")
        self.assertEqual(decide("motion", "delete the second clip").level, "moderate")

    def test_a_brain_that_raises_does_not_break_the_turn(self):
        def boom(m):
            raise RuntimeError("x")
        self.assertEqual(decide(route=boom).level, "advanced")


def watch(*events, hold=False):
    sent = []
    w = R.Watch(lambda k, d: sent.append((k, d)), hold=hold)
    for kind, data in events:
        w(kind, data)
    return w, sent


def check(i, ok=True, output='{"ok": true}', name="mcp__orion__verify_change", args=None):
    return [("tool", {"id": i, "name": name, "args": {}}), ("tool", {"id": i, "name": name, "args": args or {}}),
            ("tool_result", {"id": i, "ok": ok, "output": output})]


RUN = "mcp__orion__run_command"


class Failure(unittest.TestCase):
    def test_errors_and_failed_checks_count(self):
        self.assertEqual(watch(("error", {"message": "boom"}))[0].failure(), "boom")
        self.assertTrue(watch(("done", {"ok": False}))[0].failure())
        self.assertIn("last check failed", watch(*check("1", output='{"ok": false, "error": "x"}'))[0].failure())
        self.assertIn("last check failed", watch(*check("1", ok=False, name=RUN, args={"command": "python -m pytest"}))[0].failure())

    def test_a_later_pass_clears_it_and_other_commands_are_not_checks(self):
        self.assertEqual(watch(*check("1", output='{"ok": false}'), *check("2"))[0].failure(), "")
        self.assertEqual(watch(*check("1", ok=False, name=RUN, args={"command": "dir"}))[0].failure(), "")

    def test_stop_and_questions_are_not_failures(self):
        self.assertEqual(watch(("stopped", {}), ("done", {"ok": False}))[0].failure(), "")
        self.assertEqual(watch(("delta", {"text": "Which colour?"}))[0].failure(open_step="render"), "")
        self.assertEqual(watch(("stopped", {}))[0].failure(stuck="going in circles"), "going in circles")

    def test_an_open_film_step_is_a_failure(self):
        self.assertIn("render", watch()[0].failure(open_step="render"))

    def test_held_events_wait(self):
        w, sent = watch(("delta", {"text": "a"}), ("error", {"message": "x"}), ("done", {"ok": False}), hold=True)
        self.assertEqual([k for k, _ in sent], ["delta"])
        w.flush()
        self.assertEqual([k for k, _ in sent], ["delta", "error", "done"])
        w, sent = watch(("done", {"ok": False}), hold=True)
        w.drop()
        w.flush()
        self.assertEqual(sent, [])

    def test_the_open_step_is_read_without_touching_the_run(self):
        import video_gates
        run = {"whole": True, "changed": True, "sent_back": 0, "at_sent": None}
        steps = [{"key": "r", "name": "Render", "missing": ["no file"], "how": "render it"}]
        with mock.patch.object(video_gates, "_run", lambda f: run), mock.patch.object(video_gates, "steps", lambda f: steps):
            self.assertIn("Render", R.open_step(Path(".")))
            self.assertEqual((run["sent_back"], run["at_sent"]), (0, None))
            run["changed"] = False
            self.assertEqual(R.open_step(Path(".")), "")


class Log(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "router" / "log.jsonl"
        self.decision = R.Decision("advanced", ("high risk",), "coder")

    def add(self, message="hello"):
        R.record("c1", message, self.decision, "m", "passed", False, self.path)

    def test_the_chat_remembers_its_level_past_a_broken_line(self):
        self.add()
        with self.path.open("a", encoding="utf-8") as f:
            f.write("not json\n[1]\n")
        self.assertEqual((R.last_level("c1", self.path), R.last_level("c2", self.path)), ("advanced", ""))

    def test_a_secret_is_not_written(self):
        with mock.patch("coder_brain.holds_secret", return_value=True):
            self.add("my password is hunter2")
        self.assertNotIn("hunter2", self.path.read_text(encoding="utf-8"))

    def test_an_unwritable_log_does_not_raise(self):
        self.path.mkdir(parents=True)
        self.add()
        self.assertEqual(R.last_level("c1", self.path), "")


class BlenderReading(unittest.TestCase):
    def test_the_blender_model_answers_and_says_it_only_reads(self):
        import orion_router
        said = orion_router.reading("orion-blender", "make the edges rounder")
        self.assertIn("evel", said)
        self.assertIn("own reading", said)


if __name__ == "__main__":
    unittest.main()
