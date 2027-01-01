"""How Omni Studio draws text: the real drawText runs in Node on a canvas that only takes notes.
Run: python tools/test_omni_text.py"""
import hashlib
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent / "Frontend" / "js" / "omni-engine.js"
RUN = r"""
const fs = require('fs'), window = globalThis.window = {};
(0, eval)(fs.readFileSync(process.argv[1], 'utf8'));
class Canvas {
  constructor() { this.calls = []; this.m = [0, 0]; this.direction = 'inherit'; this.letterSpacing = '0px'; this.globalAlpha = 1; this.filter = 'none'; }
  setTransform(a, b, c, d) { this.k = [a, d]; this.m = [0, 0]; this.turn = 0; this.size = [1, 1]; }
  translate(x, y) { this.m = [x, y]; } rotate(r) { this.turn = r; } scale(x, y) { this.size = [x, y]; } clearRect() {}
  /* ten a letter, a little less between A and V */
  measureText(s) { return { width: [...s].length * (10 + parseFloat(this.letterSpacing)) - (s.match(/AV/g) || []).length * 2 }; }
  note(kind, text, x, y) { this.calls.push({ kind, text, x: this.m[0] + x, y: this.m[1] + y, turn: this.turn, size: this.size, k: this.k, alpha: this.globalAlpha, filter: this.filter, dir: this.direction, gap: this.letterSpacing }); }
  fillText(s, x, y) { this.note('fill', s, x, y); } strokeText(s, x, y) { this.note('stroke', s, x, y); }
}
const base = { font: 'Segoe UI', weight: 700, size: 10, spacing: 0, scale: 100, anim: 'none', animOut: 'none', by: 'letter', align: 'left', color: '#ffffff', stroke: '', animTime: 1, stagger: 1, start: 0, end: 1000 };
const jobs = JSON.parse(fs.readFileSync(0, 'utf8'));
console.log(JSON.stringify(jobs.map(({ t = 500, ...layer }) => {
  const ctx = new Canvas(), it = { ctx, canvas: { width: 0, height: 0 }, stamp: '' };
  window.OmniEngine.Engine.prototype.drawText.call({ quality: 1, upload() {} }, { ...base, ...layer }, it, t);
  return { calls: ctx.calls, inner: it.inner };
}), (k, v) => typeof v === 'number' ? Math.round(v * 1e5) / 1e5 : v));
"""
GOLD = "أسعار الذهب 2027 Gold"
ANIMS = ("fade", "rise", "drop", "pop", "typewriter", "decode", "wave", "flip", "spin", "spread", "blurin")
LATIN = [{"text": text, "anim": anim, "animOut": out, "by": by, "align": align, "spacing": spacing, "stroke": stroke, "end": 40, "t": t}
         for text, align, spacing, stroke in (("AVA go, 27%\nHi  there", "right", 3, "#000000"), ("Caf\u00e9 (AV) \u4f60\u597d", "center", 0, ""))
         for anim, out in [("none", "none")] + list(zip(ANIMS, reversed(ANIMS))) for by in ("letter", "word", "line")
         for t in (0.3, 1.7, 6.2, 20, 37.6, 39.5)]


def draw(*jobs):
    done = subprocess.run(["node", "-e", RUN, str(ENGINE)], input=json.dumps(jobs), capture_output=True, encoding="utf-8", timeout=50)
    if done.returncode:
        raise AssertionError(done.stderr[-2000:])
    return json.loads(done.stdout)


def seen(text, **more):
    """What is on the canvas, from left to right."""
    return [c["text"] for c in sorted(draw({"text": text, **more})[0]["calls"], key=lambda c: c["x"])]


