"""From a flat picture to lit 3D: the layers, the forms, the materials and Orion Alpha's choice of them. Run: python tools/test_picture_to_3d.py"""
import json
import re
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha_look  # noqa: E402
import motion_brain  # noqa: E402
import omni_model  # noqa: E402
import omni_tools  # noqa: E402
import picture_layers  # noqa: E402

HERE = Path(__file__).resolve().parent


def drawing(path: Path, size: int = 400) -> None:
    """Two shaded shapes on a clear ground: a ball and a leaf with a sharp point."""
    y, x = np.mgrid[0:size, 0:size].astype(np.float32) / size
    ball = ((x - .28) ** 2 + (y - .5) ** 2) ** .5 < .18
    leaf = (np.abs(y - .5) < .14 * np.clip((.95 - x) / .4, 0, 1)) & (x > .55)
    shade = 90 + 140 * (1 - y) + 25 * np.sin(x * 90)
    pic = np.zeros((size, size, 4), np.uint8)
    pic[ball], pic[leaf] = (40, 60, 220, 255), (60, 200, 90, 255)
    pic[..., :3] = (pic[..., :3] * (shade[..., None] / 255)).astype(np.uint8)
    path.write_bytes(cv2.imencode(".png", pic)[1].tobytes())


class PictureTo3D(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name).resolve()
        drawing(self.dir / "two.png")

    def tearDown(self):
        self.temp.cleanup()

    def test_every_object_gets_its_layer_and_maps(self):
        sheet = picture_layers.split(self.dir / "two.png", self.dir / "out")
        self.assertEqual(len(sheet["layers"]), 2)
        for layer in sheet["layers"]:
            stem = Path(layer["file"]).stem
            shapes = {k: cv2.imread(str(self.dir / "out" / f"{stem}-{k}.png"), cv2.IMREAD_UNCHANGED) for k in ("color", "height", "normal", "rough")}
            self.assertEqual(len({v.shape[:2] for v in shapes.values()}), 1)
            self.assertEqual(shapes["height"].dtype, np.uint16)
            clear = shapes["color"][..., 3]
            self.assertEqual(int(shapes["height"][clear < 5].max()), 0)   # nothing sticks out where there is no object
            self.assertGreater(int(shapes["height"].max()), 40000)
        ball = min(sheet["layers"], key=lambda x: x["box"][0])
        self.assertLess(ball["object"]["at"][0], 0)   # left in the picture, left in the scene
        self.assertTrue((self.dir / "out" / "background.png").is_file())

    def test_a_point_stays_sharp(self):
        sheet = picture_layers.split(self.dir / "two.png", self.dir / "out")
        leaf = max(sheet["layers"], key=lambda x: x["box"][0])
        self.assertGreater(leaf["box"][0] + leaf["box"][2], .925)   # the tip was drawn to .95

    def test_bad_pictures_and_boxes_are_refused(self):
        (self.dir / "no.png").write_bytes(b"not a picture")
        for src, parts in (("no.png", None), ("two.png", [{"name": "a", "box": [0, 0, float("nan"), 1]}]), ("two.png", [{"name": "a"}]), ("two.png", [{"box": [2, 2, 1, 1]}])):
            with self.assertRaises(ValueError):
                picture_layers.split(self.dir / src, self.dir / "out", parts)

    def test_the_tool_stays_in_the_project(self):
        for src in ("../x.png", "C:/Windows/x.png", "two.txt", ""):
            self.assertIn("studio_layers failed", omni_tools.run("studio_layers", {"src": src}, self.dir, None))
        said = omni_tools.run("studio_layers", {"src": "two.png", "name": "../../up"}, self.dir, None)
        made = json.loads(said.splitlines()[0])
        self.assertTrue((self.dir / made["folder"]).resolve().is_relative_to(self.dir))
        for o in made["objects"]:
            self.assertEqual(set(omni_model._maps(self.dir, o["src"])), {"color", "height", "normal", "rough"})
        self.assertIn("studio_layers", omni_tools.CHANGES)   # it writes files, so it asks like the others

    def test_an_agent_that_only_writes_files_can_ask_for_it(self):
        with omni_tools.Desk(self.dir) as desk:
            (desk.box / "cut.json").write_text('{"layers": "two.png"}', encoding="utf-8")
            answer, clock = desk.box / "cut.txt", threading.Event()
            for _ in range(100):
                if answer.is_file() and not answer.read_text("utf-8").startswith("Working"):
                    break
                clock.wait(.2)
            self.assertIn('"type": "form"', answer.read_text("utf-8"))

    def test_a_picture_that_is_not_a_layer_says_what_to_do(self):
        with self.assertRaisesRegex(ValueError, "studio_layers"):
            omni_model._maps(self.dir, "two.png")
        with self.assertRaises(ValueError):
            omni_model._maps(self.dir, "../two.png")

    def test_a_look_at_moments_does_not_shorten_the_film(self):
        with mock.patch.object(omni_model.omni, "load", lambda folder: {"seconds": 4, "fps": 24, "width": 2160, "height": 3840}):
            thing = {"objects": [{"id": "a", "type": "cube"}]}
            self.assertEqual(omni_model.merged(self.dir, {"name": "x", "only": [1], **thing})["only"], [1])
            self.assertNotIn("only", omni_model.merged(self.dir, {"name": "x", **thing}))
            self.assertEqual(omni_model.merged(self.dir, {"name": "y", **thing})["size"], [1080, 1920])
            self.assertEqual(omni_model.merged(self.dir, {"name": "z", "full_size": True, **thing})["size"], [2160, 3840])

    def test_moments_come_side_by_side(self):
        omni_model._side_by_side([self.dir / "two.png"] * 3, self.dir / "row.png")
        self.assertEqual(cv2.imread(str(self.dir / "row.png")).shape[:2], (400, 400 * 3 + 24))

    def test_outlines_close_up(self):
        """Every edge of a form belongs to exactly two faces, in every shape a pixel grid can make."""
        code = (HERE / "blender" / "omni_forms.py").read_text("utf-8").replace("import bpy\n", "")
        space: dict = {}
        exec(compile(code, "omni_forms", "exec"), space)  # noqa: S102 - our own file, without Blender
        alpha = cv2.GaussianBlur(np.random.default_rng(3).random((40, 50)).astype(np.float32), (0, 0), 1.1)
        alpha = (alpha - alpha.min()) / np.ptp(alpha)
        points, faces, solid = space["outline"](alpha, alpha)
        front = [tuple(f) for group in faces for f in group]
        back = [tuple(i + len(points) if i < solid else i for i in f)[::-1] for f in front]
        seen: dict = {}
        for f in front + back:
            for a, b in zip(f, f[1:] + f[:1]):
                seen[(a, b)] = seen.get((a, b), 0) + 1
        self.assertTrue(all(n == 1 and seen.get((b, a)) == 1 for (a, b), n in seen.items()))

    def test_every_material_it_names_exists(self):
        looks = set(re.findall(r'^    "(\w+)": \("#', (HERE / "blender" / "omni_looks.py").read_text("utf-8"), re.M))
        named = {m for family in alpha_look.MATERIALS.values() for m in family[:3]} | set(alpha_look.NAMED)
        self.assertEqual(named - looks, set())
        self.assertEqual({x for x in looks if x not in omni_model.SCENES}, set())   # and the guide tells the agent about all of them

    def test_the_users_word_wins(self):
        lines = alpha_look.look_lines("teaser for sneakers, no gold, chrome and leather")
        self.assertIn("chrome for the hero, leather beside it", lines[0])
        self.assertNotIn("gold", lines[0])
        self.assertIn("satin_gold", alpha_look.look_lines("عايز لوجو دهب يلف")[0])
        self.assertNotIn("satin_gold", alpha_look.look_lines("video at golden hour on the beach")[0].split(" for the hero")[0].split("says")[-1] if "says" in alpha_look.look_lines("video at golden hour on the beach")[0] else "")
        self.assertIn('"lights":"golden_hour"', " ".join(alpha_look.look_lines("video at golden hour on the beach")))

    def test_flat_when_asked(self):
        self.assertIn("flat", alpha_look.look_lines("a flat design explainer for a bank")[0])
        self.assertEqual(alpha_look.look_lines("poster for a jazz night", "swiss_editorial", "poster"), [])
        self.assertTrue(alpha_look.look_lines("3D poster for a jazz night", "swiss_editorial", "poster"))

    def test_another_reader_makes_it_quiet_not_wrong(self):
        with mock.patch.object(alpha_look, "_reader", lambda: "another"):
            self.assertEqual(alpha_look.choose("perfume launch"), {})
            self.assertIn("one hero material", alpha_look.look_lines("perfume launch")[0])

    def test_learned_briefs_are_not_exam_briefs(self):
        words = lambda t: set(re.findall(r"\w+", t.lower()))
        exam = [words(r["text"]) for f in ("briefs_test", "briefs_test2") for group in motion_brain.schema.load(f).values() if isinstance(group, list) for r in group if isinstance(r, dict) and r.get("text")]
        self.assertGreater(len(exam), 400)
        for r in alpha_look.rows():
            mine = words(r["text"])
            self.assertFalse(any(len(mine & e) / len(mine | e) > .45 for e in exam), r["text"])

    def test_it_is_in_the_plan(self):
        plan = motion_brain.advise("3D promo video for a new perfume, elegant")
        self.assertIn("Material:", plan)
        self.assertIn("studio_layers", plan)


if __name__ == "__main__":
    unittest.main()
