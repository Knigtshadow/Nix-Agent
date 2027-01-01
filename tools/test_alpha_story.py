"""Orion Alpha's writer, its choice of tool, and the real physics behind it."""
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha_story as story  # noqa: E402
import motion_brain  # noqa: E402
import omni  # noqa: E402
import omni_make  # noqa: E402
import omni_tools  # noqa: E402
import video_gates as gates  # noqa: E402

COFFEE = "Make a 20 second 3D promo reel for a small coffee roastery called Ember & Oak: beans fall, collide and pile up in a copper bowl, then steam rises"
SWEETS = "اعمل ريل 15 ثانية لمحل حلويات اسمه سكر: الشوكولاتة بتقع في طبق وبعدين الحلو بيتجمع ويظهر اللوجو"


def shot(i, **more):
    return {"id": f"s{i}", "seconds": 3, "visual": f"{['A walnut', 'The iron press', 'A paper bag'][i % 3]} number {i} stands on a slate bench, low side light, {['close', 'from above', 'far'][i % 3]}",
            "animation": "it turns", "on_screen": "", "script": "", **more}


class Brief(unittest.TestCase):
    def test_the_users_events_are_the_shots(self):
        self.assertEqual(story.events(COFFEE), ["beans fall", "beans collide and pile up in a copper bowl", "steam rises"])
        self.assertEqual(len(story.events(SWEETS)), 2)
        self.assertEqual(story.events("Make a promo for my gym"), [])
        self.assertEqual(story.events("Make a dark video, add captions, and export it as reel.mp4"), [])

    def test_the_brand_keeps_its_spelling(self):
        for text, name in ((COFFEE, "Ember & Oak"), (SWEETS, "سكر"), ("A video for Nova Watch. Make it dark.", "Nova Watch"), ("A reel for Instagram", ""), ("make a promo for my gym", "")):
            self.assertEqual(story.brand(text), name)

    def test_the_time_is_the_users_and_the_opening_is_short(self):
        plan = story.plan(COFFEE, 20)
        self.assertAlmostEqual(sum(s for _, s in plan), 20, delta=.3)
        self.assertLessEqual(plan[0][1], 3)
        self.assertIn("Ember & Oak", plan[-1][0])

    def test_alphas_direction_follows_the_brief_not_the_style(self):
        said = motion_brain.advise(COFFEE)
        self.assertIn("beans collide and pile up in a copper bowl", said)
        self.assertNotRegex(said, r"(?i)character (?:drops|jumps|leans)|waves")
        self.assertNotIn("says wood", said)   # Oak is a name
        self.assertIn("copper", said)


