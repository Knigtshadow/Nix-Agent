import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import computer_tools as ct  # noqa: E402


class FakeActuator:
    available = True

    def __init__(self):
        self.calls = []
        self.failsafe = False

    def screenshot(self, path=None, **kwargs):
        if path is not None:
            Path(path).write_bytes(b"\x89PNG fake")
        return b"\x89PNG fake"

    def screen_size(self):
        class S:
            width, height = 1920, 1080
        return S()

    def cursor_position(self):
        return (100, 200)

    def is_corner_failsafe_tripped(self):
        return self.failsafe

    def list_windows(self, limit=25):
        return [{"hwnd": 1, "title": "Notepad", "active": True, "x": 0, "y": 0, "width": 800, "height": 600}]

    def focus_window(self, title):
        self.calls.append(("focus", title))
        return {"ok": True, "focused": title}

    def launch_app(self, app):
        self.calls.append(("launch", app))
        return {"ok": True, "launched": app}

    def get_ui_elements(self, max_elements=45, query=""):
        items = [
            {"name": "Save", "type": "Button", "x": 420, "y": 80, "width": 70, "height": 28},
            {"name": "Search", "type": "Edit", "x": 640, "y": 42, "width": 220, "height": 30},
        ]
        q = (query or "").strip().lower()
        return [i for i in items if not q or q in i["name"].lower() or q in i["type"].lower()][:max_elements]

    def clipboard_read(self):
        return getattr(self, "_clip", "")

    def clipboard_write(self, text):
        self._clip = text
        self.calls.append(("clip_write", text))
        return True

    def move_to(self, x, y, duration=0.0):
        self.calls.append(("move", x, y))

    def click(self, x=None, y=None, button="left", clicks=1):
        self.calls.append(("click", x, y, button) if clicks == 1 else ("click", x, y, button, clicks))

    def drag_to(self, x, y, from_x=None, from_y=None, duration=0.25):
        self.calls.append(("drag", from_x, from_y, x, y))

    def typewrite(self, text, interval=0.0):
        self.calls.append(("type", text))

    def press(self, key):
        self.calls.append(("press", key))

    def hotkey(self, *keys):
        self.calls.append(("hotkey", keys))

    def scroll(self, clicks, x=None, y=None):
        self.calls.append(("scroll", clicks))


class ComputerToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.shots = Path(self.tmp.name)
        self.act = FakeActuator()

    def tearDown(self):
        self.tmp.cleanup()

    def run_tool(self, name, args, allowed=True):
        return ct.run(name, args, allowed=lambda: allowed, actuator=self.act, shots_dir=self.shots)

    def test_locked_desktop_refuses_every_tool_and_touches_nothing(self):
        for name in ct.COMPUTER_TOOL_NAMES:
            out = self.run_tool(name, {"x": 1, "y": 1, "text": "a", "key": "Enter", "keys": ["a", "b"], "clicks": 1}, allowed=False)
            self.assertIn("Desktop control is off", out, name)
        self.assertEqual(self.act.calls, [])
        self.assertEqual(list(self.shots.glob("*.png")), [])

    def test_screenshot_writes_a_file_and_reports_the_path(self):
        data = json.loads(self.run_tool("computer_screenshot", {}))
        self.assertTrue(data["ok"])
        self.assertTrue(Path(data["file"]).exists())
        self.assertEqual(data["screen"], {"width": 1920, "height": 1080})

    def test_click_type_press_hotkey_scroll_reach_the_device(self):
        self.run_tool("computer_click", {"x": 10, "y": 20, "button": "right"})
        self.run_tool("computer_type", {"text": "hello"})
        self.run_tool("computer_press", {"key": "Enter"})
        self.run_tool("computer_hotkey", {"keys": ["Control", "s"]})
        self.run_tool("computer_scroll", {"clicks": 500})
        self.assertEqual(self.act.calls, [
            ("click", 10, 20, "right"), ("type", "hello"), ("press", "Enter"),
            ("hotkey", ("Control", "s")), ("scroll", ct.MAX_SCROLL),
        ])

    def test_bad_input_is_reported_not_sent(self):
        self.assertIn("needs x and y", self.run_tool("computer_move", {"x": 5}))
        self.assertIn("button must be", self.run_tool("computer_click", {"button": "extra"}))
        self.assertIn("too long", self.run_tool("computer_type", {"text": "x" * (ct.MAX_TYPE_CHARS + 1)}))
        self.assertIn("at least two keys", self.run_tool("computer_hotkey", {"keys": ["a"]}))
        self.assertEqual(self.act.calls, [])

    def test_claude_grade_tools_and_vision_block(self):
        raw = self.run_tool("computer_screenshot", {})
        img_block = ct.extract_image_block(raw)
        self.assertIsNotNone(img_block)
        self.assertEqual(img_block["type"], "image")
        self.assertEqual(img_block["mimeType"], "image/png")

        self.run_tool("computer_double_click", {"x": 50, "y": 60})
        self.run_tool("computer_drag", {"from_x": 10, "from_y": 20, "x": 300, "y": 400})
        self.run_tool("computer_focus_window", {"title": "Notepad"})
        self.run_tool("computer_launch_app", {"app": "notepad"})
        pos = json.loads(self.run_tool("computer_cursor_position", {}))
        self.assertEqual((pos["x"], pos["y"]), (100, 200))
        wins = json.loads(self.run_tool("computer_list_windows", {}))
        self.assertEqual(wins["windows"][0]["title"], "Notepad")
        self.assertIn(("click", 50, 60, "left", 2), self.act.calls)
        self.assertIn(("drag", 10, 20, 300, 400), self.act.calls)
        self.assertIn(("focus", "Notepad"), self.act.calls)
        self.assertIn(("launch", "notepad"), self.act.calls)

    def test_corner_failsafe_halts_actions(self):
        self.act.failsafe = True
        out = self.run_tool("computer_click", {"x": 100, "y": 100})
        self.assertIn("Human takeover detected", out)
        self.assertEqual(self.act.calls, [])

    def test_uia_tree_element_click_and_clipboard(self):
        tree = json.loads(self.run_tool("computer_ui_tree", {"query": "save"}))
        self.assertTrue(tree["ok"] and tree["count"] == 1)
        self.assertEqual(tree["elements"][0]["name"], "Save")

        clicked = json.loads(self.run_tool("computer_click_element", {"name": "Save"}))
        self.assertTrue(clicked["ok"])
        self.assertIn(("click", 420, 80, "left"), self.act.calls)

        paste_out = self.run_tool("computer_clipboard", {"action": "paste", "text": "مرحبا Orion"})
        self.assertIn("Pasted", paste_out)
        self.assertIn(("clip_write", "مرحبا Orion"), self.act.calls)
        self.assertIn(("hotkey", ("Control", "v")), self.act.calls)

        read_out = json.loads(self.run_tool("computer_clipboard", {"action": "read"}))
        self.assertEqual(read_out["text"], "مرحبا Orion")

    def test_unknown_name_is_rejected(self):
        self.assertIn("Unknown computer tool", ct.run("computer_format_disk", {}, allowed=lambda: True,
                                                       actuator=self.act, shots_dir=self.shots))

    def test_schemas_cover_every_tool_name(self):
        self.assertEqual({s["function"]["name"] for s in ct.schemas()}, ct.COMPUTER_TOOL_NAMES)


if __name__ == "__main__":
    unittest.main()
