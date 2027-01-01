import threading
import time
import unittest

import gemini_live as gl
import live_engine as le

LOUD, QUIET = b"\x00\x20" * 512, b"\x00\x00" * 512


class FakeParts:
    def __init__(self, replies, speech_seconds=.1):
        self.replies, self.seconds = list(replies), speech_seconds
        self.asked, self.spoken, self.stopped = [], [], False

    def vad(self):
        return lambda frame: 1.0 if any(frame) else 0.0

    def listen(self):
        class Ear:
            got = 0
            def feed(self, pcm): self.got += len(pcm)
            def finish(self): return "make a page"
            def guess(self): pass
            def cancel(self): pass
        return Ear()

    def ready(self, messages, tools):
        self.primed = getattr(self, 'primed', []) + [len(messages)]

    def think(self, messages, tools, stop, must=False):
        self.offered = getattr(self, 'offered', []) + [tools]
        if must:
            self.checked = getattr(self, 'checked', 0) + 1
            yield from getattr(self, 'promise', [("tool", {"id": "n", "name": "nothing_to_do", "args": {}})])
            return
        self.asked.append((messages, tools))
        for item in self.replies.pop(0):
            time.sleep(.01)
            yield item

    def speak(self, text, voice, stop):
        self.spoken.append((text, voice))
        try:
            for _ in range(int(self.seconds / .1)):
                time.sleep(.01)
                yield b"\1\0" * 2400
        finally:
            self.stopped = stop.is_set()


