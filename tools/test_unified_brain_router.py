"""Tests for tools/unified_brain_router.py.

    python tools/test_unified_brain_router.py            run every test
    python tools/test_unified_brain_router.py measure    print accuracy and warm latency as JSON

The messages were written for this file. SEEN was written before the router's first run and then used to find general faults;
FRESH was written after the last rule change and scored once, so it is the fairer number.
"""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import unified_brain_router as router  # noqa: E402

SEEN = [
    # motion, English
    ("motion", "make a 20 second teaser for our new running shoes"),
    ("motion", "I need an animated logo intro with a deep bass hit"),
    ("motion", "cut my podcast recording into three vertical clips with captions"),
    ("motion", "the title in the second shot is too small, make it bigger and hold it longer"),
    ("motion", "turn this product photo into a moving 3D scene"),
    ("motion", "export it for TikTok, 9:16, under 50 MB"),
    ("motion", "which ease feels best for a luxury perfume reveal?"),
    ("motion", "wedding highlights film, slow and warm, with our song"),
    ("motion", "grade this footage teal and orange"),
    ("motion", "add a whoosh on every cut and lower the music under the voice"),
    # motion, Arabic
    ("motion", "اعمل لي اعلان قصير لمطعم مشويات"),
    ("motion", "عايز ريل سريع لعربية جديدة على موسيقى تراب"),
    ("motion", "حرك اللوجو بتاعنا وخليه يلمع في الآخر"),
    ("motion", "قص الفيديو ده وحط عليه ترجمة عربي"),
    ("motion", "خلي المشهد الأول أبطأ شوية"),
    ("motion", "فيلم قصير عن جدي بصور قديمة"),
    # coder, English
    ("coder", "the login endpoint returns 500 when the password field is empty"),
    ("coder", "write unit tests for the payment module"),
    ("coder", "refactor utils.py, it has three copies of the same function"),
    ("coder", "why does this SQL query take 9 seconds?"),
    ("coder", "add a dark mode toggle to the settings page in React"),
    ("coder", "TypeError: cannot read properties of undefined (reading 'map')"),
    ("coder", "set up a GitHub Actions workflow that builds and signs the installer"),
    ("coder", "review this pull request for security holes"),
    ("coder", "the video player component crashes when I press pause, fix the null pointer"),
    ("coder", "migrate the users table to add a phone column"),
    # coder, Arabic
    ("coder", "البرنامج بيقفل لوحده لما افتح صفحة الاعدادات، صلح المشكلة"),
    ("coder", "اكتب دالة بايثون تحسب عدد الكلمات في ملف"),
    ("coder", "عايز اربط الموقع بقاعدة بيانات"),
    ("coder", "راجع الكود ده وقول لي فيه ثغرات ولا لأ"),
    ("coder", "السيرفر بيرجع خطأ 404 على كل الطلبات"),
    ("coder", "حدث المكتبات في package.json من غير ما تكسر البناء"),
    # both
    ("both", "write a Remotion component that animates our logo over five seconds"),
    ("both", "python script that burns captions into every clip in a folder"),
    ("both", "build an After Effects jsx script that makes a kinetic typography reel"),
    ("both", "use blender python to render a spinning perfume bottle"),
    ("both", "code a GLSL shader transition for my promo video"),
    ("both", "اكتب سكريبت بايثون يعمل مونتاج تلقائي لمقاطع الفيديو"),
    ("both", "اعمل انيميشن للعنوان بكود جافاسكريبت في hyperframes"),
    ("both", "fix the bug in my ffmpeg script, then render the reel again"),
    # none, English
    ("none", "hi, how are you today?"),
    ("none", "what is the capital of Peru?"),
    ("none", "write an email to my landlord about the broken heater"),
    ("none", "give me a recipe for lentil soup"),
    ("none", "translate this sentence into French: the sky is blue"),
    ("none", "summarise this contract in five points"),
    ("none", "thanks, that is perfect"),
    # none, Arabic
    ("none", "صباح الخير"),
    ("none", "ايه افضل وقت ازور فيه اسوان؟"),
    ("none", "اكتب رسالة شكر لمدير المدرسة"),
    ("none", "كام سعر الدولار النهارده؟"),
    ("none", "لخص لي المقال ده في ثلاث نقاط"),
]

