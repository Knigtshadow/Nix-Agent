"""The film's own tests: what counts as done, what comes too early, and that going in circles ends, whatever the model."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import loop_guard  # noqa: E402
import omni  # noqa: E402
import omni_tools  # noqa: E402
import storyboard  # noqa: E402
import video_gates as gates  # noqa: E402

MAKE = "Make a 3D promo reel for my brand, 2160x3840, 30 fps"


class Film(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        gates._runs.clear()
        self.sent = 0
        self.guard = loop_guard.LoopGuard()

    def file(self, name, data=b"x"):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return name

    def call(self, name, args=None):
        """One studio call as an engine makes it: the tool answers, the guard listens. Returns (answer, guard's message)."""
        self.sent += 1
        self.guard.see("tool", {"id": self.sent, "name": f"mcp__orion__{name}", "args": args or {}})
        with mock.patch.object(omni_tools, "look", lambda folder, agent="Orion", wait=0: (f"layers {len(omni.load(folder)['layers'])}", None)):
            said = omni_tools.run(name, args or {}, self.dir, None)
        return said, self.guard.see("tool_result", {"id": self.sent, "ok": True, "output": said})

    def story(self, shots=2):
        return self.call("studio_story", {"concept": "light enters", "research": [{"note": "a studio", "source": "about.md"}], "width": 2160, "height": 3840, "shots": [
            {"id": f"s{i}", "seconds": 4, "visual": "glass", "script": "x", "animation": "rise", "prompt": "glass", "on_screen": f"WORD{i} HERE"} for i in range(1, shots + 1)]})[0]

    def act(self, *actions):
        return self.call("studio_act", {"actions": list(actions)})[0]

    def open(self):
        return {s["key"]: s["missing"] for s in gates.steps(self.dir)}

    def finish(self):
        for i in (1, 2):
            clip = self.file(f"omni/renders/shot{i}/shot{i}.mp4")
            self.act({"op": "add", "layer": {"id": f"v{i}", "type": "video", "src": clip, "start": 4 * i - 4, "end": 4 * i}},
                     {"op": "add", "layer": {"id": f"t{i}", "type": "text", "text": f"Word{i} here", "start": 4 * i - 4, "end": 4 * i}})
        self.act({"op": "add", "layer": {"id": "music", "type": "audio", "src": self.file("omni/sound/mix.wav"), "start": 0, "end": 8}})

    def test_every_step_is_told_by_the_files(self):
        gates.begin(self.dir, MAKE)
        self.story()
        now = self.open()
        self.assertEqual((now["story"], now["frame"]), ([], []))
        self.assertEqual(len(now["pictures"]), 2)
        self.assertTrue(any("nothing of its own" in x for x in now["build"]) and any("WORD1" in x for x in now["build"]))
        self.assertTrue(now["sound"])
        self.finish()
        now = self.open()
        self.assertEqual([k for k, v in now.items() if v and k != "check"], [])
        self.assertIn("nobody has looked since the last change", now["check"])
        self.call("studio_look")
        self.assertNotIn("nobody has looked since the last change", self.open()["check"])

    def test_a_wrong_frame_a_blank_layer_and_a_still_picture_are_not_done(self):
        gates.begin(self.dir, MAKE)
        self.story()
        self.finish()
        self.act({"op": "comp", "width": 1920, "height": 1080})
        self.assertIn("1920x1080", self.open()["frame"][0])
        comp = omni.load(self.dir)
        for layer in comp["layers"]:
            if layer["id"] == "v1":
                layer.update(type="model", src=self.file("logo.png"))
        omni._write(self.dir / "omni" / "comp.json", comp)
        self.assertTrue(any("v1 shows nothing" in x for x in self.open()["build"]))
        for layer in comp["layers"]:
            if layer["id"] == "v1":
                layer.update(type="image", src="logo.png")
        omni._write(self.dir / "omni" / "comp.json", comp)
        self.assertTrue(any("only shows the still picture" in x for x in self.open()["build"]))

    def test_what_comes_too_early_is_refused_only_while_a_whole_film_is_made(self):
        gates.begin(self.dir, MAKE)
        self.assertIn("the story comes first", self.call("studio_blender", {"scene": {"name": "a"}})[0])
        self.story()
        self.assertIn("Build these shots first", self.call("studio_sound")[0])
        gates._runs.clear()
        gates.begin(self.dir, "add a whoosh to my reel")
        self.assertEqual(gates.refuse("studio_sound", {}, self.dir), "")

    def test_going_in_circles_gets_another_method_then_help_then_ends(self):
        """The four kinds the old guard let through for 60 calls."""
        kinds = {
            "another second each time": lambda i: ("studio_watch", {"src": "omni/preview.jpg", "budget": 150 + i}),
            "look, then watch": lambda i: (("studio_look", {}) if i % 2 else ("studio_watch", {"src": "omni/preview.jpg", "budget": 150 + i})),
            "the same fault after every edit": lambda i: (("studio_look", {}) if i % 2 else ("studio_act", {"actions": [{"op": "set", "id": "box", "set": {"x": i}}]})),
            "a new error each time": lambda i: ("studio_model", {"src": f"missing{i}.png"}),
        }
        for kind, make in kinds.items():
            with self.subTest(kind):
                gates._runs.clear()
                self.guard = loop_guard.LoopGuard()
                gates.begin(self.dir, MAKE)
                self.story()
                self.act({"op": "add", "layer": {"id": "box", "type": "shape"}})
                seen, ended = [], None
                with mock.patch.object(omni_tools, "watch", lambda folder, src, budget=0: f"a picture {budget}"):
                    for i in range(60):
                        said, stop = self.call(*make(i))
                        seen.append(said)
                        if stop:
                            ended = i + 1
                            break
                self.assertIsNotNone(ended, kind)
                self.assertLessEqual(ended, gates.STOP + 2, kind)
                if ended > gates.HELP:
                    self.assertTrue(any(s.startswith("CHANGE THE METHOD") for s in seen), kind)
                    self.assertTrue(any(s.startswith("GET HELP NOW") for s in seen), kind)
                    self.assertIn("does not get finished", stop)

    def test_a_long_film_that_moves_forward_is_never_stopped(self):
        gates.begin(self.dir, MAKE)
        self.story(20)
        for i in range(1, 21):
            clip = self.file(f"omni/renders/shot{i}/shot{i}.mp4")
            for n, action in enumerate(({"op": "add", "layer": {"id": f"v{i}", "type": "video", "src": clip, "start": 4 * i - 4, "end": 4 * i}},
                                        {"op": "set", "id": f"v{i}", "set": {"x": 3}}, {"op": "set", "id": f"v{i}", "set": {"y": 3}})):
                said, stop = self.call("studio_act", {"actions": [action]})
                self.assertIsNone(stop)
                self.assertNotIn("CHANGE THE METHOD", said)
            for _ in range(2):
                self.assertIsNone(self.call("studio_look")[1])

    def test_waiting_for_a_render_is_not_standing_still(self):
        gates.begin(self.dir, MAKE)
        self.story()
        with mock.patch.object(gates, "_busy", lambda folder: True), mock.patch.object(omni_tools, "watch", lambda *a, **k: "x"):
            for i in range(40):
                self.assertNotIn("CHANGE", self.call("studio_watch", {"src": "a.jpg", "budget": 150 + i})[0])

    def test_the_turn_ends_only_when_the_film_does_or_the_user_is_asked(self):
        gates.begin(self.dir, MAKE)
        self.assertEqual(gates.unfinished(self.dir, "Hello."), "")   # nothing done yet: an answer in words is fine
        self.story()
        self.assertIn("not finished", gates.unfinished(self.dir, "All done!"))
        self.assertEqual(gates.unfinished(self.dir, "All done!"), "")   # nothing came of it: the user hears it now
        gates.begin(self.dir, MAKE)
        self.act({"op": "add", "layer": {"id": "b", "type": "shape"}})
        self.assertEqual(gates.unfinished(self.dir, "Which logo should I use?"), "")
        self.finish()
        self.call("studio_look")
        with mock.patch.object(gates, "_checked", lambda *a: []):
            self.assertEqual(gates.unfinished(self.dir, "Done."), "")

    def test_a_finished_film_that_nobody_could_see_is_said_to_be_unseen(self):
        import os

        gates.begin(self.dir, MAKE)
        self.story()
        self.finish()
        found = [{"name": "Check", "missing": [], "how": ""}]
        self.assertIn("nobody has seen", gates.line(found, self.dir))
        self.file("omni/preview.jpg")
        later = (self.dir / "omni" / "comp.json").stat().st_mtime + 5
        os.utime(self.dir / "omni" / "preview.jpg", (later, later))
        self.assertNotIn("nobody has seen", gates.line(found, self.dir))

    def looks(self, most=12):
        """Look again and again with the studio closed, as a model does that does not notice it is finished."""
        import omni_make

        said, stop = [], None
        for i in range(most):
            self.sent += 1
            self.guard.see("tool", {"id": self.sent, "name": "mcp__orion__studio_look", "args": {"wait": bool(i % 2)}})
            with mock.patch.object(omni_tools, "look", lambda folder, agent="Orion", wait=0: ("\n".join(omni_make.look_first(folder) + ["3 layers"]), None)):
                said.append(omni_tools.run("studio_look", {}, self.dir, None))
            if stop := self.guard.see("tool_result", {"id": self.sent, "ok": True, "output": said[-1]}):
                break
        return said, stop

    def test_looking_at_a_finished_film_again_and_again_ends_as_finished(self):
        gates.begin(self.dir, MAKE)
        self.story()
        self.finish()
        with mock.patch.object(gates, "_checked", lambda folder, comp: []):
            said, stop = self.looks()
        self.assertTrue(any(s.startswith("FINISHED: ") for s in said))
        self.assertIn("The film is ready", stop)
        self.assertNotIn("circles", stop)
        self.assertLessEqual(len(said), gates.SAME + 1)

    def test_looking_at_an_unfinished_film_again_and_again_names_what_is_missing(self):
        gates.begin(self.dir, MAKE)
        self.story()
        said, stop = [], None
        self.act({"op": "add", "layer": {"id": "box", "type": "shape"}})
        said, stop = self.looks()
        self.assertIn("without changing it", stop)
        self.assertNotIn("is ready", stop)
        self.assertLessEqual(len(said), gates.SAME + 1)

    def test_every_word_of_the_story_is_on_screen(self):
        def missing(said, *layers):
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                (folder / "mark.png").write_bytes(b"x")
                storyboard.save(folder, {"concept": "c", "research": [{"note": "n", "source": "s"}], "width": 540, "height": 960,
                                         "shots": [{"id": "s1", "seconds": 4, "visual": "v", "script": "x", "animation": "a", "prompt": "p", "on_screen": said}]})
                omni.act(folder, [{"op": "comp", "width": 540, "height": 960, "seconds": 4}, *({"op": "add", "layer": {"id": f"l{i}", "type": "text", "start": 0, "end": 4, **x}} for i, x in enumerate(layers))])
                build = next(s for s in gates.steps(folder) if s["key"] == "build")["missing"]
                return next((m.split(" (the story")[0].split("screen: ")[1] for m in build if "not on screen" in m), "")

        text = lambda *t: [{"text": x} for x in t]
        self.assertEqual(missing("YOUR NEW SPOT. / RITUAL. / CUP.", *text("NEW", "SPOT.", "RITUAL.", "CUP.")), "your")   # the real case
        self.assertEqual(missing("YOUR NEW SPOT.", *text("Your new\nspot")), "")
        self.assertEqual(missing("NOON (logo, large)", *text("NOON")), "")
        self.assertEqual(missing("قهوتك الآن", *text("قَهوتك", "الان")), "")
        self.assertEqual(missing("قهوتك الآن", *text("الآن")), "قهوتك")
        self.assertEqual(missing("NOON", *({"text": c, "x": 100 + 60 * i} for i, c in enumerate("NOON"))), "")
        self.assertEqual(missing("GO NOW", {"text": "GO", "end": .3}, {"text": "NOW"}), "")
        picture = {"type": "image", "src": "mark.png", "name": "cup"}
        self.assertEqual(missing("CUP / OPEN NOW", picture, *text("OPEN NOW")), "cup")
        self.assertEqual(missing("META NIX / OPEN NOW", {**picture, "name": "brand logo"}, *text("OPEN NOW")), "")
        self.assertEqual(missing("META NIX / OPEN NOW", {**picture, "name": "brand logo"}, *text("OPEN")), "now")

    def test_waiting_for_an_export_is_not_looking_in_circles(self):
        gates.begin(self.dir, MAKE)
        self.story()
        self.finish()
        self.assertEqual([gates.after("studio_look", {"export": True}, self.dir, "still drawing") for _ in range(30)], ["still drawing"] * 30)
        self.assertIn("export=true", gates.line([{"name": "Check", "missing": [], "how": ""}]))

    def test_words_behind_the_film_or_outside_the_picture_are_not_done(self):
        import json

        self.act({"op": "comp", "width": 540, "height": 960, "seconds": 6})
        clip = self.file("omni/renders/milk/milk.mp4")
        self.act({"op": "add", "layer": {"id": "film", "type": "video", "src": clip, "width": 540, "start": 0, "end": 6}, "index": 0},
                 {"op": "add", "layer": {"id": "name", "type": "text", "text": "Pale Morning", "start": 4, "end": 6}, "index": 1})
        found = gates._out_of_sight(self.dir, omni.load(self.dir)["layers"])
        self.assertEqual(len(found), 1)
        self.assertIn("name are hidden behind film", found[0])
        self.act(json.loads(found[0].split("studio_act ")[1]))   # the advice itself has to work
        self.assertEqual(gates._out_of_sight(self.dir, omni.load(self.dir)["layers"]), [])
        self.file("omni/renders/milk/scene.json", b"{}")
        self.file("omni/renders/milk/faults.json", b'["the words of title are never whole in the picture."]')
        self.assertIn("never whole", gates._out_of_sight(self.dir, omni.load(self.dir)["layers"])[0])

    def test_a_film_of_moving_words_needs_no_picture(self):
        gates.begin(self.dir, "Make a typography video, no sound")
        self.story()
        self.assertNotIn("pictures", self.open())
        self.assertTrue(self.open()["build"])
        for i in (1, 2):
            self.act({"op": "add", "layer": {"id": f"t{i}", "type": "text", "text": f"Word{i} here", "start": 4 * i - 4, "end": 4 * i}})
        self.assertEqual([k for k, v in self.open().items() if v and k not in ("check", "frame")], [])
        self.assertFalse([x for x in self.open()["check"] if "sound" in x])   # the user wanted none
        self.assertNotIn("no sound layer", omni_tools.look(self.dir, wait=0)[0])
        gates._runs[gates._home(self.dir)]["want"] = {}
        self.assertIn("no sound layer", omni_tools.look(self.dir, wait=0)[0])

    def test_what_the_users_words_mean(self):
        want = gates.wanted
        self.assertEqual(want(MAKE)["frame"], [2160, 3840])
        self.assertEqual(want("a 4K reel")["frame"], [2160, 3840])
        self.assertEqual(want("a 4k promo video")["frame"], [3840, 2160])
        self.assertNotIn("frame", want("use the logo 1024x1024 in a video"))
        self.assertTrue(want("a flat 2D video with no sound") == {"flat": True, "silent": True})
        self.assertTrue(want("فيديو بدون صوت").get("silent"))
        for yes in (MAKE, "اعمل فيديو اعلان للمنتج", "continue", "كمل", "create a teaser for the launch"):
            self.assertTrue(gates.whole_film(yes), yes)
        for no in ("make the title in my video bigger? ", "write only the storyboard for a video I will make", "fix the logo in the reel and make it blue",
                   "what makes a good video?", "hello", "create a landing page", "Create a video, but show me the storyboard first",
                   "Carry on with the reel. Before the full 4K render make one frame and wait for my go.", "Make a promo reel and ask me before you render it", "اعمل فيديو واستنى موافقتي"):
            self.assertFalse(gates.whole_film(no), no)

    def test_the_wish_survives_a_restart_and_a_broken_test_stops_nothing(self):
        gates.begin(self.dir, MAKE)
        self.story()
        gates._runs.clear()
        gates.begin(self.dir, "continue")
        self.assertEqual(gates.want(self.dir)["frame"], [2160, 3840])
        with mock.patch.object(gates, "steps", side_effect=RuntimeError("broken")), mock.patch("builtins.print"):
            self.assertIn("layers", self.call("studio_look")[0])

    def test_the_default_engine_sends_an_unfinished_film_back(self):
        import asyncio

        import claude_agent_engine as engine
        gates.begin(self.dir, MAKE)
        self.story()
        with mock.patch.dict(engine._DEPS, {"workspace": str(self.dir), "read_only": False}):
            said = asyncio.run(engine._finish_hook({"last_assistant_message": "The film is ready."}, None, None))
            self.assertEqual(said["decision"], "block")
            self.assertIn("Next, ", said["reason"])
        with mock.patch.dict(engine._DEPS, {"workspace": str(self.dir), "read_only": True}):
            self.assertEqual(asyncio.run(engine._finish_hook({}, None, None)), {})

    def test_an_engine_with_its_own_loop_is_sent_back_too(self):
        import server

        asks, whys = [], ["The film is not finished.", ""]

        def one_turn(ask, pictures):
            asks.append((ask, pictures))
            yield {"type": "token", "text": "x"}
            yield {"type": "done", "ok": True, "response": "done"}

        with mock.patch.object(server, "_film_unfinished", lambda words: whys.pop(0)):
            kinds = [e["type"] for e in server._until_the_film_is_done(one_turn, "make it", ["a.png"], lambda: False)]
        self.assertEqual(kinds, ["token", "lap", "token", "done"])
        self.assertEqual(asks[0], ("make it", ["a.png"]))
        self.assertTrue(asks[1][0].endswith("The film is not finished.") and asks[1][1] is None)
        with mock.patch.object(server, "_film_unfinished", lambda words: "open"):
            for first, over in (({"type": "question", "id": "q"}, False), ({"type": "error", "error": "e"}, False), ({"type": "token", "text": "x"}, True)):
                turn = lambda ask, pictures, first=first: iter([first, {"type": "done", "ok": True, "response": "?"}])
                self.assertEqual([e["type"] for e in server._until_the_film_is_done(turn, "a", None, lambda over=over: over)], [first["type"], "done"])
            cut_off = server._until_the_film_is_done(lambda ask, pictures: iter([{"type": "token"}]), "a", None, lambda: False)
            self.assertEqual(list(cut_off), [{"type": "token"}])

    def test_renders_asked_for_together_wait_for_their_turn(self):
        import time

        import omni_make
        running, most, order = [], [], []

        def work(name):
            def run(job):
                running.append(name)
                most.append(len(running))
                time.sleep(.1)
                running.remove(name)
                order.append(name)
                if name == "b":
                    raise ValueError("object box: no size")
            return run

        jobs = [omni_make.start(self.dir, f"Blender {n}", 1, work(n), heavy=True) for n in "abcd"]
        self.assertIn("waiting, 3 before it", jobs[-1].line())
        with self.assertRaises(ValueError):
            omni_make.start(self.dir, "Blender d", 1, work("d"), heavy=True)   # the same scene twice
        omni_make.wait(self.dir, 20)
        self.assertEqual((order, max(most)), (list("abcd"), 1))
        self.assertTrue(any("object box: no size" in x for x in omni_make.lines(self.dir)))   # a failure is not hidden by the next one

    def test_the_agent_is_told_why_blender_failed(self):
        import omni_model

        said = ["Traceback", "ValueError: object panel_left (type panel): bad", "Error: script failed, file: 'x.py', exiting.", "Blender quit"]
        self.assertEqual(omni_model._reason(said), said[1])
        self.assertEqual(omni_model._reason(["Error: script failed, file", "Blender quit"]), "Blender quit")
        self.assertEqual(omni_model._reason([]), "no output")


if __name__ == "__main__":
    unittest.main()