class EngineTest(unittest.TestCase):
    def open(self, *replies, **kw):
        parts = FakeParts(replies, **kw)
        server = le.serve(parts, 0, "tok")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.url = f"ws://127.0.0.1:{server.socket.getsockname()[1]}"
        s = gl.LiveSession("tok", "c", "alba", url=self.url, model="orion-local", voices=gl.live_local.voices(gl._colour)).start()
        self.addCleanup(s.close)
        return parts, s

    def until(self, s, kind, seconds=5):
        seen, end = [], time.time() + seconds
        while time.time() < end:
            try:
                seen.append(s.events.get(timeout=.1))
            except Exception:
                continue
            if seen[-1][0] == kind:
                return seen
        self.fail(f"no {kind}: {[k for k, _ in seen]}")

    def talk(self, s):
        s.audio(LOUD * 6); s.audio(QUIET * 20)

    def test_a_spoken_turn(self):
        parts, s = self.open([("text", "Sure. "), ("text", "Working on it.")])
        self.talk(s)
        kinds = [k for k, _ in self.until(s, "turn")]
        self.assertIn("audio", kinds)
        self.assertEqual([t for t, _ in parts.spoken], ["Sure.", "Working on it."])
        self.assertEqual([x["text"].strip() for x in s.lines], ["make a page", "Sure. Working on it."])

    def test_a_tool_runs_and_the_reply_goes_on(self):
        parts, s = self.open([("tool", {"id": "1", "name": "start_task", "args": {"instruction": "x"}})], [("text", "Started.")])
        self.talk(s)
        call = self.until(s, "tool")[-1][1]
        s.tool_result({**call, "result": "Started."})
        self.until(s, "turn")
        self.assertEqual(parts.asked[1][0][-1], {"role": "tool", "tool_call_id": "1", "content": "Started."})
        self.assertEqual(parts.asked[0][1][0]["function"]["parameters"]["type"], "object")

    def test_talking_over_it_stops_the_voice(self):
        parts, s = self.open([("text", "A long story.")], [("text", "Yes?")], speech_seconds=30)
        self.talk(s); self.until(s, "audio")
        s.audio(LOUD * 3); time.sleep(.1)
        self.assertFalse(parts.stopped, "a short noise must not interrupt")
        s.audio(QUIET); s.audio(LOUD * 9); self.until(s, "interrupted")
        time.sleep(.1); self.assertTrue(parts.stopped)

    def test_changing_voice_keeps_what_was_said(self):
        parts, s = self.open([("text", "One.")], [("text", "Two.")])
        self.talk(s); self.until(s, "turn"); s.change("anna"); self.until(s, "ready"); self.until(s, "turn")
        self.assertIn({"role": "user", "content": "make a page" + le.ENGLISH}, parts.asked[1][0])
        self.assertEqual(parts.spoken[-1], ("Two.", "anna"))

    def test_a_failed_answer_does_not_end_the_talk(self):
        parts, s = self.open([], [("text", "Fine.")])
        parts.replies[0] = None
        self.talk(s); self.until(s, "turn"); time.sleep(.15); self.talk(s); self.until(s, "turn")
        self.assertEqual(parts.spoken[-1][0], "Fine.")

    def test_app_notes_are_answered_in_the_users_language(self):
        parts, s = self.open([("text", "One.")], [("text", "Two.")])
        s.text("[Task done.]"); self.until(s, "turn")
        self.assertIn("[Answer in English.]", parts.asked[0][0][-1]["content"])
        list(le.Talk.memory.values())[-1].append({"role": "user", "content": "خلص الشغل"})
        time.sleep(.15); s.text("[Task done.]"); self.until(s, "turn")
        self.assertIn("Egyptian Arabic", parts.asked[1][0][-1]["content"])

    def test_wrong_token_is_refused(self):
        self.open([])
        with self.assertRaises(gl.LiveError):
            gl.LiveSession("other", url=self.url).start()

    def test_every_call_offers_the_same_tools(self):
        parts, s = self.open([("text", "Sure.")])
        s.audio(LOUD * 5 + QUIET * 20)
        self.until(s, "turn")
        end = time.time() + 5
        while time.time() < end and not getattr(parts, "checked", 0):
            time.sleep(.02)
        self.assertEqual(len(parts.offered), 2)
        self.assertEqual(parts.offered[0], parts.offered[1])

    def test_first_clause_is_spoken_early(self):
        self.assertEqual(le.pieces("In Python, a list is", first=True)[0], [])
        self.assertEqual(le.pieces("Good question, because", first=True)[0], ["Good question,"])
        self.assertEqual(le.pieces("Good question, because")[0], [])

    def test_words_said_before_a_tool_call_do_not_wait_for_it(self):
        def reply():
            yield "text", "On it."
            yield "calling", None
            time.sleep(.5)
            yield "tool", {"id": "a", "name": "task_status", "args": {}}
        parts, s = self.open([])
        parts.replies = [reply(), [("text", "Done.")]]
        began = time.time()
        s.audio(LOUD * 5 + QUIET * 20)
        self.assertEqual(self.until(s, "said")[-1][1]["text"].strip(), "On it.")
        self.assertLess(time.time() - began, .45)

    def test_a_stuttered_transcript_is_kept_once(self):
        from live_parts import once
        self.assertEqual(once("Hello, can you hear me? Hello, can you hear me? Hello, c"), "Hello, can you hear me?")
        self.assertEqual(once("open the file and then open the log"), "open the file and then open the log")

    def test_history_keeps_only_what_was_heard(self):
        words = " ".join(["word"] * 40) + "."
        parts, s = self.open([("text", words)], [("text", "Yes.")], speech_seconds=4)
        s.audio(LOUD * 5 + QUIET * 20)
        self.until(s, "turn")
        s.played(1.0)
        s.audio(LOUD * 10 + QUIET * 20)
        self.until(s, "turn")
        kept = [m["content"] for m in parts.asked[1][0] if m["role"] == "assistant"][0]
        self.assertTrue(kept.endswith("(interrupted)"), kept)
        self.assertTrue(8 <= kept.count("word") <= 12, kept)

    def test_cutting_speech(self):
        self.assertEqual(le.pieces("Hello there. How are"), (["Hello there."], " How are"))
        self.assertEqual(le.pieces("Version 3.5 is out"), ([], "Version 3.5 is out"))
        self.assertEqual(le.pieces("تمام يا فندم، هبدأ الشغل دلوقتي، وهقولك", False)[0], ["تمام يا فندم، هبدأ الشغل دلوقتي،"])
        self.assertEqual(le.spoken("**Done** 🎉 see [docs](http://x.y)"), "Done see docs")
        self.assertTrue(le.is_arabic("افتح ملف index")); self.assertFalse(le.is_arabic("Open الملف please"))


    def test_promised_work_is_started_even_when_the_model_forgets(self):
        parts, s = self.open([("text", "Sure, starting now.")])
        parts.promise = [("tool", {"id": "p", "name": "start_task", "args": {"instruction": "a page"}})]
        s.audio(LOUD * 5 + QUIET * 20)
        end, call = time.time() + 5, None
        while time.time() < end and not call:
            kind, data = s.events.get(timeout=5)
            call = data if kind == "tool" else None
        self.assertEqual(call["name"], "start_task")
        s.tool_result({**call, "result": "Started."})

    def test_arabic_opens_with_its_first_words(self):
        self.assertEqual(le.pieces("تمام، هعمل الموقع ", first=True), (["تمام،"], " هعمل الموقع "))
        self.assertEqual(le.pieces("Sure, I will ", first=True)[0], [])