FRESH = [
    ("motion", "our bakery opens on Friday, I want something eye catching for stories"),
    ("motion", "sync the cuts to the beat drop at second twelve"),
    ("motion", "make the text bounce in letter by letter"),
    ("motion", "I filmed my trip to Dahab, turn it into a two minute travel movie"),
    ("motion", "remove the background noise from the interview clip"),
    ("motion", "can you make the ending less abrupt?"),
    ("motion", "explainer about how vaccines work, flat cartoon look, 60 seconds"),
    ("motion", "اعمل تيزر لتطبيق توصيل طلبات مدته عشر ثواني"),
    ("motion", "غير لون العنوان للدهبي وخليه يدخل من الشمال"),
    ("motion", "محتاج فيديو تهنئة بالعيد لشركتنا"),
    ("motion", "صدر الفيديو بجودة عالية لليوتيوب"),
    ("motion", "ضيف موسيقى هادية تحت صوت المعلق"),
    ("coder", "my app freezes whenever two users save at the same time"),
    ("coder", "rename getUser to fetchUser everywhere in the project"),
    ("coder", "explain what this function does: def f(x): return x and f(x-1)"),
    ("coder", "add rate limiting to the public API"),
    ("coder", "the build fails on Windows but passes on Linux"),
    ("coder", "compress uploaded images before saving them to the server, in Node.js"),
    ("coder", "create a tool that lists unused dependencies"),
    ("coder", "the animation library import breaks our TypeScript build"),
    ("coder", "اعمل اختبارات للوحدة المسؤولة عن الدفع"),
    ("coder", "ليه التطبيق بطيء لما يكون فيه بيانات كتير؟"),
    ("coder", "ضيف زر تسجيل خروج في الواجهة"),
    ("coder", "حول السكريبت ده من بايثون لجافاسكريبت"),
    ("both", "write JavaScript that animates a bar chart race and exports it as mp4"),
    ("both", "build a tool in Python that cuts silence out of my videos"),
    ("both", "create a React component for an animated countdown intro in our promo"),
    ("both", "generate the manim code for a video about the Pythagorean theorem"),
    ("both", "اكتب كود بلندر يحرك الكاميرا حوالين العربية لإعلان"),
    ("both", "عايز برنامج بايثون يقطع الفيديوهات الطويلة لريلز"),
    ("none", "who won the world cup in 2022?"),
    ("none", "help me plan a birthday dinner for eight people"),
    ("none", "what should I wear to a job interview?"),
    ("none", "recommend a good film to watch tonight"),
    ("none", "my back hurts after running, any advice?"),
    ("none", "write a poem about autumn"),
    ("none", "احسب لي ١٥٪ من ٢٤٠٠"),
    ("none", "عايز نصايح عشان انام بدري"),
    ("none", "ترجم الجملة دي للانجليزي: الجو جميل"),
    ("none", "اشرح لي الفرق بين القهوة التركي والاسبريسو"),
]
# What Orion Alpha and the word lists still get wrong is listed by `measure`. The floors sit a little under the measured scores
# (SEEN 52 of 52, FRESH 26 of 40 on its one blind run, 27 of 40 since), so they fail when routing gets worse.


def misses(rows):
    out = []
    for want, text in rows:
        said = router.route(text)
        if said.route != want:
            out.append({"text": text, "want": want, "got": said.route, "confidence": said.confidence, "reasons": list(said.reasons)})
    return out


