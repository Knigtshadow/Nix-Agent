"""What Alpha knows about Blender, its script check, and liquids."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import blender_brain as bb  # noqa: E402
import omni_model  # noqa: E402


class Atlas(unittest.TestCase):
    def test_it_was_read_from_the_program(self):
        have = bb.atlas()["counts"]
        self.assertGreater(have["operator"], 2000)
        self.assertGreater(have["geometry node"] + have["shader node"] + have["compositor node"], 400)
        glass = bb.named("ShaderNodeBsdfGlass")
        self.assertIn("IOR", glass["in"])
        self.assertIn("FluidDomainSettings", {e["id"] for e in bb.entries()})

    def test_it_says_nothing_about_this_computer(self):
        text = bb.ATLAS.read_text(encoding="utf-8")
        self.assertNotIn(Path.home().name, text)
        self.assertNotRegex(text, r"at 0x[0-9A-F]{6}")

    def test_a_name_is_found_however_it_is_written(self):
        for said in ("BEVEL", "BevelModifier", "bevel"):
            self.assertEqual(bb.named(said)["name"], "Bevel")
        self.assertEqual(bb.named("bpy.ops.mesh.inset(thickness=1)")["id"], "mesh.inset")
        self.assertIsNone(bb.named("make it nice"))


class Asking(unittest.TestCase):
    def test_everyday_words_in_both_languages(self):
        if not bb.reader() or not bb._model():
            self.skipTest("the Blender reader is not installed")
        for said, right in (("make the sharp edges rounder", {"BEVEL", "mesh.bevel", "GeometryNodeMeshBevel"}), ("عايز ازاز شفاف", {"ShaderNodeBsdfGlass", "ShaderNodeBsdfPrincipled", "ShaderNodeBsdfRefraction"}),
                            ("camera should always look at the product", {"TRACK_TO", "DAMPED_TRACK", "LOCKED_TRACK"})):
            self.assertTrue(right & {e["id"] for e in bb.find(said, 5)}, said)

    def test_an_answer_is_short_and_has_real_names(self):
        said = bb.tell("BEVEL")
        self.assertIn('obj.modifiers.new("name", "BEVEL")', said)
        self.assertIn("segments", said)
        self.assertLess(len(said), 7000)

    def test_each_written_question_and_note_belongs_to_a_real_part(self):
        ids = {e["id"] for e in bb.entries()}
        self.assertEqual(set(bb.questions()) - ids, set())
        self.assertGreater(len(bb.notes()), 40)

    def test_the_exam_is_not_in_the_training(self):
        exam = {x["q"] for x in json.loads((ROOT / ".orion/brain/exams/blender_exam.json").read_text(encoding="utf-8"))["questions"]}
        learnt = {q for v in bb.questions().values() for lang in v for q in v[lang]} | {x["q"] for x in json.loads((bb.FOLDER / "practice.json").read_text(encoding="utf-8"))}
        self.assertEqual(exam & learnt, set())


class Scripts(unittest.TestCase):
    BAD = """import bpy