class GuessTest(unittest.TestCase):
    def test_writes_down_at_the_first_pause_and_forgets_it_when_speech_goes_on(self):
        did = []

        class Ear:
            def feed(self, pcm): pass
            def guess(self): did.append("guess")
            def cancel(self): did.append("cancel")
            def finish(self): did.append("finish"); return ""
        parts = FakeParts([])
        parts.listen = Ear
        talk = le.Talk(None, parts, {})
        talk.hear(LOUD * 5 + QUIET * 3 + LOUD * 2)
        self.assertEqual(did, [])
        talk.hear(QUIET * le.GUESS + LOUD * 2)
        self.assertEqual(did, ["guess", "cancel"])
        talk.hear(QUIET * le.STOP)
        talk.turn.join(2)
        self.assertEqual(did, ["guess", "cancel", "guess", "finish"])

    def test_words_that_were_hard_to_hear_cannot_use_tools(self):
        for unsure in (False, True):
            parts = FakeParts([[("text", "Sorry?")]])
            talk = le.Talk(type("W", (), {"send": lambda self, x: None})(), parts, {"tools": gl.TOOLS})
            ear = type("Ear", (), {"unsure": unsure, "finish": lambda self: "stop it"})()
            talk.begin(ear.finish, time.time(), ear=ear)
            talk.turn.join(3)
            messages, tools = parts.asked[0]
            self.assertEqual(len(tools), 0 if unsure else len(gl.TOOLS[0]["functionDeclarations"]) + 1)
            self.assertEqual("hard to hear" in messages[1]["content"], unsure)

    def test_speech_nobody_could_make_out_gets_a_question_not_silence(self):
        for voiced, asked in ((5, 0), (40, 1)):
            parts = FakeParts([[("text", "Say again?")]])
            talk = le.Talk(type("W", (), {"send": lambda self, x: None})(), parts, {"tools": gl.TOOLS})
            ear = type("Ear", (), {"voiced": voiced, "finish": lambda self: ""})()
            talk.begin(ear.finish, time.time(), ear=ear)
            talk.turn.join(3)
            self.assertEqual(len(parts.asked), asked)
            self.assertTrue(all(not tools for _, tools in parts.asked))

    def test_questions_are_not_taken_for_promised_work(self):
        for text in ("How is that going?", "إنت بتعمل إيه دلوقتي؟", "أن تبتعمل إيه دلوقتي."):
            self.assertTrue(le.ASKING.search(text), text)
        for text in ("Can you make a page?", "عايز أعمل موقع بسيط لمطعم كشري", "Change the button to green."):
            self.assertFalse(le.ASKING.search(text), text)

    def test_offline_never_uses_the_online_arabic_voice(self):
        for model, count in (("orion-local-offline", 0), ("orion-local", 1)):
            parts = FakeParts([[("text", "أهلا بيك يا صاحبي.")]])
            sent = []
            ws = type("W", (), {"send": lambda self, x: sent.append(x)})()
            talk = le.Talk(ws, parts, {"model": "models/" + model})
            talk.note("[hi]")
            talk.turn.join(3)
            self.assertEqual(len(parts.spoken), count)
            self.assertTrue(any("outputTranscription" in x for x in sent))

if __name__ == "__main__":
    unittest.main()
