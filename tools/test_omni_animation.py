"""Easing, track mattes and motion blur in Omni Studio. Run: python tools/test_omni_animation.py"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import motion_check
import omni
import omni_export

ROOT = Path(__file__).resolve().parent.parent
TEXT, CLIP = {"type": "text", "id": "word", "text": "ORION"}, {"type": "shape", "id": "clip"}

# A small After Effects: just enough of its keyframe object to see what build.jsx asks for.
MOCK = """
const fs = require('fs'), src = fs.readFileSync(process.argv[1], 'utf8');
const from = src.indexOf('    function rgb('), to = src.indexOf('    // a vector shape layer');
class KeyframeEase { constructor(speed, influence) { if (influence < .1 || influence > 100) throw Error('influence ' + influence); this.speed = speed; this.influence = influence; } }
const KeyframeInterpolationType = { BEZIER: 'bezier', HOLD: 'hold' }, PropertyValueType = { TwoD: 2, ThreeD: 3 };
const { animate } = eval('(() => {' + src.slice(from, to) + 'return { animate }; })()');
const prop = spatial => ({ isSpatial: spatial, keys: [], ease: {}, kind: {}, tangent: 0,
  setValueAtTime(t, v) { this.keys.push([t, v]); }, nearestKeyIndex(t) { return this.keys.findIndex(k => k[0] === t) + 1; },
  setTemporalEaseAtKey(n, a, b) { this.ease[n] = [a, b]; }, setSpatialTangentsAtKey() { this.tangent++; }, setInterpolationTypeAtKey(n, a, b) { this.kind[n] = b; } });
