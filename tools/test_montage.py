"""Run: python tools/test_montage.py"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_tools
import montage


def clip(path: Path, seconds: float, low: int, hz: int, fps: int = 30) -> None:
    """Every frame has its own grey: low + its number. The sound is one steady tone."""
    media_tools.run("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=black:s=128x72:r={fps}:d={seconds},format=gray,geq=lum={low}+N",
                    "-f", "lavfi", "-i", f"sine=f={hz}:d={seconds}:r=48000", "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path))


def greys(path: Path) -> np.ndarray:
    raw = media_tools.run("ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "gray", "-")
    return np.frombuffer(raw, np.uint8).reshape(-1, 72, 128)[:, 20:50, 40:80].mean((1, 2))


def tone(path: Path, hz: int, start: float, long: float = .1) -> float:
    x = montage._heard(path, start, long)[:, 0]
    return float(np.abs(np.dot(x, np.exp(-2j * np.pi * hz * np.arange(len(x)) / montage.RATE))) / len(x))


class Montage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.dir = Path(cls.tmp.name)
        clip(cls.dir / "a.mp4", 3, 30, 440)
        clip(cls.dir / "b.mp4", 3, 130, 1000)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def film(self, scenes, name="film.json", **more):
        path = self.dir / name
        path.write_text(json.dumps({"width": 128, "height": 72, "fps": 30, "kind": "reel", "scenes": scenes, **more}), encoding="utf-8")
        return path

    def test_a_cut_is_exact_to_the_frame(self):
        done = montage.build(self.film([{"src": "a.mp4", "in": .5, "out": 1.5}, {"src": "b.mp4", "in": 1, "out": 2}], "cut.json"))
        seen = greys(Path(done["film"]))
        self.assertEqual(len(seen), 60)
        first = greys(self.dir / "a.mp4")[15:45]
        second = greys(self.dir / "b.mp4")[30:60]
        self.assertLess(np.abs(seen - np.concatenate([first, second])).max(), 1.0)

    def test_a_dissolve_overlaps_and_mixes(self):
        done = montage.build(self.film([{"src": "a.mp4", "out": 1}, {"src": "b.mp4", "out": 1, "join": "dissolve", "over": .5}], "soft.json"))
        seen = greys(Path(done["film"]))
        self.assertEqual(len(seen), 45)
        self.assertLess(seen[14], 60)
        self.assertTrue(60 < seen[22] < 130, seen[22])
        self.assertGreater(seen[31], 140)

    def test_a_dip_goes_through_black(self):
        done = montage.build(self.film([{"src": "b.mp4", "out": 1}, {"src": "b.mp4", "out": 1, "join": "dip", "over": .3}], "dip.json"))
        seen = greys(Path(done["film"]))
        self.assertEqual(len(seen), 60)
        self.assertLess(seen[30], 25)
        self.assertGreater(seen[10], 130)

    def test_the_sound_leads_and_trails_the_cut(self):
        straight = Path(montage.build(self.film([{"src": "a.mp4", "out": 1}, {"src": "b.mp4", "in": 1, "out": 2}], "s.json"))["film"])
        lead = Path(montage.build(self.film([{"src": "a.mp4", "out": 1}, {"src": "b.mp4", "in": 1, "out": 2, "lead": .5}], "j.json"))["film"])
        tail = Path(montage.build(self.film([{"src": "a.mp4", "out": 1, "tail": .5}, {"src": "b.mp4", "in": 1, "out": 2}], "l.json"))["film"])
        self.assertGreater(tone(lead, 1000, .8), 20 * tone(straight, 1000, .8))
        self.assertGreater(tone(tail, 440, 1.05), 20 * tone(straight, 440, 1.05))

    def test_changing_one_scene_keeps_the_others(self):
        scenes = [{"src": "a.mp4", "in": i / 2, "out": i / 2 + .5} for i in range(5)]
        self.assertEqual(montage.build(self.film(scenes, "kept.json"))["rendered_again"], 5)
        scenes[2]["out"] = 1.4
        done = montage.build(self.film(scenes, "kept.json"))
        self.assertEqual((done["rendered_again"], done["kept"]), (1, 4))
        montage.build(self.film(scenes[:1], "other.json"))   # another film in the same folder
        self.assertEqual(montage.build(self.film(scenes, "kept.json"))["rendered_again"], 0)

    def test_music_goes_down_under_speech(self):
        clip(self.dir / "m.mp4", 3, 30, 2000)
        path = Path(montage.build(self.film([{"src": "a.mp4", "out": 1, "volume": 0}, {"src": "b.mp4", "out": 1, "say": True}, {"src": "a.mp4", "in": 1, "out": 3, "volume": 0}],
                                            "music.json", music={"src": "m.mp4", "volume": 1}))["film"])
        self.assertGreater(tone(path, 2000, .3), 1.8 * tone(path, 2000, 1.5))

    def test_what_is_wrong_is_said(self):
        for scene, word in (({"src": "none.mp4"}, "no file"), ({"src": "a.mp4", "in": 2, "out": 1}, "after in"), ({"src": "a.mp4", "join": "star"}, "join must"), ({"src": "a.mp4", "in": "x"}, "number")):
            with self.assertRaisesRegex(ValueError, word):
                montage.read(self.film([scene], "bad.json"))
        said = montage.check(self.film([{"src": "a.mp4", "in": 0, "out": 1}, {"src": "b.mp4", "in": .1, "out": 1, "lead": .5}], "early.json"))["objections"]
        self.assertTrue(any("cannot start" in s for s in said), said)

    def test_the_film_cannot_overwrite_its_own_scene(self):
        with self.assertRaisesRegex(ValueError, "another name"):
            montage.build(self.film([{"src": "a.mp4", "out": 1}], "a.json"))

    def test_an_even_row_of_shots_is_called_a_slideshow(self):
        self.assertTrue(any("slideshow" in s for s in montage.rhythm([1.5] * 10, "reel")))
        self.assertEqual(montage.rhythm([1.1, .7, .6, 1.2, 2.0, .9, 1.4, .8, 1.7], "reel"), [])

    def test_its_own_plans_have_no_objections(self):
        for kind, seconds in (("reel", 15), ("reel", 30), ("ad", 30), ("explainer", 75), ("documentary", 1200), ("film", 5400)):
            made = montage.plan(kind, seconds)
            self.assertAlmostEqual(made["seconds"], seconds, delta=seconds * .05, msg=kind)
            self.assertEqual(montage.rhythm([s["seconds"] for s in made["shots"]], kind, [s["size"] for s in made["shots"]]), [], f"{kind} {seconds}")

    def test_many_joins_do_not_drift_from_the_sound(self):
        path = montage.build(self.film([{"src": "ab"[i % 2] + ".mp4", "in": i / 30, "out": i / 30 + .5} for i in range(40)], "many.json"))["film"]
        raw = media_tools.run("ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "packet=pts_time", "-of", "csv=p=0", path).decode()
        times = sorted(float(x.strip(",")) for x in raw.split())
        self.assertEqual(len(times), 600)
        self.assertLess(max(abs(t - i / 30) for i, t in enumerate(times)), .001)

    def test_cuts_are_found_in_a_finished_video(self):
        done = montage.build(self.film([{"src": "a.mp4", "out": 1}, {"src": "b.mp4", "in": 1.5, "out": 3}, {"src": "a.mp4", "out": .5}], "found.json"))
        found = montage.check(Path(done["film"]))
        self.assertAlmostEqual(found["seconds"], 3, delta=.1)
        self.assertEqual(found["shots"], 3)

    def ball(self, name, x, y=36, size=12):
        media_tools.run("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=black:s=128x72:r=30:d=2,format=gray,geq=lum='if(lt(hypot(X-{x},Y-{y}),{size}),235,16)'",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(self.dir / name))

    def seams(self, *scenes):
        return montage.seams(montage.read(self.film(list(scenes), "seams.json")))

    def test_an_eye_sent_across_a_fast_cut_is_said(self):
        self.ball("left.mp4", 18), self.ball("right.mp4", 110), self.ball("near.mp4", 34, 40, 18)
        said = self.seams({"src": "left.mp4", "out": 1}, {"src": "right.mp4", "out": 1})
        self.assertTrue(len(said) == 1 and "across a fast cut" in said[0], said)
        self.assertEqual(self.seams({"src": "left.mp4", "out": 1}, {"src": "near.mp4", "out": 1}), [])

    def test_a_jump_cut_is_said_but_a_running_take_is_not(self):
        self.ball("same.mp4", 60)
        said = self.seams({"src": "same.mp4", "out": .5}, {"src": "same.mp4", "in": 1.2, "out": 1.9})
        self.assertTrue(len(said) == 1 and "jump" in said[0], said)
        self.assertEqual(self.seams({"src": "same.mp4", "out": 1}, {"src": "same.mp4", "in": 1, "out": 2}), [])

    def test_the_loudness_can_be_chosen(self):
        loud = lambda **more: float(np.sqrt(np.mean(montage._heard(Path(montage.build(self.film([{"src": "a.mp4"}, {"src": "b.mp4"}], "loud.json", **more))["film"]), 1, 3) ** 2)))
        self.assertAlmostEqual(20 * np.log10(loud() / loud(loudness=-23)), 9, delta=1.5)
        with self.assertRaisesRegex(ValueError, "loudness"):
            montage.read(self.film([{"src": "a.mp4"}], "bad.json", loudness=3))


if __name__ == "__main__":
    unittest.main()