@unittest.skipUnless(shutil.which("node"), "needs Node")
class Text(unittest.TestCase):
    def test_arabic_words_are_whole_and_run_right_to_left(self):
        for by in ("letter", "word", "line"):
            self.assertEqual(seen(GOLD, by=by), ["Gold", "2027", "الذهب", "أسعار"])

    def test_words_do_not_overlap_and_fill_the_line(self):
        made = draw({"text": GOLD})[0]
        at = {c["text"]: c["x"] - 9 for c in made["calls"]}   # the layer has 9 px of room around it
        self.assertEqual(at, {"Gold": 20, "2027": 70, "الذهب": 125, "أسعار": 185})
        self.assertEqual(made["inner"][0], 210)

    def test_mixed_scripts_and_punctuation(self):
        for text, want in (
            ("سعر Gold Bar اليوم", ["اليوم", "Gold", "Bar", "سعر"]),              # Latin words keep their own order
            ("سعر Gold, Silver اليوم", ["اليوم", "Gold,", "Silver", "سعر"]),
            ("مرحبا، يا عالم!", ["عالم!", "يا", "مرحبا،"]),
            ("سعر Gold!", ["!", "Gold", "سعر"]),                                  # the mark closes the Arabic sentence
            ("سعر Gold (USD) اليوم", ["اليوم", "Gold", "(USD)", "سعر"]),
            ("Orion يرسم العربية now", ["Orion", "العربية", "يرسم", "now"]),       # starts in English: an English line
            ("السعر 1,250.50 دولار", ["دولار", "1,250.50", "السعر"]),
            ("العدد ٢٠٢٧", ["٢٠٢٧", "العدد"]),
            ("שלום עולם", ["עולם", "שלום"]),
            ("नमस्ते दुनिया", ["नमस्ते", "दुनिया"]),
            ("مُحَمَّد هنا", ["هنا", "مُحَمَّد"]),
        ):
            with self.subTest(text):
                self.assertEqual(seen(text), want)

    def test_direction_given_to_the_canvas(self):
        way = {c["text"]: c["dir"] for c in draw({"text": GOLD + "\nOK"})[0]["calls"]}
        self.assertEqual(way, {"أسعار": "rtl", "الذهب": "rtl", "2027": "ltr", "Gold": "ltr", "O": "inherit", "K": "inherit"})

    def test_words_arrive_in_reading_order(self):
        for by in ("letter", "word"):
            shown = [[c["text"] for c in d["calls"]] for d in draw(*({"text": GOLD, "anim": "fade", "by": by, "t": n + .5} for n in range(4)))]
            self.assertEqual(shown, [["أسعار", "الذهب", "2027", "Gold"][:n + 1] for n in range(4)])

    def test_timing_counts_what_is_animated(self):
        # 2 Arabic words, then 2 Latin letters: 4 pieces, so the exit takes 1 + 3 seconds
        text = "أسعار الذهب\nOK"
        before, first, last = draw(*({"text": text, "animOut": "fade", "end": 100, "t": t} for t in (95.9, 96.5, 99.5)))
        self.assertEqual([c["alpha"] for c in before["calls"]], [1, 1, 1, 1])
        self.assertEqual([c["alpha"] for c in first["calls"]], [.5, 1, 1, 1])
        self.assertEqual([(c["text"], c["alpha"]) for c in last["calls"]], [("K", .5)])
        lines = draw({"text": text, "anim": "fade", "by": "line", "t": 1.5})[0]["calls"]
        self.assertEqual([c["alpha"] for c in lines], [1, 1, .5, .5])

    def test_every_animation_ends_in_the_right_text(self):
        jobs = [{"text": GOLD, "anim": a, "by": by, "t": t} for a in ANIMS for by in ("letter", "word", "line") for t in (4.001, 50)]
        for job, made in zip(jobs, draw(*jobs)):
            with self.subTest(**job):
                self.assertEqual([c["text"] for c in made["calls"]], ["أسعار", "الذهب", "2027", "Gold"])
                self.assertEqual({c["alpha"] for c in made["calls"]}, {1})

    def test_typewriter_and_decode_never_show_loose_letters(self):
        jobs = [{"text": GOLD, "anim": a, "t": n / 10} for a in ("typewriter", "decode") for n in range(1, 45)]
        scrambled = 0
        for job, made in zip(jobs, draw(*jobs)):
            for c in made["calls"]:
                if any("\u0621" <= ch <= "\u064a" for ch in c["text"]):
                    self.assertIn(c["text"], ("أسعار", "الذهب"))
                elif c["text"] not in ("2027", "Gold"):
                    self.assertEqual(job["anim"], "decode")
                    self.assertIn(len(c["text"]), (4, 5))
                    scrambled += 1
        self.assertGreater(scrambled, 10)

    def test_align_is_physical(self):
        text = "ذهب\nأسعار الذهب"
        x = {a: draw({"text": text, "align": a})[0]["calls"][0]["x"] - 9 for a in ("left", "center", "right")}
        self.assertEqual(x, {"left": 15, "center": 55, "right": 95})

    def test_letter_spacing_leaves_arabic_joined(self):
        made = draw({"text": "سعر Gold", "spacing": 5})[0]
        self.assertEqual({c["text"]: c["gap"] for c in made["calls"]}, {"سعر": "0px", "Gold": "5px"})
        self.assertEqual(made["inner"][0], 4 * 15 + 15 + 30)

    def test_latin_is_drawn_as_it_always_was(self):
        plain = [[[c[k] for k in ("kind", "text", "x", "y", "turn", "size", "k", "alpha", "filter", "dir", "gap")] for c in d["calls"]] + [d["inner"]]
                 for d in draw(*LATIN)]
        self.assertGreater(sum(map(len, plain)), 2000)
        # taken from the engine before it learned Arabic
        self.assertEqual(hashlib.sha256(json.dumps(plain).encode()).hexdigest(), "b411567eea66dc5578ea31e6cd37972067ed7ea4fc7b1d48adab1e05b32ebd03")


if __name__ == "__main__":
    unittest.main()