class Routing(unittest.TestCase):
    def test_accuracy(self):
        self.assertGreaterEqual(len(SEEN) - len(misses(SEEN)), 50)
        self.assertGreaterEqual(len(FRESH) - len(misses(FRESH)), 26)

    def test_every_answer_is_complete(self):
        for _, text in SEEN[::7]:
            said = router.route(text)
            self.assertIn(said.route, ("motion", "coder", "both", "none"))
            self.assertTrue(0 < said.confidence <= 1 and said.reasons)
            self.assertEqual(said.readers, {"motion": ("light", "deep"), "coder": ("light", "deep")})
            self.assertEqual(said.degraded, {})
            self.assertEqual(set(said.labels), {"motion": {"motion"}, "coder": {"coder"}, "both": {"motion", "coder"}, "none": set()}[said.route])
            json.dumps(said.to_dict())

    def test_same_message_same_answer(self):
        for _, text in SEEN[::9]:
            first = router.route(text)
            for _ in range(15):
                self.assertEqual(router.route(text), first)

    def test_nothing_to_read(self):
        for text in ("", "   ", None):
            self.assertEqual(router.route(text).route, "none")
        for text in ("؟!", "\u200b", "👍"):   # no words is not a broken brain
            said = router.route(text)
            self.assertEqual((said.route, said.degraded), ("none", {}), repr(text))

    def test_long_message(self):
        self.assertEqual(router.route("fix the bug in parser.py " * 5000).route, "coder")

    def test_layer2_is_not_pretended(self):
        self.assertEqual(router.route("make a reel").layer2["status"], "not installed")
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "m.gguf").write_bytes(b"x")
            config = Path(folder) / "c.json"
            config.write_text(json.dumps({"brains": {"orion_alpha_director": {"local_dir": folder, "artifacts": ["m.gguf"]}}}), encoding="utf-8")
            with mock.patch.object(router, "CONFIG", config):
                self.assertEqual(router.layer2()["status"], "not connected")


class Degraded(unittest.TestCase):
    """Each fault is made in a copy or a stand-in; the installed brains are never touched."""

    def setUp(self):
        self.brains = {b: router._module(b) for b in router.BRAINS}
        self.kept = {b: (m._reader, m._loaded) for b, m in self.brains.items()}
        self.box = tempfile.TemporaryDirectory()
        self.dir = Path(self.box.name)

    def tearDown(self):
        for b, m in self.brains.items():
            m._reader, m._loaded = self.kept[b]
        self.box.cleanup()

    def broken(self, brain, **paths):
        module = self.brains[brain]
        module._reader = module._loaded = None
        for name, path in paths.items():
            patch = mock.patch.object(module, name, path)
            patch.start()
            self.addCleanup(patch.stop)

    def test_both_missing(self):
        for b in self.brains:
            self.broken(b, MODEL=self.dir / "model.npz", READER=self.dir / "reader.onnx")
        for want, text in (("motion", "make a reel for a cafe"), ("coder", "fix the python bug"), ("none", "good morning"),
                           ("both", "python code that cuts a video"), ("coder", "السيرفر فيه باج")):
            said = router.route(text)
            self.assertEqual(said.route, want, text)
            self.assertEqual(said.readers, {"motion": (), "coder": ()})
            self.assertEqual(set(said.degraded), {"motion", "coder"})
            self.assertIn("model.npz is missing", said.degraded["motion"])
            self.assertIn("reader.onnx is missing", said.degraded["coder"])
            self.assertLessEqual(said.confidence, .6)

    def test_one_cannot_be_loaded(self):
        real = router._module
        def load(brain):
            if brain == "motion":
                raise ImportError("no such file")
            return real(brain)
        with mock.patch.object(router, "_module", load):
            said = router.route("fix the python bug")
        self.assertEqual((said.route, set(said.degraded)), ("coder", {"motion"}))
        self.assertIn("cannot be loaded (ImportError", said.degraded["motion"])
        self.assertEqual(said.readers["coder"], ("light", "deep"))

    def test_one_fails_while_reading(self):
        with mock.patch.object(self.brains["coder"], "predict", side_effect=RuntimeError("boom")):
            said = router.route("make a reel for a cafe")
        self.assertEqual((said.route, said.readers["coder"]), ("motion", ()))
        self.assertIn("boom", said.degraded["coder"])

    def test_checksum_refused(self):
        for b in self.brains:
            fake = self.dir / f"{b}.onnx"
            fake.write_bytes(b"not the model that was signed")
            self.broken(b, READER=fake)
            with mock.patch.object(self.brains[b], "manifest", lambda card=self.brains[b].manifest(), name=fake.name: {**card, name: "0" * 64}):
                said = router.route("make a reel for a cafe")
            self.assertEqual(said.readers[b], ("light",))
            self.assertIn("does not match its checksum", said.degraded[b])

    def test_damaged_light_model(self):
        bad = self.dir / "model.npz"
        bad.write_bytes(b"damaged")
        self.broken("motion", MODEL=bad)
        said = router.route("make a reel for a cafe")
        self.assertEqual(said.readers["motion"], ("deep",))
        self.assertIn("is damaged", said.degraded["motion"])

    def test_switched_off(self):
        self.broken("coder")
        with mock.patch.dict("os.environ", {"ORION_CODER_READER": "0"}):
            self.assertIn("switched off with ORION_CODER_READER=0", router.route("fix the python bug").degraded["coder"])