class Editor(unittest.TestCase):
    def board(self, *shots, **more):
        return {"concept": "A bean wants to rest but the heat will not let it, so it becomes the drink.", "shots": list(shots), "research": [], **more}

    def test_what_the_user_asked_for_and_nobody_shows(self):
        said = story.faults(self.board(shot(0), shot(1), shot(2, on_screen="Ember & Oak")), COFFEE)
        self.assertTrue(any("steam rises" in x for x in said))
        good = self.board(shot(0, visual="Dark coffee beans fall past the lens into black, warm side light"), shot(1, visual="The beans collide and pile up in a hammered copper bowl, low lens"),
                          shot(2, visual="Steam rises from the full bowl against a dark wall, lit from behind", on_screen="Ember & Oak"))
        self.assertEqual(story.faults(good, COFFEE), [])
        self.assertEqual(story.score(good, COFFEE), 100)

    def test_invented_facts_need_a_source(self):
        board = self.board(shot(0), shot(1, script="Trusted by 12,000 customers"), shot(2))
        self.assertTrue(any("12,000" in x for x in story.faults(board, "a promo")))
        board["research"] = [{"note": "12,000 customers, from the yearly report", "source": "report.pdf"}]
        self.assertFalse(any("12,000" in x for x in story.faults(board, "a promo")))
        self.assertTrue(any("award" in x for x in story.faults(self.board(shot(0), shot(1, on_screen="Award-winning taste")), "a promo")))

    def test_worn_words_long_speech_and_a_mood_instead_of_a_picture(self):
        said = " ".join(story.faults(self.board(shot(0, on_screen="Elevate your mornings"), shot(1, script="word " * 20), shot(2, visual="beautiful cinematic scene")), "a promo"))
        for part in ("could sell anything", "20 spoken words in 3s", "is a mood"):
            self.assertIn(part, said)

    def test_one_shot_does_not_fill_a_short_film(self):
        self.assertTrue(any("long for one shot" in x for x in story.faults(self.board(shot(0), shot(1, seconds=8), shot(2)), "a promo")))

    def test_the_studio_passes_it_on(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        gates.begin(folder, COFFEE)
        gates.begin(folder, "continue")
        said = omni_make.story(folder, {"concept": "x", "shots": [shot(0), shot(1, visual="Beans fall and pile up in a copper bowl on slate")]}, "T")
        self.assertTrue(any("steam rises" in x for x in said["script_editor_sends_back"]))
        self.assertIn("physics", said["make_with"]["s1"])


    def test_the_editor_stops_after_two_rounds(self):
        """A real run sent the same story seven times to please it."""
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        gates.begin(folder, "Make a 7 second 3D promo reel for a coffee roastery called Ember & Oak: beans fall, collide and pile up in a copper bowl, then steam rises")
        said = [omni_make.story(folder, {"concept": "x", "shots": [shot(i, id=f"s{i}", seconds=3) for i in range(3)]}, "T") for _ in range(3)]
        self.assertTrue(any("asked for 7s" in x for x in said[0]["script_editor_sends_back"]))
        self.assertFalse([w for w in said[0]["weak"] if w.startswith(("Length", "Layers", "Artwork"))], said[0]["weak"])
        self.assertNotIn("script_editor_sends_back", said[2])
        self.assertEqual((said[2]["weak"], said[2]["missing"]), ([], []))
        self.assertIn("Build the first shot now", said[2]["story_stands"])
        step = next(x for x in gates.steps(folder) if x["key"] == "story")   # the two must never disagree: one said stop, the other waited for a source
        self.assertEqual(step["missing"], [])
        gates.begin(folder, "Make the reel again but 10 seconds, with a blue bowl")
        self.assertIn("script_editor_sends_back", omni_make.story(folder, {"concept": "x", "shots": [shot(0, id="s0")]}, "T"))


    def test_a_model_that_forgets_the_shots_does_not_stop_the_film(self):
        """A real run sent title, concept and style ten times without one shot."""
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        gates.begin(folder, "Make a 7 second 3D promo reel for a coffee roastery called Ember & Oak: beans fall, collide and pile up in a copper bowl, then steam rises")
        kept, story.room = story.room, lambda *a, **k: {"best": {}}   # nobody answers: the user's own events are used
        try:
            with self.assertRaisesRegex(ValueError, "No shots arrived: only title, concept.*beans fall"):
                omni_make.story(folder, {"title": "T", "concept": "c"}, "T")
            said = omni_make.story(folder, {"title": "T", "concept": "c"}, "T")
        finally:
            story.room = kept
        self.assertEqual((len(said["story"]), said["total_seconds"]), (4, 7))
        self.assertIn("build them", said["written_for_you"])
        self.assertEqual(gates.refuse("studio_blender", {"scene": {"objects": [{}]}}, folder), "")


class Tools(unittest.TestCase):
    def test_a_stream_of_beans_is_not_a_liquid(self):
        self.assertEqual(story.tool("A short stream of small dark beans falls from a single point above the bowl")["kind"], "impact")
        self.assertEqual(story.tool("milk pours over the coffee beans in a slow stream")["kind"], "liquid")

    def test_plain_cases(self):
        for text, kind in (("coffee beans fall into a bowl and pile up", "impact"), ("milk pours into the coffee", "liquid"), ("a silk sheet slides off the car", "cloth"), ("steam rises from a cup of tea", "vapour"),
                           ("حبوب القهوة بتقع في الطبق وتتكوم", "impact"), ("علم بيرفرف في الهوا", "cloth"), ("بخار طالع من الكوباية", "vapour")):
            self.assertEqual(story.tool(text)["kind"], kind, text)

    def test_flat_films_stay_in_layers(self):
        self.assertIn("studio_act", story.tool("a ball falls and bounces", flat=True)["tool"])

    def test_what_is_simulated_needs_no_guide_picture(self):
        self.assertFalse(story.tool("beans fall into a bowl and pile up")["picture"])
        self.assertTrue(story.tool("the old city of Cairo from above at sunset")["picture"])

    def test_another_reader_or_a_broken_file_leaves_the_plain_words(self):
        kept, story._kept = story._kept, None
        real = story.MODEL
        try:
            story.MODEL = "not-there.npz"
            self.assertEqual(story.chances("beans fall"), [])
            self.assertEqual(story.tool("beans fall into a bowl")["kind"], "impact")
        finally:
            story.MODEL, story._kept = real, kept

    def test_the_exam_was_never_learned_from(self):
        learned = {story.plain(r["text"]) for r in story.shots_known()}
        for name in ("shots_exam.json",):
            path = motion_brain.schema.FOLDER.parent / "exams" / name
            if path.is_file():
                self.assertFalse(learned & {story.plain(r["text"]) for r in json.loads(path.read_text(encoding="utf-8"))["shots"]})


class Room(unittest.TestCase):
    """The writers' room with pretended writers: no network."""

    def film(self, n, lines):
        return {"title": f"Film {n}", "concept": f"Bean {n} wants rest but the heat comes, so it becomes the drink", "shots": [{"seconds": 3, "visual": v, "on_screen": w} for v, w in lines]}

    def test_the_film_that_shows_the_brief_wins_and_is_corrected_once(self):
        good = [("Dark coffee beans fall past the lens into black, warm side light", ""), ("The beans collide and pile up in a hammered copper bowl, low lens", ""), ("Steam rises from the full bowl against a dark wall, lit from behind", "Ember & Oak")]
        poor = [("beautiful cinematic scene", "Elevate your day"), ("A modern amazing shot", "Loved by 5,000 people")]
        calls = []

        def ask(system, user, warm):
            calls.append(system)
            if "creative director" in system:
                return {"order": re.findall(r"^(film-\d+):", user, re.M), "why": "", "fix": ""}   # a judge who likes whatever comes first
            return self.film(1, good) if "the physics" in system else self.film(2, poor) if "the turn" in system else {}

        found = story.room(COFFEE, 20, 6, ask=ask)
        self.assertEqual((found["best"]["angle"], found["writers"]), ("the physics", 2))
        self.assertEqual(found["left"], [])
        self.assertIn("physics", found["best"]["shots"][1]["make_with"])
        self.assertIn("Ember & Oak", story.told(found))
        self.assertLessEqual(len(calls), 10)   # the free service allows 50 requests a minute

    def test_nobody_answers(self):
        said = story.told(story.room(COFFEE, 20, 3, ask=lambda *a: {}))
        self.assertIn("Write it yourself", said)

    def test_a_sloppy_answer_is_still_read(self):
        self.assertEqual(story._json('Sure!\n{"title": "The "last" bean", "shots": ["one", "two",],}'), {"title": "The 'last' bean", "shots": ["one", "two"]})
        self.assertEqual(story._json("no json here"), {})

    def test_it_is_one_tool_call(self):
        kept, story.room = story.room, lambda *a, **k: {"best": {}, "others": [], "why": "", "fix": "", "scores": {}, "seconds": 0}
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        try:
            self.assertIn("Write it yourself", omni_tools.run("studio_swarm", {"task": "ideas", "goal": COFFEE, "seconds": 20}, folder, lambda url: ""))
        finally:
            story.room = kept


class Looking(unittest.TestCase):
    """What an agent sees while the studio window is closed. Each of these sent a real run in circles."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.addCleanup(setattr, omni_make, "lines", omni_make.lines)

    def film(self, name="a"):
        import cv2
        import numpy as np

        path = self.folder / "omni" / "renders" / "s" / f"{name}.mp4"
        path.parent.mkdir(parents=True, exist_ok=True)
        out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (64, 96))
        for i in range(20):
            out.write(np.full((96, 64, 3), i * 12, np.uint8))
        out.release()
        return path.relative_to(self.folder).as_posix()

    def test_a_render_that_ends_during_the_wait_is_news_once(self):
        picture = self.folder / "omni" / "renders" / "s" / "p.png"
        picture.parent.mkdir(parents=True, exist_ok=True)
        picture.write_bytes(b"x")
        omni.act(self.folder, [{"op": "comp", "width": 64, "height": 96, "seconds": 2}, {"op": "add", "layer": {"id": "v", "type": "image", "src": "omni/renders/s/p.png", "start": 0, "end": 2}}], "T")
        omni_make.lines = lambda f: ["Blender s: 5 of 20 done, working."]
        said, sheet = omni_tools.look(self.folder, wait=.1)
        self.assertNotIn("Nothing moves", said)
        self.assertIn("still rendering; that is not a fault", said)
        omni.act(self.folder, [{"op": "set", "id": "v", "type": "video", "src": self.film()}], "T")
        omni_make.lines = lambda f: ["Blender s: 20 of 20 done, finished."]
        said, sheet = omni_tools.look(self.folder, wait=.1)
        self.assertNotIn("NOTHING CHANGED", said)
        if omni.load(self.folder)["layers"][0]["type"] == "video":
            self.assertTrue(sheet and sheet.is_file())
            self.assertIn("six moments", said)
        self.assertIn("NOTHING CHANGED", omni_tools.look(self.folder, wait=.1)[0])

    def test_a_film_gives_six_moments(self):
        sheet = omni_tools.film_sheet(self.folder, {"layers": [{"type": "video", "src": self.film()}]})
        self.assertGreater(sheet.stat().st_size, 1000)
        self.assertIsNone(omni_tools.film_sheet(self.folder, {"layers": [{"type": "text"}]}))


class StageHand(unittest.TestCase):
    """What the studio puts right before a physics scene is rendered. This is the scene a real model wrote, with its real slips."""

    def scene(self, **bowl):
        return {"background": "#0a0908", "objects": [{"id": "floor", "type": "floor", "at": [0, 0, 0]}, {"id": "bowl", "type": "bowl", "at": [0, 0, .35], "material": "copper", **bowl},
                {"id": "beans", "type": "pour", "shape": "bean", "count": 140, "size": [.05, .09], "at": [0, -1.6, 5.5], "area": 1.1, "from": .8, "to": 4.2}, {"id": "steam", "type": "steam", "at": [0, 0, 1.4], "size": [1.6, 4]}]}

    def test_the_slips_are_put_right_and_said(self):
        import omni_model

        job = self.scene()
        said = " ".join(omni_model.sensible(job))
        floor, bowl, beans, steam = job["objects"]
        self.assertEqual((bowl["at"], bowl["physics"], beans["at"][:2]), ([0, 0, 0], "solid", [0, 0]))
        self.assertGreater(beans["size"][0], .07)
        self.assertEqual(beans["material"]["color"], "#3b1d0e")
        self.assertAlmostEqual(steam["from"], 3.9)
        self.assertLess(steam["at"][2], .5)
        self.assertTrue(floor["material"]["color"].startswith("#"))
        for part in ("stands on the floor", "into the middle", "so they fill"):
            self.assertIn(part, said)

    def test_the_camera_sees_into_the_bowl(self):
        import omni_model

        low, free, good = self.scene(), self.scene(), self.scene()
        low["camera"], good["camera"] = {"at": [0, -6, .5], "lens": 55}, {"at": [0, -7, 4], "lens": 55}
        for job in (low, free, good):
            omni_model.sensible(job)
        self.assertGreater(low["camera"]["at"][2], 2.5)
        self.assertGreater(free["camera"]["at"][2], 1.5)
        self.assertEqual(good["camera"]["at"], [0, -7, 4])
        bare = self.scene()
        bare["objects"], bare["camera"] = bare["objects"][1:], {"orbit": 18}
        omni_model.sensible(bare)
        self.assertEqual((bare["objects"][-1]["type"], bare["objects"][-1]["at"][2], bare["camera"]["orbit"]), ("floor", .35, 18))
        self.assertGreater(bare["camera"]["at"][2], 1.5)

    def test_a_good_scene_and_an_exact_one_are_left_alone(self):
        import omni_model

        good = {"camera": {"at": [0, -7.5, 4.5]}, "objects": [{"id": "f", "type": "floor", "material": "wood"}, {"id": "b", "type": "bowl", "at": [0, 0, 0], "scale": 3.2, "physics": "solid"},
                            {"id": "p", "type": "pour", "count": 140, "size": [.3, .38], "at": [0, 0, 4.2], "area": .9, "material": "clay"}]}
        before = json.dumps(good)
        self.assertEqual((omni_model.sensible(good), json.dumps(good)), ([], before))
        job = {**self.scene(exact=True), "camera": {"at": [0, -7, .4], "exact": True}}
        job["objects"][2]["exact"] = job["objects"][3]["exact"] = True
        self.assertEqual(omni_model.sensible(job), [])
        self.assertEqual(job["objects"][2]["at"], [0, -1.6, 5.5])

    def test_a_camera_object_and_a_closed_bowl(self):
        """A real run wrote both, and the broken object then failed every later try."""
        import omni_model

        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        objects = [{"id": "b", "type": "bowl", "profile": [[.02, 0], [1, .32], [.62, .78], [.05, .8]]}, {"id": "p", "type": "pour", "at": [0, 0, 4]}]
        spec = omni_model.merged(folder, {"scene": {"name": "x", "objects": [*objects, {"id": "cam", "type": "camera", "keys": {"at": [[0, [0, -9, 4]], [3, [0, -8, 3]]]}}]}})
        self.assertEqual(([o["id"] for o in spec["objects"]], spec["camera"]["keys"]["at"][1][0]), (["b", "p"], 3))
        self.assertIn("closed over the top", " ".join(omni_model.sensible(spec)))
        spec = omni_model.merged(folder, {"scene": {"name": "x", "objects": objects, "camera": {"at": [[0, [0, -9, 4]], [3, [0, -8, 3]]]}}})
        self.assertEqual(spec["camera"]["at"], [0, -9, 4])
        saved = (folder / "omni/renders/x/scene.json").read_text(encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "no type"):
            omni_model.merged(folder, {"scene": {"name": "x", "objects": [{"id": "q", "type": "sun"}]}})
        self.assertEqual((folder / "omni/renders/x/scene.json").read_text(encoding="utf-8"), saved)
        spec = omni_model.merged(folder, {"scene": {"name": "x", "objects": [{"id": "m", "type": "ball"}, {"id": "n", "type": "mug"}]}})
        self.assertEqual(([o["type"] for o in spec["objects"][2:]], spec["kept_objects"]), (["sphere", "cup"], ["b", "p"]))

    def test_a_scene_without_physics_only_gets_its_floor(self):
        import omni_model

        job = {"background": "#101010", "objects": [{"type": "floor"}, {"id": "v", "type": "vase", "at": [0, 0, .5]}, {"id": "t", "type": "text", "text": "HI"}, {"broken": 1, "at": "x", "scale": "y"}]}
        self.assertEqual(omni_model.sensible(job), [])
        self.assertEqual(job["objects"][1]["at"], [0, 0, .5])


def _blender() -> bool:
    try:
        import omni_model

        return bool(omni_model.blender())
    except Exception:  # noqa: BLE001
        return False


@unittest.skipUnless(_blender(), "Blender is not installed")
class Physics(unittest.TestCase):
    def build(self, objects, **more):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        omni.act(folder, [{"op": "comp", "width": 320, "height": 320, "seconds": 2, "fps": 24}], "T")
        import omni_model

        job = omni_model.merged(folder, {"scene": {"name": "p", "seconds": 2, "fps": 24, "quality": "draft", "background": "#101010", "only": [1.9], "objects": objects, **more}})
        return folder, omni_model.scene(folder, job, lambda *a: None)

    def test_poured_things_land_in_the_bowl(self):
        folder, made = self.build([{"id": "f", "type": "floor"}, {"id": "b", "type": "bowl", "scale": 3, "physics": "solid", "material": "copper"},
                                   {"id": "beans", "type": "pour", "count": 30, "size": [.3, .36], "at": [0, 0, 2.6], "area": .8, "to": .7}])
        self.assertTrue((folder / made["src"]).is_file())
        self.assertFalse([n for n in made["notes"] if "fell out" in n], made["notes"])
        self.assertTrue([n for n in made["notes"] if "a frame here" in n])   # how long the whole film will take

    def test_what_nothing_holds_is_reported(self):
        _, made = self.build([{"id": "c", "type": "cube", "physics": "fall"}])
        self.assertTrue([n for n in made["notes"] if "fell out of the scene" in n], made["notes"])

    def test_cloth_and_a_pushed_ball(self):
        folder, made = self.build([{"id": "f", "type": "floor"}, {"id": "ball", "type": "sphere", "at": [0, 0, .6], "physics": "solid"}, {"id": "sheet", "type": "plane", "at": [0, 0, 1.6], "scale": 2, "physics": {"type": "cloth"}},
                                   {"id": "hit", "type": "sphere", "at": [-3, 0, 1], "scale": .4, "physics": {"type": "fall", "push": [3, 0, 2]}}], physics={"wind": [4, 0, 0]})
        self.assertTrue((folder / made["src"]).is_file())


if __name__ == "__main__":
    unittest.main()