bpy.ops.mesh.primitive_cube_add(size=2, position=(0, 0, 0))
bpy.ops.mesh.primitive_sphere_add()
m = bpy.context.object.modifiers.new("b", "BEVEL")
m.segment = 3
k = bpy.context.object.modifiers.new(name="s", type="SUBDIVISION")
mat = bpy.data.materials.new("m")
b = mat.node_tree.nodes["Principled BSDF"]
b.inputs["Transmission"].default_value = 1
bpy.context.scene.render.engine = "BLENDER_EEVEE_NEXT"
bpy.context.scene.node_tree.nodes.clear()
"""

    def test_typical_mistakes_are_named_with_the_right_word(self):
        said = bb.check(self.BAD)
        for line, word in ((2, "location"), (3, "primitive_uv_sphere_add"), (5, "segments"), (6, "SUBSURF"), (9, "Transmission Weight"), (10, "BLENDER_EEVEE"), (11, "compositing_node_group")):
            self.assertTrue(any(s.startswith(f"line {line}:") and word in s for s in said), f"{line} {word}: {said}")

    def test_good_scripts_are_left_alone(self):
        for f in (ROOT / "tools" / "blender").glob("*.py"):
            self.assertEqual(bb.check(f.read_text(encoding="utf-8")), [], f.name)
        self.assertEqual(bb.check('import bpy\nclass A(bpy.types.Operator):\n    bl_idname = "mesh.my_box"\nbpy.ops.mesh.my_box()\nx = nodes.new("ShaderNodeMixShader")\nx.inputs["Fac"].default_value = 1\n'), [])

    def test_a_wrong_script_is_not_run(self):
        from unittest import mock

        import claude_agent_engine as engine

        with tempfile.TemporaryDirectory() as tmp:
            path, ran = Path(tmp) / "a.py", []
            path.write_text(self.BAD, encoding="utf-8")
            made = {}
            with mock.patch.object(engine, "_inside_workspace", lambda p: Path(p)), mock.patch.object(engine, "_local_tool", lambda name, about, schema, work: made.setdefault(name, work)):
                engine._build_studio_tools()
                from motion_studio import runner

                with mock.patch.object(runner, "run_script", lambda *a, **k: ran.append(a) or {"ok": True}):
                    with self.assertRaisesRegex(ValueError, "SUBSURF"):
                        made["blender_script"]({"script_path": str(path)})
                    self.assertEqual(ran, [])
                    made["blender_script"]({"script_path": str(path), "run_anyway": True})
                    self.assertEqual(len(ran), 1)

    def test_the_guide_is_a_studio_tool(self):
        import omni_tools

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "a.py").write_text(self.BAD, encoding="utf-8")
            self.assertIn("SUBSURF", omni_tools.run("blender_guide", {"check": "a.py"}, Path(tmp), None))
            self.assertIn("ShaderNodeBsdfGlass", omni_tools.run("blender_guide", {"ask": "ShaderNodeBsdfGlass"}, Path(tmp), None))
            self.assertIn("failed", omni_tools.run("blender_guide", {"check": "../x.py"}, Path(tmp), None))


class Liquids(unittest.TestCase):
    def test_a_liquid_gets_its_glass_floor_and_camera(self):
        job = {"background": "#102030", "objects": [{"id": "m", "type": "liquid", "liquid": "milk", "at": [3, 0, 3]}]}
        omni_model.sensible(job)
        by = {o["type"]: o for o in job["objects"]}
        self.assertEqual((by["cup"]["material"]["kind"], by["cup"]["physics"]), ("glass", "solid"))
        self.assertEqual(by["liquid"]["at"][:2], [0, 0])
        self.assertIn("floor", by)
        self.assertGreater(job["camera"]["at"][2], 2)

    def test_a_crashed_solver_is_tried_again_calmer(self):
        import io
        from unittest import mock

        runs = []

        class Died:
            returncode = 1

            def __init__(self, command, **_):
                runs.append(json.loads(Path(command[-1]).read_text(encoding="utf-8")))
                self.stdout = io.BytesIO(b"Error raised in extern\\mantaflow\\preprocessed\\conjugategrad.cpp\n")

            def poll(self):
                return 1

            def wait(self, timeout=None):
                return 1

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(omni_model.subprocess, "Popen", Died), mock.patch.object(omni_model, "blender", lambda: "blender"):
            spec = {"name": "s", "title": "S", "output": "film", "seconds": 1, "fps": 30, "quality": "draft", "background": "#102030", "objects": [{"id": "m", "type": "liquid", "liquid": "milk"}]}
            with self.assertRaisesRegex(ValueError, "could not build"):
                omni_model.scene(Path(tmp), spec, lambda *a: None)
        self.assertEqual([bool(r.get("calm")) for r in runs], [False, True])

    def test_milk_is_a_liquid_however_it_is_asked_for(self):
        import omni

        with tempfile.TemporaryDirectory() as tmp:
            omni.load(Path(tmp))
            for n, asked in enumerate(({"type": "milk"}, {"type": "pour", "shape": "milk"}, {"type": "liquid", "liquid": "milk"})):
                spec = omni_model.merged(Path(tmp), {"scene": {"name": f"s{n}", "objects": [{"id": "m", **asked}]}})
                self.assertEqual((spec["objects"][0]["type"], spec["objects"][0]["liquid"]), ("liquid", "milk"))

    def test_beans_are_still_beans(self):
        job = {"background": "#102030", "objects": [{"id": "b", "type": "pour", "shape": "bean"}, {"id": "bowl", "type": "bowl"}]}
        omni_model.sensible(job)
        self.assertEqual([o["type"] for o in job["objects"]][:2], ["pour", "bowl"])

    def test_what_a_real_run_sent_is_put_right(self):
        job = {"name": "milk_pour", "title": "Cold milk pour", "output": "film", "seconds": 4, "size": [540, 960], "background": "#0d0b09", "lights": "soft", "camera": {"lens": 50}, "objects": [
            {"id": "table", "type": "panel", "size": [14, 4, .2], "at": [0, 0, -1.1], "material": {"kind": "wood"}}, {"id": "glass", "type": "cup", "at": [0, 0, -.85]},
            {"id": "milk", "type": "liquid", "liquid": "milk", "into": "glass", "full": .98, "pour": False}, {"id": "spout", "type": "cylinder", "at": [0, 0, 2.4]}]}
        omni_model.sensible(job)
        by = {o["id"]: o for o in job["objects"]}
        self.assertEqual((by["table"]["type"], by["table"]["at"][2], by["table"]["material"]["kind"]), ("floor", -.85, "wood"))
        self.assertNotIn("spout", by)
        self.assertTrue("pour" not in by["milk"] and "full" not in by["milk"] and by["milk"]["to"] < 3.2)
        self.assertEqual(job["lights"], "softbox")
        half = 12 / 50 * (job["camera"]["at"][1] ** 2 + (job["camera"]["at"][2] - job["camera"]["look"][2]) ** 2) ** .5
        self.assertLess(job["camera"]["look"][2] - half, -.85 - .1)   # the foot of the glass is in the picture

    def test_a_still_glass_and_exact_numbers_stay(self):
        milk = {"id": "milk", "type": "liquid", "liquid": "milk", "full": .6, "pour": False}
        job = {"name": "still", "title": "A glass of milk", "output": "film", "seconds": 4, "background": "#102030", "objects": [dict(milk), {"id": "g", "type": "cup"}]}
        omni_model.sensible(job)
        self.assertEqual(job["objects"][0]["full"], .6)
        job = {"name": "milk_pour", "title": "pour", "output": "film", "seconds": 4, "background": "#102030", "objects": [{**milk, "exact": True}, {"id": "g", "type": "cup"}]}
        omni_model.sensible(job)
        self.assertIs(job["objects"][0]["pour"], False)

    def test_a_layer_is_added_however_it_is_written(self):
        import omni
        import omni_tools

        text = {"type": "text", "text": "PALE MORNING", "x": 270, "y": 700}
        for n, asked in enumerate(({"id": "n", "type": "add", "layer": text}, {"id": "n", **text}, {"op": "add", "layer": {"id": "n", **text}}, {"id": "n", "layer": text})):
            with tempfile.TemporaryDirectory() as tmp:
                omni.act(Path(tmp), [{"op": "comp", "width": 540, "height": 960, "seconds": 6, "fps": 30}])
                said = json.loads(omni_tools.run("studio_act", {"actions": [asked, {"type": "key", "id": "n", "prop": "opacity", "t": 1, "v": 1}]}, Path(tmp), None))
                self.assertEqual((said["done"], said["problems"], omni.load(Path(tmp))["layers"][0]["id"]), (2, [], "n"), n)
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIn('"op":"add"', json.loads(omni_tools.run("studio_act", {"actions": [{"id": "zz", "x": 3}]}, Path(tmp), None))["hint"])

    def test_a_longer_film_is_shown_whole(self):
        import omni
        import omni_make
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(omni_model, "tidy", lambda w: None):
            folder = Path(tmp)
            omni.act(folder, [{"op": "comp", "width": 540, "height": 960, "seconds": 6, "fps": 30}])

            def made(f, spec, step, cancelled=None):
                src = f / "omni" / "renders" / "s" / f"s-{spec['seconds']}.mp4"
                src.parent.mkdir(parents=True, exist_ok=True)
                src.write_bytes(b"x")
                return {"src": src.relative_to(f).as_posix(), "type": "video", "blend": "x.blend", "work": f}

            ends = []
            with mock.patch.object(omni_model, "scene", made):
                for seconds in (2.2, 4):
                    job = omni_make.scene(folder, {"scene": {"name": "s", "title": "S", "output": "film", "seconds": seconds, "background": "#102030", "objects": [{"id": "a", "type": "cube"}]}}, "T")
                    job.over.wait(20)
                    ends.append(omni.load(folder)["layers"][0]["end"])
            self.assertEqual(ends, [2.2, 4])

    def test_the_glass_stays_in_the_picture(self):
        """The scene of the second live film: a fixed look among the camera's moves, and a glass far outside the frame."""
        moves = [[0, [-1.2, -4.5, 1.9]], [2, [-.9, -4.1, 2]], [4, [-.6, -3.7, 2.2]], [6, [-.5, -3.6, 2.3]]]
        cam = omni_model._camera({"camera": {"lens": 60, "keys": {"at": moves, "lens": 60, "look": [[0, .4, .9]]}}})
        self.assertEqual((cam["keys"], cam["look"], cam["lens"]), ({"at": moves}, [0, .4, .9], 60))
        for bad in ([0, .4, .9], [[0, .4, .9]], 5, "x", [[0]], [[1, [1, 2]]], None):
            got = omni_model._camera({"camera": {"keys": {"look": bad}}})
            self.assertNotIn("look", got.get("keys") or {}, bad)
        things = [{"id": "table", "type": "floor"}, {"id": "glass", "type": "cup", "at": [0, 0, .9]}, {"id": "milk", "type": "liquid", "liquid": "milk", "into": "glass", "from": .4, "to": 2.8}]
        job = {"objects": things, "camera": cam, "size": [270, 480], "seconds": 6, "fps": 30, "output": "film"}
        did = omni_model.sensible(job)
        self.assertTrue(any("keeps the whole cup" in d for d in did), did)
        now, glass = job["camera"], next(o for o in job["objects"] if o["id"] == "glass")
        x, y, z = glass["at"]
        edge = [[x + a, y + b, z + c] for a in (-.4, .4) for b in (-.4, .4) for c in (0, .8)]
        for _, eye in now["keys"]["at"]:
            self.assertEqual(omni_model._in_picture(eye, now["look"], 60, (270, 480), edge), 1)
        self.assertFalse(any("keeps the whole" in d for d in omni_model.sensible(job)), "a good camera is left alone")
        kept = {**job, "camera": {**cam, "exact": True}}
        omni_model.sensible(kept)
        self.assertEqual(kept["camera"]["keys"]["at"], moves)

    def test_a_liquid_with_its_own_place_lands_in_the_cup(self):
        """Really built: a cup to one side, on a solid coaster, poured from a height of its own. The coffee used to float above the picture."""
        import re
        import subprocess

        try:
            program = omni_model.blender()
        except Exception as exc:  # noqa: BLE001
            self.skipTest(f"Blender is not installed: {exc}")
        spec = {"name": "c", "title": "C", "output": "film", "seconds": 2, "fps": 20, "quality": "draft", "background": "#101010", "only": [1.9], "size": [54, 96], "start": 0, "objects": [
            {"id": "table", "type": "floor"}, {"id": "coaster", "type": "cylinder", "at": [1, 0, .03], "scale": [.8, .8, .06], "physics": "solid"}, {"id": "cup", "type": "cup", "at": [1, 0, .06], "physics": "solid"},
            {"id": "milk", "type": "liquid", "liquid": "milk", "into": "cup", "from": 0, "to": 1.2, "fill": .7, "at": [1, 0, 3.6], "detail": 18}]}
        look = ("import bpy\nfor t in (10, 38):\n bpy.context.scene.frame_set(t); g = bpy.context.evaluated_depsgraph_get(); x = bpy.data.objects['milk'].evaluated_get(g)\n"
                " v = [x.matrix_world @ p.co for p in x.data.vertices]\n print('SEEN', min(p.x for p in v), max(p.x for p in v), max(p.z for p in v))\nprint('LOW', min(p.z for p in v))")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            made = omni_model.scene(folder, spec, lambda *a: None)
            out = subprocess.run([str(program), "--background", "--factory-startup", str(folder / made["blend"]), "--python-expr", look], capture_output=True, text=True, timeout=90).stdout
        (left, right, high), (_, _, level) = [[float(v) for v in m.split()] for m in re.findall(r"SEEN (.+)", out)]
        self.assertTrue(.5 < left < right < 1.5, (left, right))
        self.assertGreater(high, 3.3)      # the stream comes from above the picture, coaster or not
        self.assertTrue(.3 < level < .9, level)   # and ends up in the cup
        self.assertGreater(float(re.search(r"LOW (.+)", out)[1]), .065)   # nothing comes through the foot of the cup

    def test_blur_is_never_longer_than_the_thing_that_falls(self):
        import re
        import subprocess

        try:
            program = omni_model.blender()
        except Exception as exc:  # noqa: BLE001
            self.skipTest(f"Blender is not installed: {exc}")
        small = {"id": "bean", "type": "sphere", "scale": [.1, .1, .1], "keys": {"at": [[0, [0, 0, 6]], [.5, [0, 0, 0]], [1, [0, 0, 0]]]}}
        spec = {"name": "b", "title": "B", "output": "film", "seconds": 1, "fps": 20, "quality": "draft", "background": "#101010", "only": [.2], "size": [54, 96], "start": 0, "motion_blur": True,
                "objects": [{"id": "table", "type": "floor", "material": "wood"}, small]}
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            made = omni_model.scene(folder, spec, lambda *a: None)
            out = subprocess.run([str(program), "--background", "--factory-startup", str(folder / made["blend"]), "--python-expr", "import bpy; print('SHUTTER', bpy.context.scene.render.motion_blur_shutter)"],
                                 capture_output=True, text=True, timeout=90).stdout
        self.assertLess(float(re.search(r"SHUTTER (.+)", out)[1]), .2)

    def test_coffee_in_a_closed_cup_is_seen_from_higher_up(self):
        high = {}
        for kind in ("ceramic", "glass"):
            job = {"objects": [{"id": "t", "type": "floor"}, {"id": "cup", "type": "cup", "at": [0, 0, 0], "material": {"kind": kind}}, {"id": "c", "type": "liquid", "liquid": "coffee", "into": "cup", "from": 0, "to": 2}],
                   "camera": {"at": [0, -5, 1], "look": [0, 0, .6], "lens": 50}, "size": [1080, 1920], "seconds": 3, "fps": 30, "output": "film"}
            omni_model.sensible(job)
            high[kind] = job["camera"]["at"][2]
        self.assertGreater(high["ceramic"], high["glass"] + 1)

    def test_alpha_chooses_the_liquid(self):
        import alpha_story

        got = alpha_story.tool("milk pours into a tall glass")
        self.assertEqual(got["kind"], "liquid")
        self.assertIn('"type":"liquid"', got["tool"] if "tool" in got else json.dumps(got, ensure_ascii=False).replace("\\", ""))


if __name__ == "__main__":
    unittest.main()
