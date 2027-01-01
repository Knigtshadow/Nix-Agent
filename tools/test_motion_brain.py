"""The motion brain: reading briefs, training, advice and learning. Uses its own small knowledge, not the real files."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import motion_brain as brain  # noqa: E402
import motion_brain_schema as schema  # noqa: E402
import omni_tools  # noqa: E402
import studios  # noqa: E402


def style(name, mood, pace):
    return {"id": name, "name": name.title(), "name_ar": "نمط", "summary": schema.STYLES[name], "use_for": ["x"], "avoid_for": ["y"], "seconds": [10, 20],
            "shot_seconds": [1, 3], "palette": {"mood": mood, "background": "#000000", "text": "#ffffff", "accents": ["#ff0000"], "note": ""},
            "type": {"families": ["Inter"], "arabic_families": ["Cairo"], "hero_px": 200, "support_px": 56, "note": ""}, "type_recipes": ["word_pop"],
            "layout": ["centre"], "motion": {"ease": "out", "stagger_frames": 3, "transitions": ["wipe"], "note": ""}, "depth": "flat", "pace": pace,
            "sound": "minimal_pulse", "shots": [{"purpose": "hook", "seconds": 2, "what": "a"}] * 3, "pitfalls": ["none"], "sources": [{"title": "t", "url": "https://example.org"}]}


class Small(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        for item in (mock.patch.object(schema, "FOLDER", self.dir), mock.patch.object(brain, "MODEL", self.dir / "model.npz"),
                     mock.patch.object(brain, "LEARNED", self.dir / "learned.jsonl"), mock.patch.object(brain, "MEANINGS", self.dir / "meanings.npz"),
                     mock.patch.object(brain, "_meanings", {}), mock.patch.object(brain, "_meanings_from", ""), mock.patch.object(brain, "watched", lambda row: False), mock.patch.object(brain, "_loaded", None),
                     mock.patch.object(brain, "READER", self.dir / "reader.onnx"), mock.patch.object(brain, "READER_TOKENS", self.dir / "reader_tokens.json"),
                     mock.patch.object(brain, "MANIFEST", self.dir / "manifest.json"), mock.patch.object(brain, "_reader", None), mock.patch.object(brain, "_remembered", None),
                     mock.patch.dict(os.environ, ORION_MOTION_TRAIN="0")):
            item.start()
            self.addCleanup(item.stop)
        a = {"palette": "dark_luxury", "pace": "calm", "depth": "flat", "sound": "ambient_air", "recipe": "blur_rise", "job": "create", "kind": "promo_ad"}
        b = {"palette": "neon_night", "pace": "fast", "depth": "layered", "sound": "electronic_drive", "recipe": "glitch_hit", "job": "create", "kind": "gaming_montage"}
        briefs = [{"text": f"{w} perfume for elegant evenings", "lang": "en", "style": "luxury_minimal", **a} for w in ("rare", "gold", "quiet", "silk")]
        briefs += [{"text": f"{w} gaming tournament stream", "lang": "en", "style": "neon_cyber", **b} for w in ("epic", "night", "pro", "online")]
        briefs += [{"text": f"عطر فاخر {w}", "lang": "ar", "style": "luxury_minimal", **a} for w in ("للرجال", "للنساء", "جديد")]
        briefs += [{"text": f"بطولة العاب {w}", "lang": "ar", "style": "neon_cyber", **b} for w in ("كبيرة", "الليلة", "اونلاين")]
        briefs += [{"text": f"fix the python {w}", "lang": "en", "job": "not_video"} for w in ("script", "error", "import", "server", "test")]
        briefs += [{"text": f"make the title {w}", "lang": "en", "job": "fix_change"} for w in ("bigger", "smaller", "red", "slower", "higher")]
        self.write("briefs_a", {"briefs": briefs})
        self.write("styles_a", {"styles": [style("luxury_minimal", "dark_luxury", "calm"), style("neon_cyber", "neon_night", "fast")]})

    def write(self, name, data):
        (self.dir / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


class BrainTests(Small):
    def test_arabic_spellings_read_the_same(self):
        self.assertEqual(brain.tokens("الأسعارُ"), brain.tokens("اسعار"))
        self.assertEqual(brain.tokens("مدرسة"), brain.tokens("المدرسه"))

    def test_nothing_is_said_without_a_model(self):
        self.assertEqual(brain.advise("a perfume reel"), "")

    def test_trains_and_chooses_in_both_languages(self):
        self.assertTrue(brain.train()["saved"])
        self.assertEqual(brain.predict("an elegant perfume")["style"][0][0], "luxury_minimal")
        self.assertEqual(brain.predict("بطولة العاب")["style"][0][0], "neon_cyber")
        self.assertEqual(brain.predict("!!!"), {})
        said = brain.advise("an elegant perfume")
        self.assertIn("luxury_minimal", said)
        self.assertIn("brand files", said)

    def test_type_animation_is_safe_for_arabic_and_says_how_keys_count(self):
        def recipe(name, arabic):
            return {"id": name, "name": name, "feel": "f", "best_for": ["x"], "arabic": arabic, "how": "h", "omni": {"anim": "fade", "keys": {"scale": [[0, 90], [1, 100]]}}}
        self.write("typography", {"recipes": [recipe("blur_rise", "no"), recipe("word_pop", "word")]})
        brain.train()
        self.assertIn("- blur_rise", brain.advise("an elegant perfume"))
        self.assertIn("add its start", brain.advise("an elegant perfume"))
        said = brain.advise("عطر فاخر")
        self.assertNotIn("- blur_rise", said)
        self.assertIn("- word_pop", said)

    def test_a_worse_model_is_not_kept(self):
        brain.train()
        before = brain.MODEL.read_bytes()
        with mock.patch.object(brain, "watched", lambda row: row["text"].startswith("rare")), mock.patch.object(brain, "fit", return_value={**brain._model(), "styleb0": brain._model()["styleb0"] + 99 * (brain.np.arange(40) == 9),
                                                           "styleb1": brain._model()["styleb1"] + 99 * (brain.np.arange(40) == 9),
                                                           "styleb2": brain._model()["styleb2"] + 99 * (brain.np.arange(40) == 9)}):
            self.assertFalse(brain.train()["saved"])
        self.assertEqual(brain.MODEL.read_bytes(), before)

    def test_a_correction_changes_the_choice(self):
        brain.train()
        self.assertEqual(brain.predict("rare perfume")["style"][0][0], "luxury_minimal")
        for _ in range(3):
            brain.learn("rare perfume for gamers", "neon_cyber")
        brain.train()
        self.assertEqual(brain.predict("rare perfume for gamers")["style"][0][0], "neon_cyber")
        with self.assertRaises(ValueError):
            brain.learn("a brief", "no_such_style")

    def test_damaged_files_never_stop_a_chat(self):
        brain.train()
        (self.dir / "styles_a.json").write_text("{broken", encoding="utf-8")
        brain.LEARNED.write_text('{"text": 1\n[]\n', encoding="utf-8")
        self.assertEqual(brain.advise("an elegant perfume"), "")
        self.assertEqual(brain.learned(), [])
        with mock.patch.object(brain, "advise", side_effect=RuntimeError):
            self.assertEqual(studios._direction("a reel"), "")

    def test_the_studio_tools_reach_it(self):
        brain.train()
        self.assertIn("neon_cyber", omni_tools.run("studio_brain", {"find": "neon_cyber"}, self.dir, None))
        self.assertIn("Saved", omni_tools.run("studio_learn", {"brief": "a loud reel", "style": "neon_cyber"}, self.dir, None))
        self.assertIn("failed", omni_tools.run("studio_learn", {"brief": "a loud reel", "style": "x"}, self.dir, None))
        self.assertNotIn("studio_brain", omni_tools.CHANGES)
        self.assertIn("studio_learn", omni_tools.CHANGES)
        self.assertEqual({s["function"]["name"] for s in omni_tools.schemas()}, set(omni_tools.NAMES))

    def test_new_videos_get_direction_and_edits_do_not(self):
        with mock.patch.object(brain, "advise", return_value="DIRECTION"):
            self.assertIn("DIRECTION", studios.brief("make a promo video for a perfume"))
            self.assertNotIn("DIRECTION", studios.brief("trim the footage in this video"))
            self.assertNotIn("DIRECTION", studios.brief("fix the login page"))


class JobAndSafetyTests(Small):
    def fake_reader(self, style_at=0, meaning=(1.0, 0.0)):
        said = []
        for head, labels in brain.HEADS.items():
            row = brain.np.zeros(len(labels), brain.np.float32)
            row[style_at if head == "style" else 0] = 9
            said.append(row)
        session = mock.Mock(run=mock.Mock(return_value=(brain.np.array([meaning], brain.np.float32), brain.np.concatenate(said)[None])))
        words = mock.Mock(encode=mock.Mock(return_value=mock.Mock(ids=[0, 5, 2])))
        return mock.patch.object(brain, "_reader", (session, words, {}))

    def test_other_work_gets_no_video_advice_and_a_fix_no_new_look(self):
        brain.train()
        self.assertEqual(brain.advise("fix the python script error"), "")
        said = brain.advise("make the title bigger")
        self.assertIn("Change only what was asked", said)
        self.assertNotIn("Style:", said)

    def test_a_changed_reader_file_is_refused(self):
        brain.train()
        brain.READER.write_bytes(b"not the file that was made")
        brain.READER_TOKENS.write_text("{}", encoding="utf-8")
        brain.write_manifest({"reader.onnx": "0" * 64, "reader_tokens.json": "0" * 64, "heads": {h: len(x) for h, x in brain.HEADS.items()}})
        self.assertEqual(brain.reader(), ())
        self.assertEqual(brain.predict("an elegant perfume")["style"][0][0], "luxury_minimal")   # the light reader goes on alone

    def test_a_good_reader_file_that_was_changed_is_refused_by_its_checksum(self):
        opened = mock.Mock(side_effect=lambda *a, **k: mock.Mock())
        runtime = mock.Mock(InferenceSession=opened)
        brain.READER.write_bytes(b"weights")
        brain.READER_TOKENS.write_text("{}", encoding="utf-8")
        brain.write_manifest({p.name: brain.digest(p) for p in (brain.READER, brain.READER_TOKENS)} | {"heads": {h: len(x) for h, x in brain.HEADS.items()}})
        with mock.patch.dict(sys.modules, {"onnxruntime": runtime, "tokenizers": mock.Mock()}):   # everything opens, so only the checksum can refuse
            self.assertEqual(len(brain._open_reader()), 3)
            opened.reset_mock()
            brain.READER.write_bytes(b"weightz")
            self.assertEqual(brain._open_reader(), ())
            opened.assert_not_called()

    def test_meanings_are_kept_for_the_next_start_and_dropped_with_the_reader(self):
        topic = {"id": "x", "name": "Ease in", "area": "keyframes_graphs"}
        with self.fake_reader(), mock.patch.object(brain, "manifest", return_value={"reader.onnx": "a"}):
            brain.nearest("smooth", [topic], 1)
            self.assertTrue(brain.MEANINGS.is_file())
            brain._meanings.clear()
            brain._meanings_from = ""
            brain._load_meanings()
            self.assertEqual(len(brain._meanings), 1)
        with mock.patch.object(brain, "manifest", return_value={"reader.onnx": "b"}):
            brain._load_meanings()
            self.assertEqual(brain._meanings, {})

    def test_a_model_holding_code_or_other_shapes_is_refused(self):
        brain.np.savez(brain.MODEL, rare=brain.np.array([{"a": 1}], dtype=object))
        self.assertIsNone(brain._model())
        brain.np.savez(brain.MODEL, rare=brain.np.zeros(3), seeds=1)
        self.assertIsNone(brain._model())

    def test_both_readers_vote_and_a_correction_counts_at_once(self):
        brain.train()
        with self.fake_reader(style_at=5):
            self.assertEqual(brain.predict("something new")["style"][0][0], list(schema.STYLES)[5])
            brain.learn("something new", "neon_cyber", kind="wedding")
            said = brain.predict("something new")
            self.assertEqual((said["style"][0][0], said["kind"][0][0]), ("neon_cyber", "wedding"))

    def test_secrets_are_not_remembered_and_labels_are_checked(self):
        for text in ("reel with api_key: abc123secret", "ad for card 4111 1111 1111 1111"):
            with self.assertRaises(ValueError):
                brain.learn(text, "neon_cyber")
        with self.assertRaises(ValueError):
            brain.learn("a brief", kind="no_such_kind")
        self.assertIn("Saved", brain.learn("our wedding film", kind="wedding"))
        self.assertEqual(brain.learned(), [{"text": "our wedding film", "kind": "wedding"}])

    def test_orders_to_the_agent_are_not_part_of_the_brief(self):
        for brief, order in (("ريل لمطعم مشويات، دخان ونار.", "متنفذش حاجة ومتغيرش أي ملف: قولي بس الستايل."), ("A reel for a grill.", "Don't change any files, just tell me the style.")):
            self.assertEqual(brain.brief_only(f"{brief} {order}"), brief)
        for wish in ("make the title bigger. don't change the music", "متغيرش المزيكا وكبر العنوان", "just tell me your plan", "create a files icon animation", "nobody gets our app. so just show it being used, fast"):
            self.assertEqual(brain.brief_only(wish), wish)

        self.assertEqual(brain.brief_only("I can film my hands, just tell me which angles"), "I can film my hands")

    def test_an_unsure_type_pick_is_left_out(self):
        def recipe(name):
            return {"id": name, "name": name, "feel": "f", "best_for": ["x"], "arabic": "word", "how": "h", "omni": {"anim": "fade"}}
        self.write("typography", {"recipes": [recipe(n) for n in ("word_pop", "glitch_hit")]})
        brain.train()
        said = brain.predict("an elegant perfume")
        for sure, shown in ((.3, False), (.9, True)):
            with mock.patch.object(brain, "predict", return_value=said | {"recipe": [("glitch_hit", sure), ("word_pop", .05)]}):
                text = brain.advise("an elegant perfume")
            self.assertIn("- word_pop ", text)   # the style's own
            self.assertEqual("- glitch_hit " in text, shown)

    def test_very_long_or_hidden_text_is_cut_and_cleaned(self):
        self.assertLessEqual(len(brain.tidy("a" * 10 ** 6)), brain.LONGEST)
        self.assertEqual(brain.tidy("a\u202eb\x00c\n d"), "a b c d")


if __name__ == "__main__":
    unittest.main()
