"""The pure parts of the Gemini app driver: no window needed."""
import sys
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
