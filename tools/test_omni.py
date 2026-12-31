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
            self.assertEqual(self.act({"op": "add", "layer": {"type": kind, "src": "a.png", "id": kind}})["problems"], [], kind)
        self.assertEqual({x["type"] for x in omni.load(self.dir)["layers"]}, set(omni.TYPES))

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

    def test_guide_lists_effects(self):
        self.assertIn("glow(amount, radius, threshold)", omni.guide())
        self.assertGreater(len(omni.effects()), 35)


if __name__ == "__main__":
    unittest.main()
