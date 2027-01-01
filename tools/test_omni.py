"""Run: python tools/test_omni.py"""
import json
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import omni

ROOT = Path(__file__).resolve().parent.parent


class Omni(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.own, omni.OWN_EFFECTS = omni.OWN_EFFECTS, self.dir / "effects"

    def tearDown(self):
        omni.OWN_EFFECTS = self.own
        self.tmp.cleanup()

    def act(self, *actions, agent="Orion"):
        return omni.act(self.dir, list(actions), agent)

    def test_every_layer_type_can_be_added(self):
        for kind in omni.TYPES:
            self.assertEqual(self.act({"op": "add", "layer": {"type": kind, "src": "a.json" if kind == "model" else "a.png", "id": kind}})["problems"], [], kind)
        self.assertEqual({x["type"] for x in omni.load(self.dir)["layers"]}, set(omni.TYPES))

    def test_music_never_leaves_the_film_silent(self):
        import numpy as np
        from unittest import mock
        import omni_sound

        long = 60
        t = np.arange(long * omni_sound.RATE) / omni_sound.RATE
        beat = np.sin(2 * np.pi * 220 * t) * np.exp(-(t % .5) * 6)
        for lift in (4.0, 30.0):   # the song gets loud early or late; the film's big moment is at 10 s
            song = np.stack([beat * np.where(t < lift, .1, .8)] * 2, 1)
            with mock.patch.object(omni_sound, "read", return_value=song):
                whole, about = omni_sound.bed(Path("x"), 12, 10, None)
            first = np.sqrt((whole[:omni_sound.RATE] ** 2).mean())
            self.assertGreater(first, .005, lift)
            self.assertEqual(len(whole), 12 * omni_sound.RATE)
        gap = np.concatenate([song[:48000], np.zeros((48000, 2)), song[:96000]])
        with mock.patch.object(omni_sound, "read", return_value=gap):
            self.assertEqual(len(omni_sound.holes(Path("x"), 4)), 1)

    def test_an_agent_can_have_the_film_exported(self):
        import omni_export
        import omni_tools

        work, omni_export.WORK = omni_export.WORK, self.dir / "work"
        try:
            self.assertIn("nothing to export", omni_tools.export(self.dir))
            self.act({"op": "add", "layer": {"type": "solid", "id": "s"}}, {"op": "comp", "seconds": 1, "fps": 10})
            self.assertIn("no Omni Studio window answered", omni_tools.export(self.dir, quiet=.2))
            self.assertEqual(omni.live(self.dir)["events"][-1]["op"], "export")
            omni_tools.omni.act(self.dir, [{"op": "say", "text": "x"}])

            asked = len(omni.live(self.dir)["events"])
            drawing = omni_export.WORK / "omni-abcdefgh"
            threading.Timer(.2, lambda: (drawing.mkdir(parents=True), (drawing / "000000.jpg").write_bytes(b"x"))).start()
            self.assertIn("1 of 10 frames", omni_tools.export(self.dir, wait=1, quiet=5))

            def whole():
                film = self.dir / "omni" / "exports" / "a.mp4"
                film.parent.mkdir(parents=True)
                film.write_bytes(b"film")
                (drawing / "000000.jpg").unlink()
                drawing.rmdir()
            threading.Timer(.2, whole).start()
            self.assertIn("Exported: omni/exports/a.mp4", omni_tools.export(self.dir, wait=5))
            self.assertEqual(len(omni.live(self.dir)["events"]), asked + 1)   # waiting again does not start a second export
        finally:
            omni_export.WORK = work

    def test_edits_keys_effects_order_and_remove(self):
        self.act({"op": "add", "layer": {"type": "text", "id": "t", "text": "Hi"}}, {"op": "add", "layer": {"type": "solid", "id": "s"}})
        done = self.act({"op": "set", "id": "t", "set": {"color": "#ff0000", "scale": 1e9, "junk": 1}},
                        {"op": "key", "id": "t", "prop": "x", "keys": [[2, 50], [0, 10]]},
                        {"op": "fx", "id": "t", "type": "glow", "v": {"amount": 2}}, {"op": "order", "id": "t", "index": 0})
        self.assertEqual(done["problems"], [])
        top = omni.load(self.dir)["layers"][0]
        self.assertEqual((top["id"], top["color"], top["scale"], top["keys"]["x"]), ("t", "#ff0000", 5000, [[0, 10], [2, 50]]))
        self.assertEqual(top["fx"][0]["v"], {"amount": 2})
        self.assertNotIn("junk", top)
        self.act({"op": "remove", "id": "t"})
        self.assertEqual([x["id"] for x in omni.load(self.dir)["layers"]], ["s"])

    def test_a_bad_action_is_reported_and_the_rest_happen(self):
        done = self.act({"op": "set", "id": "ghost", "set": {}}, {"op": "fx", "id": "x", "type": "nope"}, 7,
                        {"op": "add", "layer": {"type": "null", "id": "n"}})
        self.assertEqual((done["done"], len(done["problems"])), (1, 3))

    def test_parents_cannot_loop(self):
        self.act({"op": "add", "layer": {"type": "null", "id": "a"}}, {"op": "add", "layer": {"type": "null", "id": "b", "parent": "a"}})
        self.assertIn("own parent", self.act({"op": "set", "id": "a", "set": {"parent": "b"}})["problems"][0])
        self.act({"op": "remove", "id": "a"})
        self.assertNotIn("parent", omni.load(self.dir)["layers"][0])

    def test_an_agent_without_tools_leaves_requests_as_files(self):
        import omni_tools

        box = self.dir / "omni" / "requests"
        with omni_tools.Desk(self.dir):
            self.assertIn("glow", (box / "guide.md").read_text(encoding="utf-8"))
            (box / "one.json").write_text(json.dumps({"agent": "Layout", "actions": [{"op": "add", "layer": {"type": "text", "id": "t", "text": "Hi"}}]}))
            (box / "bad.json").write_text("{nope")
            (box / "out.json").write_text(json.dumps({"model": "../secret.png"}))
            until = time.time() + 8
            while time.time() < until and (not all((box / f"{n}.txt").is_file() for n in ("one", "bad", "out")) or list(box.glob("*.working"))):
                time.sleep(.05)
        self.assertEqual(omni.load(self.dir)["layers"][0]["text"], "Hi")
        self.assertEqual(omni.live(self.dir)["events"][-1]["agent"], "Layout")
        self.assertIn("not valid JSON", (box / "bad.txt").read_text())
        self.assertIn("project folder", (box / "out.txt").read_text())
        self.assertEqual(list(box.glob("*.json")) + list(box.glob("*.working")), [])

    def test_two_programs_at_once_lose_nothing(self):
        code = ("import sys;sys.path.insert(0,sys.argv[1]);import omni;from pathlib import Path\n"
                "for i in range(12): omni.act(Path(sys.argv[2]),[{'op':'add','layer':{'type':'null','id':sys.argv[3]+str(i)}}],sys.argv[3])")
        runs = [subprocess.Popen([sys.executable, "-c", code, str(ROOT / "tools"), str(self.dir), name]) for name in ("Nova", "Kit", "Ada")]
        self.assertEqual([r.wait() for r in runs], [0, 0, 0])
        state = omni.state(self.dir)
        self.assertEqual((len(state["comp"]["layers"]), state["seq"]), (36, 36))
        self.assertEqual({e["agent"] for e in state["events"]}, {"Nova", "Kit", "Ada"})

    def test_an_agent_adds_effects_itself_and_the_user_can_take_them_out(self):
        made = {"op": "effect", "name": "lava", "label": "Lava", "params": {"heat": [1, 0, 2], "tone": "#ff3300"},
                "body": "vec4 fx(vec2 uv){ vec4 b=texture2D(tex,uv); return vec4(b.rgb+tone*heat*b.a,b.a); }"}
        self.assertEqual(self.act(made)["problems"], [])
        self.assertEqual(omni.effects()["lava"]["params"], {"heat": [1.0, 0.0, 2.0], "tone": "#ff3300"})
        for body in ("void main(){}", "vec4 fx(vec2 uv){ while(true){} }", "vec4 fx(vec2 uv){ return vec4(1.); } uniform float x;"):
            self.assertEqual(len(self.act({**made, "name": "bad", "body": body})["problems"]), 1, body)
        self.assertEqual(len(self.act({**made, "name": "glow"})["problems"]), 1)   # a built-in one cannot be replaced
        mix = {"op": "effect", "name": "dream", "label": "Dream", "mix": [{"type": "glow", "v": {"amount": 2}}, {"type": "grain"}]}
        self.assertEqual(self.act(mix, {"op": "add", "layer": {"type": "text", "id": "t"}}, {"op": "fx", "id": "t", "type": "dream"})["problems"], [])
        self.assertEqual([f["type"] for f in omni.load(self.dir)["layers"][0]["fx"]], ["glow", "grain"])   # so every engine can draw it
        self.assertEqual(len(self.act({**mix, "name": "deep", "mix": [{"type": "dream"}]})["problems"]), 1)
        omni.drop_effect("dream")
        self.assertNotIn("dream", omni.effects())
        self.assertTrue((omni.OWN_EFFECTS / "removed" / "dream.json").is_file())

    def test_effects_are_read_the_way_models_write_them(self):
        want = [{"type": "blur", "on": True, "v": {"radius": 4}}]
        for said in ([{"type": "blur", "v": {"radius": 4}}], [{"effect": "blur", "radius": 4}], [{"name": "blur", "params": {"radius": 4}}], {"blur": {"radius": 4}}):
            self.assertEqual(omni.clean_fx(said), want)
        self.assertEqual(omni.clean_fx(["blur"])[0]["v"], {})

    def test_what_the_studio_cannot_take_is_said(self):
        said = omni.act(self.dir, [{"op": "add", "layer": {"type": "shape", "id": "o", "kind": "circle"}},
                                   {"op": "add", "layer": {"type": "text", "id": "t", "anim": "explode", "colour": "#fff"}}], "A")
        self.assertEqual(omni.load(self.dir)["layers"][1]["kind"], "ellipse")
        self.assertEqual(len(said["ignored"]), 2)
        self.assertIn("explode", " ".join(said["ignored"]))

    def test_story_then_pictures_arrive_one_by_one(self):
        import helpers
        import omni_make

        shots = [{"id": f"s{i}", "seconds": 2, "purpose": "hook", "script": "a", "prompt": f"picture {i}"} for i in range(5)]
        said = omni_make.story(self.dir, {"title": "T", "research": [{"note": "fact", "source": "brand.pdf"}], "shots": shots}, "Story")
        self.assertEqual(said["shots"]["s4"], "8-10s")
        omni_make.story(self.dir, {"shots": [{"id": "s1", "on_screen": "Hello"}], "research": [{"finding": "fact"}]}, "Story")
        board = json.loads((self.dir / "video/storyboard.json").read_text(encoding="utf-8"))
        self.assertEqual((board["shots"][1]["on_screen"], board["shots"][1]["prompt"], len(board["research"])), ("Hello", "picture 1", 1))
        briefs, busy = [], [True]

        def gemini(prompt, new_images, timeout, status, cancelled):   # saves all but one the first time
            briefs.append(prompt)
            status("Gemini Neon is working on the task")
            out = helpers.ROOT / re.search(r"attached folder\): (\S+)", prompt).group(1)
            self.addCleanup(__import__("shutil").rmtree, out, True)
            for name in re.findall(r"^- ([\w-]+): ", prompt, re.M):
                if name == "s3" and busy:
                    busy.clear()
                    continue
                (out / f"{name}.png").write_bytes(b"\x89PNG" + name.encode())

        job = omni_make.pictures(self.dir, {}, "Orion", ask=gemini)
        self.assertRaises(ValueError, omni_make.pictures, self.dir, {}, "Orion", None, gemini)   # one at a time
        self.assertTrue(job.over.wait(20))
        self.assertEqual((job.done, len(briefs)), (5, 3), job.note)
        self.assertIn("9:16", briefs[0])
        board = json.loads((self.dir / "video/storyboard.json").read_text(encoding="utf-8"))
        self.assertTrue(all((self.dir / s["image"]).is_file() for s in board["shots"]))
        layer = next(x for x in omni.load(self.dir)["layers"] if x["id"] == "pic-s2")
        self.assertEqual((layer["start"], layer["end"], layer["src"], len(layer["keys"]["scale"])), (4, 6, "omni/story/s2.png", 2))
        self.assertRaises(ValueError, omni_make.pictures, self.dir, {"extra": [{"name": "x", "prompt": "y"}], "refs": ["../x.png"]}, "Orion", None, gemini)

    def test_an_agent_without_tools_can_ask_the_brains(self):
        import coder_brain
        import motion_brain
        import omni_tools
        from unittest import mock

        box, asked = self.dir / "omni" / "requests", []
        asks = {"a": {"brain": "a phoenix promo"}, "b": {"find": "rim light"}, "c": {"coder": "fix the login"}, "d": {"brain": {"find": "glow"}}, "e": {"brain": 7}, "f": {"coder": "x"}}
        with mock.patch.object(motion_brain, "advise", lambda t: f"ADVICE {t}"), mock.patch.object(motion_brain, "find", lambda t: f"FOUND {t}"), \
                mock.patch.object(coder_brain, "advise", lambda t: f"CODE {t}"), \
                omni_tools.Desk(self.dir, lambda name, args: asked.append(name) or ("no" if args.get("brief") == "x" else "")):
            for name, ask in asks.items():
                (box / f"{name}.json").write_text(json.dumps(ask))
            until = time.time() + 15
            read = lambda n: (box / f"{n}.txt").read_text("utf-8") if (box / f"{n}.txt").is_file() else "Working"
            while time.time() < until and any(read(n).startswith("Working") or not read(n) for n in asks):
                time.sleep(.05)
        self.assertEqual([read(n) for n in "abcdf"], ["ADVICE a phoenix promo", "FOUND rim light", "CODE fix the login", "FOUND glow", "coder_brain was not allowed: no"])
        self.assertIn("brief: must be string", read("e"))
        self.assertEqual(sorted(asked), ["coder_brain"] * 2 + ["studio_brain"] * 4)
        for form in ('{"brain":', '{"find":', '{"coder":'):
            self.assertIn(form, omni_tools.BRIEF)

    def test_the_users_frame_and_logo_reach_the_pictures(self):
        import helpers
        import omni_make
        import omni_tools

        (self.dir / "assets").mkdir()
        (self.dir / "assets" / "nix-logo.png").write_bytes(b"\x89PNGlogo")
        (self.dir / "assets" / "street.png").write_bytes(b"\x89PNGstreet")
        shots = [{"id": "s1", "seconds": 3, "prompt": "the phoenix emblem in embers, 9:16"}]
        said = omni_make.story(self.dir, {"format": "promo", "width": 2160, "height": 3840, "shots": shots}, "Story")
        self.assertIn("2160x3840, pictures will be 9:16", said["frame"])
        self.assertIn("Research", said["weak"][0])
        said = omni_make.story(self.dir, {"research": [{"note": "since 2019", "source": "brand.md"}], "shots": [{"id": "s1", "script": "a"}]}, "Story")
        self.assertIn("2160x3840", said["frame"])   # a later call leaves it
        self.assertFalse(any(x.startswith("Research") for x in said["weak"]))
        omni.act(self.dir, [{"op": "comp", "width": 1920, "height": 1080}], "x")
        refused = omni_tools.run("studio_pictures", {}, self.dir, None)
        self.assertIn("ask for 9:16 but the video's frame is 1920x1080", refused)
        omni.act(self.dir, [{"op": "comp", "width": 2160, "height": 3840}], "x")
        for text, other in (("2160x3840", ""), ("a 4:5 card", "4:5"), ("1920 x 1080", "1920 x 1080"), ("shot at 1:30, f/2.8, 85 mm, 3 x 200", "")):
            self.assertEqual(omni_make._other_shape(text, {"width": 2160, "height": 3840}), other)
        briefs = []

        def gemini(prompt, new_images, timeout, status, cancelled):
            out = helpers.ROOT / re.search(r"attached folder\): (\S+)", prompt).group(1)
            self.addCleanup(__import__("shutil").rmtree, out, True)
            briefs.append(prompt)
            if len(briefs) == 1:
                raise RuntimeError("Add the folder X once in the Gemini app (Task > Folder).")
            (out / "s1.png").write_bytes(b"\x89PNGs1")

        job = omni_make.pictures(self.dir, {}, "Orion", ask=gemini)
        self.assertTrue(job.over.wait(20))
        self.assertEqual((job.done, len(briefs)), (1, 2), job.note)   # a late folder menu gets a second try
        self.assertIn("Do not draw the logo", briefs[0])   # Gemini drew its own bird even with the real mark beside it
        self.assertIn("from assets/nix-logo.png.", job.tip)
        (self.dir / "omni" / "story" / "s1-2.png").write_bytes(b"\x89PNG")
        (self.dir / "omni" / "story" / "s10.png").write_bytes(b"\x89PNG")
        self.assertIn("s1 already drawn 2 times", omni_tools.run("studio_pictures", {"shots": ["s1"]}, self.dir, None))
        job = omni_make.pictures(self.dir, {"shots": ["s1"], "redo": True}, "Orion", ask=gemini)
        self.assertTrue(job.over.wait(20))
        self.assertEqual((job.done, len(briefs)), (1, 3), job.note)

    def test_the_crew_works_to_this_film_s_frame_and_brand(self):
        import omni_make
        import omni_swarm
        from unittest import mock

        omni_make.story(self.dir, {"title": "Nix", "style": "ember orange on near-black {x}", "width": 3840, "height": 2160, "shots": [{"id": "s1", "seconds": 3}]}, "Story")
        asked = omni_swarm._question(self.dir, {"s1": (0, 3)})
        for word in ("wide video", "ember orange", "s1 = 0 to 3 s"):
            self.assertIn(word, asked)
        self.assertNotIn("orchid", asked)
        self.assertIn("at least 68 px", omni_swarm.taste(omni.load(self.dir)))
        self.assertIn("at least 34 px, inside x 80 to 1000 and y 230", omni_swarm.taste({"width": 1080, "height": 1920}))
        talks = []
        with mock.patch.object(omni_swarm, "chat", lambda talk, *a: talks.append(talk) or {"content": "fine"}), mock.patch.object(omni_swarm, "craft", lambda shot: "RIM LIGHT"):
            omni_swarm.work(self.dir, "Nova", {"id": "s1"}, (0, 3), "x", None, lambda: False)
        self.assertIn("RIM LIGHT", talks[0][0]["content"])

    def test_requests_left_as_files_follow_the_same_permission(self):
        import omni_tools

        box, asked = self.dir / "omni" / "requests", []
        with omni_tools.Desk(self.dir, lambda name, args: asked.append(name) or "sites are blocked"):
            (box / "p.json").write_text(json.dumps({"pictures": {"extra": [{"name": "a", "prompt": "b"}]}}))
            until = time.time() + 8
            while time.time() < until and "Working" in ((box / "p.txt").read_text() if (box / "p.txt").is_file() else "Working"):
                time.sleep(.05)
        self.assertEqual((asked, (box / "p.txt").read_text()), (["studio_pictures"], "studio_pictures was not allowed: sites are blocked"))
        import server
        self.assertEqual(server.evaluate_local_permission("default", "studio_pictures", {})[0], server.evaluate_local_permission("default", "ask_gemini", {"prompt": "x"})[0])
        self.assertNotEqual(server.evaluate_local_permission("default", "studio_pictures", {})[0], "allow")
        for name in ("studio_brain", "coder_brain"):   # asking a brain changes nothing
            self.assertEqual(server.evaluate_local_permission("default", name, {"brief": "a promo"})[0], "allow")

    def test_a_scene_is_kept_and_changed_by_name(self):
        import omni_model

        omni_model.merged(self.dir, {"scene": {"name": "My DNA", "objects": [{"id": "a", "type": "dna", "radius": 1}, {"id": "b", "type": "cube"}]}})
        spec = omni_model.merged(self.dir, {"scene": {"name": "My DNA", "output": "still", "objects": [{"id": "a", "turns": 5}], "remove": ["b"]}})
        self.assertEqual((spec["name"], spec["output"], spec["objects"]), ("my-dna", "still", [{"id": "a", "type": "dna", "radius": 1, "turns": 5}]))
        self.assertRaises(ValueError, omni_model.scene, self.dir, {**spec, "objects": [{"id": "x", "type": "logo", "src": "../../x.png"}]}, None)
        self.assertRaises(ValueError, omni_model.merged, self.dir, {"name": "long", "seconds": 30, "fps": 60, "objects": [{"type": "cube"}]})

    def test_cut_timeline_becomes_layers(self):
        actions = omni.from_timeline({"width": 1080, "height": 1920, "tracks": {
            "video": [{"src": "a.mp4", "out": 4}], "titles": [{"text": "Hi", "start": 1, "duration": 2, "anim": "pop"}]}})
        self.assertEqual(self.act(*actions)["problems"], [])
        comp = omni.load(self.dir)
        self.assertEqual((comp["width"], comp["seconds"], [x["type"] for x in comp["layers"]]), (1080, 4, ["text", "video"]))

    def test_the_browser_knows_every_preset(self):
        engine = (ROOT / "Frontend/js/omni-engine.js").read_text(encoding="utf-8")
        for name in {*omni.TEXT_ANIMS, *omni.MOTIONS, *omni.LOOPS, *omni.CHOICES["blend"], *omni.TYPES} - {"none", "normal"}:
            self.assertRegex(engine, rf"['\"]?\b{re.escape(name)}\b['\"]?", name)

    def test_live_models_can_open_come_apart_and_build(self):
        self.act({"op": "add", "layer": {"type": "model", "id": "m", "src": "omni/models/a.json", "buildBy": "scan"}})
        done = self.act({"op": "key", "id": "m", "prop": "build", "keys": [[0, 0], [1, 100]]}, {"op": "key", "id": "m", "prop": "explode", "keys": [[0, 100], [1, 0]]}, {"op": "set", "id": "m", "set": {"open": 50}})
        layer = omni.load(self.dir)["layers"][0]
        self.assertEqual((done["problems"], layer["open"], layer["buildBy"], sorted(layer["keys"])), ([], 50, "scan", ["build", "explode"]))

    def board(self):
        (self.dir / "video").mkdir()
        (self.dir / "video" / "storyboard.json").write_text(json.dumps({"shots": [{"id": "s1", "seconds": 2}, {"id": "s2", "seconds": 2}]}), encoding="utf-8")
        self.act({"op": "comp", "seconds": 4}, {"op": "add", "layer": {"type": "text", "id": "a", "start": 0, "end": 2}}, {"op": "add", "layer": {"type": "text", "id": "b", "start": 2, "end": 4}},
                 {"op": "add", "layer": {"type": "solid", "id": "all", "start": 0, "end": 4}})

    def test_a_swarm_worker_can_only_touch_its_own_shot(self):
        import omni_swarm

        self.board()
        good, refused = omni_swarm.allowed([{"op": "set", "id": "a", "set": {"x": 5}}, {"op": "set", "id": "b", "set": {"x": 5}}, {"op": "remove", "id": "all"}, {"op": "comp", "seconds": 1},
                                            {"op": "set", "id": "a", "set": {"src": "C:/x.png"}}, {"op": "add", "layer": {"type": "shape", "id": "n", "start": 0, "end": 99}}, {"op": "key", "id": "n", "prop": "x", "keys": []}],
                                           omni.load(self.dir), (0, 2))
        self.assertEqual([(g["op"], g.get("id") or g["layer"]["id"]) for g in good], [("set", "a"), ("add", "n"), ("key", "n")])
        self.assertLessEqual(good[1]["layer"]["end"], 2.3)
        self.assertEqual(len(refused), 4)

    def test_a_worker_cannot_crop_a_film_or_invent_words(self):
        import omni_swarm

        self.act({"op": "comp", "width": 1080, "seconds": 2}, {"op": "add", "layer": {"type": "video", "id": "film", "src": "a.mp4", "width": 1080, "start": 0, "end": 2}})
        good, refused = omni_swarm.allowed([{"op": "set", "id": "film", "set": {"scale": 130}}, {"op": "key", "id": "film", "prop": "y", "keys": [[0, 1]]}, {"op": "remove", "id": "film"}, {"op": "fx", "id": "film", "type": "glow"},
                                            {"op": "add", "layer": {"type": "text", "text": "99% accurate"}}, {"op": "add", "layer": {"type": "text", "id": "ok", "text": "Clear plan"}}, {"op": "set", "id": "film", "set": {"opacity": 90}}],
                                           omni.load(self.dir), (0, 2), {"on_screen": "SIMPLE SWAB. CLEAR PLAN."})
        self.assertEqual(([g["op"] for g in good], len(refused)), (["add", "set"], 5))

    def test_words_stay_on_their_card_when_a_worker_moves_it(self):
        import omni_swarm

        self.act({"op": "comp", "seconds": 2}, {"op": "add", "layer": {"type": "shape", "id": "card", "kind": "rect", "x": 540, "y": 1400, "width": 800, "height": 200, "start": 0, "end": 2}},
                 {"op": "add", "layer": {"type": "text", "id": "words", "x": 560, "y": 1380, "start": 0, "end": 2}, "index": 0})
        good, refused = omni_swarm.allowed([{"op": "key", "id": "card", "prop": "y", "keys": [[0, 1500], [1, 1400]]}, {"op": "key", "id": "words", "prop": "y", "keys": [[0, 0]]}], omni.load(self.dir), (0, 2))
        self.assertEqual([(g["id"], g["keys"]) for g in good], [("card", [[0, 1500], [1, 1400]]), ("words", [[0, 1480], [1, 1380]])])
        self.assertIn("rides on the card", refused[0])

    def test_a_worse_shot_is_put_back_and_the_others_keep_their_work(self):
        import omni_swarm

        self.board()
        old = omni.load(self.dir)
        self.act({"op": "set", "id": "a", "set": {"x": 5}}, {"op": "remove", "id": "b"}, {"op": "add", "index": 0, "layer": {"type": "text", "id": "new", "start": 2, "end": 4}})
        omni_swarm.put_back(self.dir, old, (2, 4))
        now = omni.load(self.dir)["layers"]
        self.assertEqual([x["id"] for x in now], [x["id"] for x in old["layers"]])
        self.assertEqual(next(x for x in now if x["id"] == "a")["x"], 5)

    def test_the_swarm_runs_every_shot_at_once_on_free_models_only(self):
        import local_anthropic_bridge
        import omni_make
        import omni_swarm
        from unittest import mock

        with mock.patch.object(local_anthropic_bridge, "_discover_free_model", return_value="big/paid-model"):
            self.assertEqual(omni_swarm.free_model(), "")
        self.board()
        together = threading.Barrier(2, timeout=10)   # passes only if both workers are at work at the same time

        def chat(talk, tools, eyes, stopped):
            if any(m["role"] == "tool" for m in talk):
                return {"content": "good"}
            together.wait()
            ref = "a" if "0 to 2 seconds" in talk[1]["content"] else "b"
            return {"tool_calls": [{"id": "1", "function": {"name": "act", "arguments": json.dumps({"actions": [{"op": "set", "id": ref, "set": {"x": 77}}]})}}]}

        scores = iter([{"s1": 5, "s2": 8}, {"s1": 7, "s2": 6}])
        with mock.patch.object(omni_swarm, "chat", chat), mock.patch.object(omni_swarm, "judge", lambda *a: {"faults": [], "shots": {k: {"score": v, "fix": ""} for k, v in next(scores).items()}}):
            job = omni_swarm.run(self.dir, {"goal": "x", "rounds": 1})
            self.assertTrue(job.over.wait(20))
        where = {x["id"]: x["x"] for x in omni.load(self.dir)["layers"]}
        self.assertEqual(where["a"], 77)   # better: kept
        self.assertNotEqual(where["b"], 77)   # worse: put back
        self.assertGreaterEqual(len({e["agent"] for e in omni.live(self.dir)["events"]} & set(omni_swarm.NAMES)), 2)
        omni_make._jobs.clear()

    def test_the_soundtrack_follows_what_happens_on_screen(self):
        import omni_sound

        self.board()
        home = self.dir / "omni" / "renders" / "box"
        home.mkdir(parents=True)
        (home / "scene.json").write_text(json.dumps({"reveal": {"type": "voxels", "from": 0, "to": 1}, "objects": [{"id": "x", "light_up": {"from": 1.2, "to": 1.6}}]}), encoding="utf-8")
        self.act({"op": "add", "layer": {"type": "video", "id": "v", "src": "omni/renders/box/box.mp4", "start": 2, "end": 4}})
        heard = {(e["kind"], e["at"]) for e in omni_sound.events(omni.load(self.dir), self.dir)}
        self.assertLessEqual({("air", 2), ("grain", 2), ("hit", 3), ("wave", 3.2)}, heard | {("air", 2)} if ("whoosh", 2) in heard else heard)

    def test_the_track_is_mixed_to_the_level_platforms_want(self):
        import omni_sound
        from unittest import mock

        self.board()
        with mock.patch.object(omni_sound, "library", return_value=[]):   # nothing owned: every sound is made here
            made = omni_sound.place(self.dir, {})
            again = omni_sound.place(self.dir, {})
        self.assertAlmostEqual(made["loudness"]["lufs"], -14, delta=1)
        self.assertLessEqual(made["loudness"]["peak"], -1)
        self.assertEqual([x["id"] for x in omni.load(self.dir)["layers"] if x["type"] == "audio"], ["score"])
        self.assertEqual(again["problems"], [])

    def test_a_picture_is_refused_as_a_3d_object_and_an_empty_frame_is_said_first(self):
        import omni_make
        import omni_tools
        (self.dir / "logo.png").write_bytes(b"x")
        out = self.act({"op": "add", "layer": {"id": "m", "type": "model", "src": "logo.png"}})
        self.assertEqual(out["done"], 0)
        self.assertRegex(out["problems"][0], "studio_model.*studio_layers")
        made = self.act({"op": "add", "layer": {"id": "m", "type": "model", "src": "omni/models/a.json"}}, {"op": "set", "id": "m", "set": {"src": "logo.png"}},
                        {"op": "add", "layer": {"id": "p", "type": "image", "src": "logo.png"}})
        self.assertEqual(made["done"], 2)
        first = omni_tools.look(self.dir, wait=0)[0].splitlines()
        self.assertRegex(first[0], "^BLANK: layer m .*a.json does not exist")
        self.assertFalse(first[1].startswith("BLANK"))
        self.assertRegex(omni_tools.look(self.dir, wait=0)[0], "^NOTHING CHANGED .*look 2 .*BLANK")
        self.act({"op": "remove", "id": "m"})
        self.assertEqual(omni_make.look_first(self.dir), [])
        comp = omni.load(self.dir)   # a layer from before this rule
        comp["layers"].append(omni.clean_layer({"id": "old", "type": "model", "src": "logo.png"}, comp))
        omni._write(self.dir / omni.COMP, comp)
        self.assertIn("not a 3D object", omni_make.look_first(self.dir)[0])

    def test_an_earlier_story_is_kept_when_another_takes_its_place(self):
        import omni_make
        told = [("grey world asleep", "Flat"), ("one spark wakes", "A spark"), ("feathers gather slowly", "It forms"), ("the slogan over the stage", "We build what is next")]
        shots = [{"id": f"s{i}", "seconds": 3, "script": a, "on_screen": b, "visual": a} for i, (a, b) in enumerate(told)]
        self.assertNotIn("story_replaced", omni_make.story(self.dir, {"concept": "x", "shots": shots}, "Story"))
        self.assertNotIn("story_replaced", omni_make.story(self.dir, {"shots": [{"id": "s1", "on_screen": "Ignite"}, {"id": "s2", "animation": "slower"}]}, "Story"))
        other = omni_make.story(self.dir, {"shots": [{**s, "script": "mark turned around", "on_screen": "ACME", "visual": "mark turned around"} for s in shots]}, "Story")
        self.assertIn("video/storyboard.1.json", other["story_replaced"])
        self.assertIn("We build what is next", other["story_replaced"])
        self.assertEqual(json.loads((self.dir / "video" / "storyboard.1.json").read_text(encoding="utf-8"))["shots"][3]["on_screen"], "We build what is next")

    def test_an_agent_that_starts_afresh_is_told_where_the_film_stands(self):
        import omni_make
        self.assertEqual(omni_make.standing(self.dir), "")
        omni_make.story(self.dir, {"concept": "a spark wakes a grey world", "width": 2160, "height": 3840, "research": [{"note": "slogan", "source": "brand.md"}],
                                   "shots": [{"id": "s1", "seconds": 4, "visual": "grey world", "on_screen": "Flat"}]}, "Story")
        self.act({"op": "add", "layer": {"id": "title", "type": "text", "text": "Hi"}})
        said = omni_make.standing(self.dir)
        for part in ("2160x3840", "a spark wakes a grey world", "s1, 4 s: grey world | on screen: Flat", "title (text)", "brand.md", "not orders"):
            self.assertIn(part, said)
        from unittest import mock
        import claude_agent_engine as engine
        with mock.patch.dict(engine._DEPS, {"workspace": str(self.dir)}):
            self.assertIn("a spark wakes a grey world", engine._film_so_far())

    def test_pictures_that_went_through_the_users_drive_are_told(self):
        import omni_make
        self.assertIn("Do not use Google Drive", omni_make._brief([{"name": "a", "prompt": "x"}], "", "out", "16:9", []))
        self.assertEqual(omni_make._drive_used("Done. Downloading four storyboard files from your Drive"), "Downloading four storyboard files from your Drive")
        for fine in ("I did not use Google Drive.", "Saved on the D drive", "a long drive at night"):
            self.assertEqual(omni_make._drive_used(fine), "")

        def ask(brief, status=None, **kw):
            status("Downloading four storyboard files from your Drive")
            return "Saved."
        omni_make.story(self.dir, {"concept": "x", "shots": [{"id": "s1", "seconds": 3, "prompt": "a hill"}]}, "Story")
        job = omni_make.pictures(self.dir, {}, "Orion", ask=ask)
        job.over.wait(20)
        self.assertIn("PRIVACY", job.note)

    def test_a_lost_gemini_page_is_tried_once_more(self):
        import omni_make
        calls = []

        def ask(brief, **kw):
            calls.append(1)
            raise RuntimeError("Gemini app automation failed: COMError: (-2147220991)")
        omni_make.story(self.dir, {"concept": "x", "shots": [{"id": "s1", "seconds": 3, "prompt": "a hill"}]}, "Story")
        omni_make.pictures(self.dir, {}, "Orion", ask=ask).over.wait(20)
        self.assertEqual(len(calls), 2)

    def test_guide_lists_effects(self):
        self.assertIn("glow(amount, radius, threshold)", omni.guide())
        self.assertGreater(len(omni.effects()), 35)


if __name__ == "__main__":
    unittest.main()
