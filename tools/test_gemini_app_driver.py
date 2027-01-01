"""The pure parts of the Gemini app driver: no window needed."""
import sys
import types
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agent"))

import gemini_app_driver as g  # noqa: E402


def node(kind, name="", *children, **extra):
    return {"kind": kind, "name": name, "children": list(children), **extra}


def text(value):
    return node("text", value)


class DriverTests(unittest.TestCase):
    def test_reply_becomes_markdown(self):
        body = node("group", "",
                    node("heading", "Title", text("Title")),
                    node("list", "", node("list item", "red", node("group", "", text("red"))),
                         node("list item", "blue", node("group", "", text("blue")))),
                    node("group", "", text("Run "), node("code", "", text("npm test")), text(" now."),
                         node("button", "Copy")),
                    node("code", "", text("a = 1\nb = 2")))
        self.assertEqual(g.render_markdown(body),
                         "### Title\n\n- red\n- blue\n\nRun `npm test` now.\n\n```\na = 1\nb = 2\n```")

    def test_code_block_keeps_language_and_indentation(self):
        body = node("group", "", node("group", "", node("codeblock", "def add(a, b):\n    return a + b\n", lang="python")))
        self.assertEqual(g.render_markdown(body), "```python\ndef add(a, b):\n    return a + b\n```")

    def test_stream_events(self):
        self.assertEqual(g.stream_event("ab", "abc"), {"type": "delta", "text": "c"})
        self.assertEqual(g.stream_event("ab", "ax"), {"type": "replace", "text": "ax"})
        self.assertIsNone(g.stream_event("ab", "ab"))
        self.assertIsNone(g.stream_event("ab", ""))

    def test_picker_labels(self):
        label = "Open mode picker, currently Neon High"
        self.assertEqual((g.mode_from_button(label), g.level_from_button(label)), ("Neon", "High"))
        self.assertEqual(g.level_from_button("Open mode picker, currently Helium"), "")
        self.assertTrue(g.radio_matches("Selected Deeper analysis Neon", "Neon"))
        self.assertTrue(g.radio_matches("High Extra thorough", "High"))
        self.assertFalse(g.radio_matches("Everyday help Helium", "Neon"))

    def test_new_chat_gets_the_earlier_turns(self):
        self.assertEqual(g.with_history("hi", []), "hi")
        full = g.with_history("and now?", [{"role": "user", "content": "one"}, {"role": "assistant", "content": "two"}])
        self.assertIn("Me: one\nYou: two", full)
        self.assertTrue(full.endswith("and now?"))

    def app(self, *pages):
        """A Gemini app whose document shows each page in turn; a page is a list of (type, name, value)."""
        class Node:
            def __init__(self, kind, name, value="", kids=()):
                self.ControlTypeName, self.Name, self.value, self.AutomationId, self.kids = kind, name, value, "", list(kids)

            def GetChildren(self):
                return self.kids

        app, left = object.__new__(g.GeminiApp), [Node("Doc", "", kids=[Node(*row) for row in page]) for page in pages]
        app.document = lambda: left.pop(0) if len(left) > 1 else left[0]
        app._value = lambda c: c.value
        app.keeping_focus = lambda guard=True: g.contextlib.nullcontext()
        app.clicked, app.at = [], "https://gemini.google.com/app/2"
        app.url = lambda: app.at
        app.screen = unittest.mock.Mock()
        app.invoke = lambda c: (app.clicked.append(c.Name), setattr(app, "at", c.value or app.at))
        return app

    def test_a_dropped_connection_to_the_page_is_taken_up_again(self):
        COMError = type("COMError", (Exception,), {})
        reply, drops = types.SimpleNamespace(AutomationId="r1"), [1, 1]
        app = self.app([])
        app.attach_again = unittest.mock.Mock()
        app.open_chat = lambda url: True
        app.select_mode = lambda mode, level: ("Fast", "")
        app.sent = False
        app.send = lambda prompt: setattr(app, "sent", True)

        def turns():
            if app.sent and drops:
                raise COMError(drops.pop(), "An event was unable to invoke any of the subscribers")
            return [reply] if app.sent else []
        app.turns, app.reply_of, app.asking, app.button = turns, lambda turn: ("done", True), lambda turn: "", lambda name: None
        with unittest.mock.patch.object(g, "POLL_SECONDS", .01), unittest.mock.patch.object(g, "emit", lambda **k: None):
            self.assertEqual(g._ask(app, {"prompt": "hi"})["text"], "done")
            self.assertEqual(app.attach_again.call_count, 2)
            drops.extend([1] * 50)
            app.sent = False
            with self.assertRaises(COMError):   # it does not go on for ever
                g._ask(app, {"prompt": "hi"})

    def test_a_permission_question_is_not_an_answer(self):
        app = self.app([("TextControl", "Let Gemini run this task on a remote computer?"), ("ButtonControl", "Copy"),
                        ("ButtonControl", "Don't allow"), ("ButtonControl", "Allow once")])
        self.assertEqual(app.asking(app.document()), "Let Gemini run this task on a remote computer?")
        self.assertEqual(app.clicked, [])           # only the user answers it
        done = self.app([("TextControl", "Shall I go on?"), ("ButtonControl", "Copy")])
        self.assertEqual(done.asking(done.document()), "")

    def test_waits_for_the_users_chat_to_be_listed_again(self):
        url, new = "https://gemini.google.com/app/1", ("HyperlinkControl", "New chat", "https://gemini.google.com/app")
        app = self.app([new], [new], [new], [new, ("HyperlinkControl", "Mine", url)])
        with unittest.mock.patch.object(g.time, "sleep"):
            self.assertTrue(app.open_chat(url))
        self.assertEqual(app.clicked, ["Mine"])

    def test_presses_new_chat_again_when_the_page_ignores_it(self):
        app = self.app([("HyperlinkControl", "New chat", "https://gemini.google.com/app")])
        press = app.invoke
        app.invoke = lambda c: press(c) if app.clicked else app.clicked.append("ignored")
        with unittest.mock.patch.object(g.time, "sleep"):
            self.assertFalse(app.open_chat(""))
        self.assertEqual(app.clicked, ["ignored", "New chat"])

    def opening(self, windows, exe="C:/Gemini.exe"):
        """An app object whose window search gives `windows` one after another, and what it started."""
        app, left, started = object.__new__(g.GeminiApp), list(windows), []
        app._window_now = lambda: left.pop(0) if left else None
        bridge = unittest.mock.Mock(find_gemini_desktop_exe=lambda: exe)
        for item in (unittest.mock.patch.dict(sys.modules, gemini_desktop_bridge=bridge), unittest.mock.patch.object(g, "emit"), unittest.mock.patch.object(g.time, "sleep"),
                     unittest.mock.patch.object(g.subprocess, "Popen", lambda args, **how: started.append(args)), unittest.mock.patch.object(g, "OPEN_SECONDS", .05)):
            item.start()
            self.addCleanup(item.stop)
        return app, started

    def test_a_closed_app_is_started_and_waited_for(self):
        app, started = self.opening([None, None, "window"])
        self.assertEqual(app._find_window(may_open=True), ("window", True))
        self.assertEqual(started, [["C:/Gemini.exe"]])
        app, started = self.opening(["window"])
        self.assertEqual((app._find_window(may_open=True), started), (("window", False), []))      # already open

    def test_stopping_or_a_missing_app_never_starts_anything(self):
        app, started = self.opening([None])
        with self.assertRaisesRegex(g.GeminiError, "was not found"):
            app._find_window()
        app, started = self.opening([None], exe="")
        with self.assertRaisesRegex(g.GeminiError, "not installed"):
            app._find_window(may_open=True)
        self.assertEqual(started, [])

    def page(self, *tries):
        """An app whose window shows one list of (kind, address) after another."""
        app, left = object.__new__(g.GeminiApp), list(tries)
        app._doc, app.window, app.screen = None, None, unittest.mock.Mock()
        app._value = lambda c: c.address
        for item in (unittest.mock.patch.object(g.time, "sleep", lambda s: left.pop(0) if len(left) > 1 else None), unittest.mock.patch.object(g, "PAGE_SECONDS", .05),
                     unittest.mock.patch.object(g, "first", lambda w, test, max_depth=0: next((c for c in left[0] if test(c)), None))):
            item.start()
            self.addCleanup(item.stop)
        return app

    def test_a_page_that_comes_late_is_waited_for_and_sign_in_is_only_named_when_seen(self):
        doc = lambda address: unittest.mock.Mock(ControlTypeName="DocumentControl", address=address)
        ready = doc("https://gemini.google.com/app")
        app = self.page([], [], [ready])
        self.assertIs(app.document(), ready)
        self.assertEqual(app.screen.keep_drawing.call_count, 2)      # which shows a minimized window without focus
        with self.assertRaisesRegex(g.GeminiError, "sign in"):
            self.page([doc("https://accounts.google.com/signin")]).document()
        with self.assertRaises(g.GeminiError) as never:
            self.page([]).document()
        self.assertNotIn("sign in", str(never.exception).lower())

    def test_a_chat_that_never_opens_is_an_error(self):
        app = self.app([("HyperlinkControl", "New chat", "https://gemini.google.com/app")])
        app.invoke = lambda c: None                 # else the task would go into the user's own chat
        with unittest.mock.patch.object(g.time, "sleep"), self.assertRaises(g.GeminiError):
            app.open_chat("")

    def screen(self, front, acted_ago, switching=False):
        """A window 1 (Gemini) on a fake desktop; `front` is who has the keyboard."""
        screen = object.__new__(g.RenderingWindow)
        screen.hwnd, screen.owner, screen.acted_at = 1, 0, 0.0
        screen.front, screen.returned, screen.restored = front, [], []
        screen.foreground = lambda: screen.front
        screen.give_focus = lambda to: (screen.returned.append(to), setattr(screen, "front", to))
        screen.restore = lambda user_wants_it=False: screen.restored.append(user_wants_it)
        screen.hidden_by_us = lambda: True
        screen.user = unittest.mock.Mock()
        screen.user.IsIconic.return_value = 0
        screen.user_chose = lambda: switching      # Alt held or pointer on the taskbar
        screen.remember()
        screen.acted_at = g.time.time() - acted_ago
        return screen

    def test_focus_stolen_by_our_action_goes_back_to_the_user(self):
        screen = self.screen(front=7, acted_ago=0.2)
        screen.front = 1                       # Gemini grabbed the keyboard
        screen.remember()                      # the next action must not adopt it as the user's
        screen.keep_drawing()
        self.assertEqual((screen.returned, screen.restored), ([7], []))

    def test_user_picking_gemini_later_keeps_it(self):
        screen = self.screen(front=7, acted_ago=60, switching=True)
        screen.front = 1
        screen.keep_drawing()
        self.assertEqual((screen.returned, screen.restored), ([], [True]))

    def test_a_minimized_window_that_windows_calls_active_is_still_drawn(self):
        screen = self.screen(front=1, acted_ago=60)
        screen.user.IsIconic.return_value, screen.hidden_by_us = 1, lambda: False
        screen.user.GetWindowLongW.return_value, screen.window_below = 0, lambda: 9
        screen.keep_drawing()
        self.assertEqual(screen.returned, [9])
        screen.user.ShowWindow.assert_called_once_with(1, 4)

    def test_late_grab_while_hidden_still_goes_back(self):
        screen = self.screen(front=7, acted_ago=60)
        screen.front = 1                       # Gemini took the keyboard on its own, e.g. as its reply ended
        screen.keep_drawing()
        self.assertEqual((screen.returned, screen.restored), ([7], []))


if __name__ == "__main__":
    unittest.main()