const out = JSON.parse(process.argv[2]).map(([spatial, keys]) => { const p = prop(spatial); animate(p, keys); return { ease: p.ease, kind: p.kind, tangent: p.tangent }; });
console.log(JSON.stringify(out));
"""


class Animation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def act(self, *actions):
        return omni.act(self.dir, list(actions))

    def layer(self, name):
        return next(x for x in omni.load(self.dir)["layers"] if x["id"] == name)

    def keyed(self, keys, prop="x"):
        self.act({"op": "add", "layer": dict(TEXT)})
        return self.act({"op": "key", "id": "word", "prop": prop, "keys": keys})

    def test_every_ease_starts_and_ends_where_it_should(self):
        for name in omni.EASE_NAMES:
            self.assertAlmostEqual(omni.eased(0, name), 0, places=4, msg=name)
            self.assertAlmostEqual(omni.eased(1, name), 0 if name == "hold" else 1, places=4, msg=name)

    def test_the_usual_ease_is_after_effects_easy_ease(self):
        for i in range(21):
            self.assertAlmostEqual(omni.eased(i / 20), omni.eased(i / 20, [1 / 3, 0, 2 / 3, 1]), places=5)

    def test_old_keys_without_an_ease_move_as_before(self):
        self.keyed([[0, 0], [2, 100]])
        self.assertEqual(self.layer("word")["keys"]["x"], [[0, 0], [2, 100]])
        self.assertAlmostEqual(omni.along([[0, 0], [2, 100]], .5), 15.625)

    def test_an_ease_is_kept_and_a_wrong_one_is_named(self):
        self.keyed([[0, 0, "back"], [1, 100, [.2, 0, 0, 1]], [2, 0]])
        self.assertEqual(self.layer("word")["keys"]["x"], [[0, 0, "back"], [1, 100, [.2, 0, 0, 1]], [2, 0]])
        done = self.act({"op": "key", "id": "word", "prop": "x", "keys": [[0, 0, "zoomy"], [1, 1]]})
        self.assertIn("zoomy", json.dumps(done))
        self.assertEqual(self.layer("word")["keys"]["x"][0][2], "back")

    def test_hold_jumps_and_overshoot_passes_the_goal(self):
        self.assertEqual(omni.along([[0, 5, "hold"], [1, 9]], .99), 5)
        self.assertEqual(omni.along([[0, 5, "hold"], [1, 9]], 1), 9)
        self.assertGreater(max(omni.eased(i / 50, "back") for i in range(51)), 1.05)

    def test_the_screen_and_python_draw_the_same_curves(self):
        names = [*omni.EASE_NAMES, [.1, .9, .2, 1.4]]
        code = ("global.window={};const fs=require('fs');(0,eval)(fs.readFileSync(process.argv[1],'utf8'));"
                "console.log(JSON.stringify(JSON.parse(process.argv[2]).map(e=>Array.from({length:21},(_,i)=>window.OmniEngine.along([[0,0,e],[1,1]],i/20)))))")
        done = subprocess.run(["node", "-e", code, str(ROOT / "Frontend/js/omni-engine.js"), json.dumps(names)], capture_output=True, text=True, check=True)
        for name, row in zip(names, json.loads(done.stdout)):
            for i, value in enumerate(row):
                self.assertAlmostEqual(value, omni.along([[0, 0, name], [1, 1]], i / 20), places=5, msg=f"{name} at {i / 20}")

    def test_a_matte_is_set_cleared_and_never_dangles(self):
        self.act({"op": "add", "layer": dict(TEXT)}, {"op": "add", "layer": {**CLIP, "matte": "word", "matteBy": "luma"}})
        self.assertEqual((self.layer("clip")["matte"], self.layer("clip")["matteBy"]), ("word", "luma"))
        self.act({"op": "remove", "id": "word"})
        self.assertNotIn("matte", self.layer("clip"))

    def test_a_matte_cannot_be_itself_or_a_chain(self):
        self.act({"op": "add", "layer": dict(TEXT)}, {"op": "add", "layer": {**CLIP, "matte": "word"}}, {"op": "add", "layer": {"type": "solid", "id": "s"}})
        for bad in ({"id": "word", "set": {"matte": "word"}}, {"id": "s", "set": {"matte": "clip"}}, {"id": "word", "set": {"matte": "s"}}):
            self.act({"op": "set", **bad})
        self.assertNotIn("matte", self.layer("word"))
        self.assertNotIn("matte", self.layer("s"))

    def test_a_matte_does_not_count_as_covering_the_picture(self):
        self.act({"op": "add", "layer": {"type": "solid", "id": "s"}}, {"op": "add", "layer": {**CLIP, "matte": "s"}})
        self.assertFalse(motion_check._solid_paint(omni.load(self.dir), self.layer("s"), 1))

    def test_motion_blur_and_an_hour_are_kept(self):
        self.act({"op": "comp", "blur": 180, "seconds": 3600})
        self.assertEqual((omni.load(self.dir)["blur"], omni.load(self.dir)["seconds"]), (180, 3600))

    def test_a_clip_can_have_its_own_time_but_a_sound_cannot(self):
        self.act({"op": "add", "layer": {"type": "video", "id": "v", "src": "a.mp4"}}, {"op": "add", "layer": {"type": "audio", "id": "a", "src": "a.mp3"}})
        for name in "va":
            self.act({"op": "key", "id": name, "prop": "in", "keys": [[0, 0], [1, 3, "linear"], [2, 0]]})
        self.assertEqual(self.layer("v")["keys"]["in"], [[0, 0], [1, 3, "linear"], [2, 0]])
        self.assertEqual(self.layer("a")["keys"], {})

    def scene(self):
        return omni_export.to_after_effects(omni.load(self.dir), lambda s: Path(s))[0]

    def test_after_effects_gets_the_matte_blur_and_ease(self):
        self.keyed([[0, 0, "snap"], [1, 50]], "opacity")
        self.act({"op": "add", "layer": {**CLIP, "matte": "word"}}, {"op": "comp", "blur": 180})
        scene = self.scene()
        word, clip = (next(x for x in scene["layers"] if x["id"] == name) for name in ("word", "clip"))
        self.assertEqual(word["keys"]["opacity"][0], [0, 0, [.16, 1, .3, 1]])
        self.assertEqual((clip["matte"], clip["motionBlur"], scene["blur"]), ("word", True, 180))

    def test_what_after_effects_has_no_curve_for_is_sampled(self):
        self.keyed([[0, 0, "spring"], [1, 100]])
        keys = self.scene()["layers"][0]["keys"]["position"]
        self.assertGreater(len(keys), 10)
        self.assertGreater(max(k[1][0] for k in keys), 105)

    def test_the_after_effects_builder_sets_speed_and_influence(self):
        line, easy = [1 / 3, 1 / 3, 2 / 3, 2 / 3], [1 / 3, 0, 2 / 3, 1]
        cases = [[False, [[0, 0, line], [2, 100, easy]]], [False, [[0, 0, easy], [2, 100, easy]]], [True, [[0, [0, 0], line], [1, [30, 40], easy]]], [False, [[0, 0, "hold"], [1, 1, easy]]]]
        done = subprocess.run(["node", "-e", MOCK, str(ROOT / "tools/ae/build.jsx"), json.dumps(cases)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        steady, usual, path, hold = json.loads(done.stdout)
        self.assertAlmostEqual(steady["ease"]["1"][1][0]["speed"], 50, places=3)
        self.assertAlmostEqual(steady["ease"]["2"][0][0]["speed"], 50, places=3)
        self.assertAlmostEqual(usual["ease"]["1"][1][0]["speed"], 0, places=3)
        self.assertAlmostEqual(usual["ease"]["1"][1][0]["influence"], 33.333, places=2)
        self.assertAlmostEqual(path["ease"]["1"][1][0]["speed"], 50, places=3)
        self.assertEqual((path["tangent"], hold["kind"]["1"]), (2, "hold"))


if __name__ == "__main__":
    unittest.main()
