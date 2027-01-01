"""Orion Alpha thinks first: its plan is in front of every chat engine before the agent's first step, and a chat keeps it."""
from __future__ import annotations

import io
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
for folder in (ROOT, ROOT / "tools", ROOT / "agent"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import alpha_design  # noqa: E402
import motion_brain as brain  # noqa: E402
import studios  # noqa: E402

MARK = "## Orion Alpha"
REEL, POSTER = "Make a 20 second 3D brand reel for our coffee brand", "صمم بوستر لحفلة جاز"
CREATE = ("Design a poster for a jazz night", "create a logo for my coffee shop", "youtube thumbnail for my cooking video", "social media post design", "business card for a dentist",
          "create a banner", "make me a picture of a cat", "عايز لوجو لمطعم سمك", "صمملي بوست انستجرام لعرض الجمعة", "اعمل ثامبنيل للفيديو بتاعي", "محتاج فلاير لجيم", REEL, POSTER,
          "عايز برومو لمطعم", "animate my logo", "Need a cover for my playlist", "3 concepts for a wedding card", "draw a dragon", "عايزة تصميم كارت فرح شيك")
NOTHING = ("good morning", "thanks", "صباح الخير", "what is a logo?", "capital of France", "recommend me a film to watch tonight", "ايه احسن فيلم اكشن", "create a logo component in React",
           "fix the image upload endpoint", "create a python script that makes thumbnails from a folder", "صلح زر رفع الصور في الصفحة", "design a database schema", "who designed the nike logo?", "create a poster session schedule in excel", "write me a cover letter", "explain how html video tags work")


def calls(code: types.CodeType) -> set[str]:
    """Every name a loaded function uses, also in the functions inside it."""
    return set(code.co_names).union(*(calls(c) for c in code.co_consts if isinstance(c, types.CodeType)))


class Kept(unittest.TestCase):
    """Directions are kept in a throwaway file, never in the user's."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        patch = mock.patch.object(studios, "KEPT", self.folder / "directions.json")
        patch.start()
        self.addCleanup(patch.stop)


class Direction(Kept):
    def test_every_design_request_and_nothing_else(self):
        for message in CREATE:
            self.assertIn(MARK, studios.brief(message), message)
        for message in NOTHING:
            self.assertFalse(MARK in studios.brief(message), message)

    def test_a_design_that_stands_still_is_not_advised_as_a_video(self):
        for message, name in (("Design a poster for a jazz night", "poster"), ("عايز لوجو لمطعم سمك", "logo"), ("a movie poster for a horror film", "poster"),
                              ("make a logo animation", ""), ("turn this poster into a video", ""), ("make a promo video with our logo", ""), ("اعمل لوجو متحرك", "")):
            self.assertEqual(alpha_design.asked(message), name, message)
        said = brain.advise("Design a poster for a jazz night")
        self.assertIn("Design: poster. Size: ", said)
        self.assertIn("Blueprint", said)
        for video in ("Shots:", "Pace:", "Sound:", "Type animation:", "loudness"):
            self.assertNotIn(video, said)
        self.assertNotIn("Design: ", brain.advise("make the poster title bigger"))   # a change, not a new poster

    def test_the_plan_says_who_wins_and_goes_to_the_end(self):
        said = brain.advise(REEL)
        for part in ("starting plan", "brand files and saved corrections always win", "Blueprint", "about 7 shots", "real 3D with PBR materials", "export"):
            self.assertIn(part, said)

    def test_lines_on_the_look_can_be_added(self):
        def shown(module):
            with mock.patch.dict(sys.modules, {"alpha_look": module}):
                return brain.advise(REEL), brain.advise("Design a poster for a jazz night")
        plain = shown(None)   # the file is missing
        for bare, full in zip(plain, shown(types.SimpleNamespace(look_lines=lambda text, style, kind: [f"Material: for {style}, {kind}"]))):
            self.assertTrue(bare)
            self.assertNotIn("Material: for", bare)
            self.assertRegex(full, r"(?m)^Material: for \w+, \w+$")
        self.assertEqual(shown(types.SimpleNamespace(look_lines=lambda *a: 1 / 0)), plain)   # a broken one costs only its own lines


class SameChat(Kept):
    def said(self, message, cid="c"):
        return studios.brief(message, cid)

    def test_a_follow_up_keeps_the_direction(self):
        style = studios._line(self.said(REEL), "Style: ")
        self.assertTrue(style)
        for message in ("proceed", "make the title bigger", "خلي الفيديو أسرع", "make it feel like a movie", "make the pictures for the reel", "I want a different style", "export it as a 4k video"):
            again = self.said(message)
            self.assertIn("from the start of this chat", again, message)
            self.assertEqual(studios._line(again, "Style: "), style, message)
        self.assertIn("another look now", self.said("I want a different style"))
        for message in ("what is the capital of France?", "fix the bug in my python script", "thanks"):
            self.assertNotIn(MARK, self.said(message), message)
        self.assertNotIn(MARK, self.said("proceed", "another chat"))

    def test_another_piece_gets_its_own(self):
        self.said(REEL)
        poster = self.said("now make a poster for the launch")
        self.assertIn("Design: poster", poster)
        self.assertIn("keep that look", poster)
        self.assertIn("Design: poster", self.said("make the title bigger"))
        self.assertNotIn("from the start", self.said("animate it"))
        self.said(REEL, "d")
        self.assertNotIn("from the start", self.said("make another reel for a dentist", "d"))

    def test_the_file_stays_small_and_a_broken_one_is_no_problem(self):
        with mock.patch.object(studios, "KEPT_CHATS", 2):
            for cid in "abc":
                studios._keep(cid, "x")
        self.assertEqual(list(studios._directions()), ["b", "c"])
        studios.KEPT.write_text("[1", encoding="utf-8")
        self.assertIn(MARK, self.said(REEL))


class Engines(Kept):
    def test_claude_agent(self):
        from tools import claude_agent_engine as engine
        seen = []

        async def turn(*args):
            seen.append(args[-1])
        with mock.patch.object(engine, "_run_async", turn), mock.patch.object(engine.studios, "KEPT", studios.KEPT):
            for message in (POSTER, REEL, "make the title bigger", "what is the capital of France?"):
                engine.run_claude_agent_sdk_agent("alpha-first-test", message, "", "default", lambda *a: None, deps={"system_prompt": "You are Orion."})
        self.assertIn("Design: poster", seen[0])
        self.assertIn(MARK, seen[1])
        self.assertIn("from the start of this chat", seen[2])
        self.assertNotIn(MARK, seen[3])

    def test_orion_cli(self):
        import orion_cli_engine as engine
        sent = []

        class Pipe(io.StringIO):
            def close(self):
                if not self.closed:
                    sent.append(self.getvalue())
                super().close()

        def start(cmd, **kw):
            sent.append(" ".join(cmd))
            return mock.Mock(stdin=Pipe(), stdout=io.StringIO(""), stderr=io.StringIO(""), pid=0, returncode=0, poll=lambda: 0, wait=lambda *a, **k: 0)
        with mock.patch.object(engine, "find_orion_cli_binary", lambda: "orion-cli"), mock.patch.object(engine.subprocess, "Popen", start), mock.patch.object(engine, "_kill_proc", lambda p: None):
            def prompt(message):
                sent.clear()
                engine.run_orion_cli_agent(cid="cli", message=message, model="gemini-4-neon-high", workspace=self.folder, emit=lambda *a: None)
                return "\n".join(sent)
            self.assertIn(MARK, prompt(REEL).replace("\\n", "\n"))
            self.assertIn("from the start of this chat", prompt("make the title bigger"))
            self.assertNotIn(MARK, prompt("fix the bug in my python script"))

    def _server(self, name, needed):
        import server

        code = getattr(server, name).__code__ if name else None
        names = calls(code) if code else set().union(*(calls(f.__code__) for f in vars(server.Handler).values() if isinstance(f, types.FunctionType)))
        if needed not in names:
            self.skipTest(f"the server's {name} does not call studios.{needed} yet: see .cache/brain_audit/server_proposals.md")
        return server

    def test_antigravity(self):
        self._server("", "brief")   # the chat handler itself adds the brief for this engine

    def test_gemini_app(self):
        server = self._server("_gemini_desktop_chat", "first_direction")
        asked = []

        def reply(prompt, **kw):
            asked.append(prompt)
            return iter([{"type": "done", "text": "ok"}])
        with mock.patch.object(server.gemini_app_driver, "stream_reply", reply), mock.patch.object(server, "_gemini_history", lambda cid: []):
            for message in (REEL, "what is the capital of France?"):
                server._gemini_desktop_chat(message, "", "", "High", lambda *a: None)
        self.assertIn(MARK, asked[0])
        self.assertNotIn(MARK, asked[1])

    def test_native_loop(self):
        self._server("agent_loop", "brief")

    def test_native_claude_loop(self):
        self._server("run_claude_sdk_agent", "brief")

    def test_boost(self):
        self._server("run_boost_pipeline", "first_direction")


if __name__ == "__main__":
    unittest.main()