class Calls(unittest.TestCase):
    def errors(self, name, args):
        return " | ".join(router.validate_call(name, args))

    def test_right_calls(self):
        for name, args in (("studio_look", {}), ("studio_look", {"guide": True, "agent": "Layout"}), ("coder_brain", {"brief": "fix it"}),
                           ("studio_learn", {"brief": "عطر فاخر", "kind": "podcast_clip"}), ("studio_model", {"src": "a.png", "mode": "relief", "depth": 1}),
                           ("studio_model", {"src": "a.png", "depth": .2}), ("studio_act", {"actions": [{"op": "look"}]}),
                           ("studio_blender", {"scene": {"name": "dna", "anything": [1]}}), ("studio_story", {"remove": ["a", "b"], "format": "ad"})):
            kinds = router._specs()["studio_learn"]["properties"]["kind"]["enum"]
            if args.get("kind"):
                args["kind"] = kinds[0]
            self.assertEqual(router.validate_call(name, args), [], name)

    def test_wrong_calls(self):
        for name, args, words in (
                ("rm_rf", {}, "unknown tool"), (None, {}, "unknown tool"), ("studio_look", None, "must be an object, not null"),
                ("studio_look", [], "must be an object, not list"), ("studio_model", {}, "src: missing"),
                ("studio_model", {"src": "a.png", "path": "x"}, "path: unknown"), ("studio_model", {"src": 5}, "src: must be string, not int"),
                ("studio_model", {"src": "a.png", "mode": "melt"}, "not one of: extrude, relief"), ("studio_model", {"src": "a", "depth": True}, "must be number"),
                ("studio_model", {"src": "a", "depth": float("nan")}, "must be number"), ("studio_model", {"src": "a", "mode": None}, "not null"),
                ("studio_look", {"wait": "true"}, "must be boolean, not str"), ("studio_look", {"wait": 1}, "must be boolean, not int"),
                ("studio_act", {"actions": "[]"}, "must be array"), ("studio_act", {"actions": [{}, "x"]}, "actions[1]: must be object"),
                ("studio_story", {"remove": ["a", 3]}, "remove[1]: must be string"), ("coder_learn", {"brief": "x"}, "job: missing"),
                ("coder_learn", {"brief": "x", "job": "hack"}, "not one of"), ("coder_brain", {"brief": "x" * 4001}, "4001 characters, at most 4000"),
                ("studio_story", {"concept": "x" * 20001}, "at most 20000"), ("studio_blender", {"scene": {"x": "y" * 2_000_001}}, "at most 2000000"),
                ("studio_blender", {"scene": {"x": {1}}}, "not plain JSON")):
            self.assertIn(words, self.errors(name, args), f"{name} {str(args)[:60]}")

    def test_every_fault_is_named_and_nothing_changes(self):
        args = {"mode": "melt", "extra": 1}
        self.assertEqual(len(router.validate_call("studio_model", args)), 3)
        self.assertEqual(args, {"mode": "melt", "extra": 1})

    def test_knows_the_real_tools(self):
        import omni_tools

        self.assertEqual(set(router._specs()), set(omni_tools.NAMES))


def measure() -> dict:
    out: dict = {}
    for name, rows in (("SEEN", SEEN), ("FRESH", FRESH)):
        wrong = misses(rows)
        out[name] = {"right": len(rows) - len(wrong), "of": len(rows), "errors": wrong}
    texts, took = [t for _, t in SEEN + FRESH], []
    for _ in range(5):
        for text in texts:
            began = time.perf_counter()
            router.route(text)
            took.append((time.perf_counter() - began) * 1000)
    took.sort()
    out["latency_ms"] = {"median": round(took[len(took) // 2], 2), "p95": round(took[int(len(took) * .95)], 2), "calls": len(took)}
    return out


if __name__ == "__main__":
    if sys.argv[1:] == ["measure"]:
        sys.stdout.reconfigure(encoding="utf-8")
        print(json.dumps(measure(), ensure_ascii=False, indent=1))
    else:
        unittest.main()
