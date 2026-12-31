"""Drive the Gemini desktop app in the background and stream its reply (Windows).

Runs as its own process so UI Automation's COM state never lives inside the server:

    stdin   one JSON object {"prompt", "mode", "level", "chat_url", "history", "timeout", "task", "folder"}
    stdout  one JSON object per line: status | delta | replace | done | error

`task` starts a new chat in Gemini's Task mode (attached to `folder`) instead of
Chat. Only UI Automation patterns are used (set value, invoke, expand, toggle).
The window is never focused (focus it grabs is handed back), the clipboard is never touched and no keys are sent. A covered
window stops drawing its reply, so while one is being written it is held on top
fully see-through and click-through, then put back (see RenderingWindow).
Permission prompts inside Gemini are reported, never answered.
"""
from __future__ import annotations

import contextlib
import ctypes
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from ctypes import wintypes

GEMINI_URL = "https://gemini.google.com"
MODES = ("Auto", "Helium", "Neon", "Carbon")
LEVELS = ("Low", "Medium", "High")
POLL_SECONDS = 0.35
STEAL_SECONDS = 3.0      # Gemini taking the keyboard this soon after our action is not the user
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_one_at_a_time = threading.Lock()  # there is only one Gemini window to type into


# ------------------------------------------------------------ pure helpers
def render_markdown(node) -> str:
    """Turn a reply's accessibility subtree (see `snapshot`) back into markdown."""
    text = "".join(_render(child, 0) for child in node.get("children") or [])
    lines = [line.rstrip() for line in text.split("\n")]
    out: list[str] = []
    fenced = False
    for line in lines:
        if line.startswith("```"):
            fenced = not fenced
        if not line and not fenced and (not out or not out[-1]):
            continue
        out.append(line)
    return "\n".join(out).strip()


def _plain(node) -> str:
    if not node.get("children"):
        return node.get("name") or ""
    return "".join(_plain(child) for child in node["children"])


def _render(node, depth: int) -> str:
    kind = (node.get("kind") or "").lower()
    children = node.get("children") or []
    name = node.get("name") or ""
    if kind == "button":
        return ""
    if kind == "codeblock":
        return f"\n\n```{node.get('lang') or ''}\n{name.strip(chr(10))}\n```\n\n"
    if kind == "code":
        code = _plain(node)
        return f"\n```\n{code.strip(chr(10))}\n```\n" if "\n" in code.strip() else f"`{code}`"
    if kind == "link":
        label = _plain(node) or name
        url = node.get("url") or ""
        return f"[{label}]({url})" if url.startswith("http") else label
    if kind == "heading":
        return f"\n\n### {_plain(node).strip()}\n\n"
    if kind == "list":
        items = []
        number = 0
        for child in children:
            body = "".join(_render(c, depth + 1) for c in child.get("children") or []) or (child.get("name") or "")
            body = body.strip()
            marker = "-"
            head = body.split(" ", 1)[0]
            if head.rstrip(".").isdigit() and head.endswith("."):
                number += 1
                marker, body = head, body[len(head):].strip()
            elif body[:1] in "•◦▪":
                body = body[1:].strip()
            if body:
                items.append("  " * depth + f"{marker} {body}")
        return "\n" + "\n".join(items) + "\n"
    if kind == "table":
        rows = []
        for row in _find_kinds(node, ("row", "data item", "dataitem")):
            cells = [_plain(cell).strip().replace("|", "\\|") for cell in row.get("children") or []]
            if cells:
                rows.append("| " + " | ".join(cells) + " |")
        if rows:
            rows.insert(1, "|" + " --- |" * (rows[0].count("|") - 1))
            return "\n\n" + "\n".join(rows) + "\n\n"
    if not children:
        return name
    inner = "".join(_render(child, depth) for child in children)
    return f"\n\n{inner.strip()}\n\n" if kind == "group" else inner


def _find_kinds(node, kinds):
    for child in node.get("children") or []:
        if (child.get("kind") or "").lower() in kinds:
            yield child
        else:
            yield from _find_kinds(child, kinds)


def stream_event(sent: str, current: str) -> dict | None:
    """The event that brings a client holding `sent` up to `current`."""
    if current == sent or not current:
        return None
    if current.startswith(sent):
        return {"type": "delta", "text": current[len(sent):]}
    return {"type": "replace", "text": current}


def mode_from_button(label: str) -> str:
    """'Open mode picker, currently Neon' -> 'Neon'."""
    tail = (label or "").rsplit("currently", 1)[-1].strip(" .")
    return next((m for m in MODES if m.lower() in tail.lower()), tail)


def level_from_button(label: str) -> str:
    """'Open mode picker, currently Neon High' -> 'High' ('' when not shown)."""
    words = (label or "").rsplit("currently", 1)[-1].split()
    return next((lv for lv in LEVELS if lv in words), "")


def radio_matches(name: str, wanted: str) -> bool:
    """Menu rows read like 'Selected Deeper analysis Neon' or 'Selected High Extra thorough'."""
    words = (name or "").split()
    if words[:1] == ["Selected"]:
        words = words[1:]
    if wanted in LEVELS:
        return words[:1] == [wanted]
    return wanted in words


def with_history(prompt: str, history: list) -> str:
    """A new Gemini chat knows nothing: give it the last turns of the Orion chat."""
    turns = []
    for item in (history or [])[-6:]:
        role = "Me" if item.get("role") == "user" else "You"
        content = str(item.get("content") or "").strip()
        if content:
            turns.append(f"{role}: {content[:1500]}")
    if not turns:
        return prompt
    return "Our conversation so far:\n" + "\n".join(turns) + "\n\nNow answer this:\n" + prompt


# ------------------------------------------------------------ used by the server
def _command(*args: str) -> list[str]:
    return [sys.executable, "-u", os.path.abspath(__file__), *args]


def restore_window() -> None:
    """Put Gemini's window back if a killed worker left it see-through."""
    try:
        subprocess.run(_command("--restore"), capture_output=True, timeout=30, creationflags=_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        pass


def stop_reply() -> None:
    """Press Gemini's own Stop button."""
    try:
        subprocess.run(_command("--stop"), capture_output=True, timeout=30, creationflags=_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        pass


def stream_reply(prompt: str, *, mode: str = "", level: str = "", chat_url: str = "",
                 history: list | None = None, timeout: float = 240.0, cancelled=None,
                  task: bool = False, folder: str = ""):
    """Yield the worker's events for one message; the last is `done`, `error` or `stopped`."""
    if not _one_at_a_time.acquire(blocking=False):
        yield {"type": "error", "text": "Gemini is still answering another chat. Wait for it to finish."}
        return
    proc = None
    try:
        proc = subprocess.Popen(
            _command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace", creationflags=_NO_WINDOW,
        )
        proc.stdin.write(json.dumps({"prompt": prompt, "mode": mode, "level": level, "chat_url": chat_url,
                                     "history": history or [], "timeout": timeout,
                                     "task": task, "folder": folder}))
        proc.stdin.close()
        lines: queue.Queue = queue.Queue()

        def read(out=proc.stdout):
            for line in out:
                lines.put(line)
            lines.put(None)

        threading.Thread(target=read, daemon=True).start()
        deadline = time.time() + timeout + 60
        while True:
            if cancelled and cancelled():
                proc.kill()
                stop_reply()
                yield {"type": "stopped"}
                return
            if time.time() > deadline:
                yield {"type": "error", "text": "Gemini did not answer in time."}
                return
            try:
                line = lines.get(timeout=0.2)
            except queue.Empty:
                continue
            if line is None:
                yield {"type": "error", "text": "The Gemini app driver stopped without an answer."}
                return
            try:
                event = json.loads(line)
            except ValueError:
                continue
            yield event
            if event.get("type") in ("done", "error"):
                return
    except OSError as exc:
        yield {"type": "error", "text": f"Could not start the Gemini app driver: {exc}"}
    finally:
        if proc is not None:
            try:
                proc.wait(timeout=10)      # let it hand the window back itself
            except subprocess.TimeoutExpired:
                proc.kill()
                restore_window()
        _one_at_a_time.release()


# ------------------------------------------------------------ Windows / UIA
class GeminiError(RuntimeError):
    pass


def emit(**event) -> None:
    sys.stdout.write(json.dumps(event, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _process_name(hwnd) -> str:
    pid = wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid.value)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        ok = ctypes.windll.kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
        return buf.value.rsplit("\\", 1)[-1].lower() if ok else ""
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)


class RenderingWindow:
    """Keep a covered Gemini window drawing without the user seeing it.

    The original window style is stored on the window itself, so any later
    process can put it back even if this one is killed half way.
    """

    SAVED, MINIMIZED = "OrionSavedStyle", "OrionWasMinimized"
    EXSTYLE, LAYERED, CLICK_THROUGH = -20, 0x00080000, 0x00000020
    NO_MOVE_SIZE_ACTIVATE = 0x0013

    def __init__(self, hwnd: int):
        self.hwnd = hwnd
        self.owner, self.acted_at = 0, 0.0      # whose keyboard it was, and our last action
        user = self.user = ctypes.WinDLL("user32")
        user.GetPropW.restype = wintypes.HANDLE
        user.GetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
        user.SetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.HANDLE]
        user.RemovePropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
        user.GetForegroundWindow.restype = wintypes.HWND
        user.WindowFromPoint.restype = wintypes.HWND
        user.WindowFromPoint.argtypes = [wintypes.POINT]
        user.GetAncestor.restype = wintypes.HWND
        user.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 4 + [wintypes.UINT]

    def covered(self) -> bool:
        """Minimized, or another window sits over every sampled point."""
        if self.user.IsIconic(self.hwnd):
            return True
        rect = wintypes.RECT()
        self.user.GetWindowRect(self.hwnd, ctypes.byref(rect))
        for fx in (0.2, 0.5, 0.8):
            for fy in (0.2, 0.5, 0.8):
                point = wintypes.POINT(int(rect.left + (rect.right - rect.left) * fx),
                                       int(rect.top + (rect.bottom - rect.top) * fy))
                if self.user.GetAncestor(self.user.WindowFromPoint(point), 2) == self.hwnd:
                    return False
        return True

    def hidden_by_us(self) -> bool:
        return bool(self.user.GetPropW(self.hwnd, self.SAVED))

    def keep_drawing(self) -> None:
        """Call often: hides a covered window on top, hands it back the moment the user picks it."""
        if self.foreground() == self.hwnd:
            if not self.settle() and self.user_chose():
                self.restore(user_wants_it=True)
            return
        self.remember()                                   # whoever has the keyboard now gets it back
        if self.hidden_by_us() or not self.covered():
            return
        style = self.user.GetWindowLongW(self.hwnd, self.EXSTYLE)
        minimized = bool(self.user.IsIconic(self.hwnd))
        self.user.SetPropW(self.hwnd, self.SAVED, (style & 0xFFFFFFFF) + 1)
        if minimized:
            self.user.SetPropW(self.hwnd, self.MINIMIZED, 1)
        self.user.SetWindowLongW(self.hwnd, self.EXSTYLE, style | self.LAYERED | self.CLICK_THROUGH)
        self.user.SetLayeredWindowAttributes(self.hwnd, 0, 1, 2)      # alpha 1 of 255
        if minimized:
            self.user.ShowWindow(self.hwnd, 4)                        # shown, not focused
        self.user.SetWindowPos(self.hwnd, -1, 0, 0, 0, 0, self.NO_MOVE_SIZE_ACTIVATE)

    def foreground(self) -> int:
        return self.user.GetForegroundWindow() or 0

    def remember(self) -> None:
        """Note who has the keyboard before touching Gemini."""
        current = self.foreground()
        if current != self.hwnd:
            self.owner = current

    def settle(self) -> bool:
        """Give the keyboard back when Gemini takes it. False: the user chose Gemini, or we cannot."""
        if not self.owner:
            return False
        # Hidden, it is see-through and click-through, so only the taskbar or Alt+Tab can pick it,
        # however long after our action Gemini grabs the keyboard.
        if not self.hidden_by_us() and time.time() - self.acted_at > STEAL_SECONDS:
            return False
        if self.foreground() == self.hwnd and self.user_chose():
            return False
        if self.foreground() == self.hwnd:
            self.give_focus(self.owner)
        return True

    def user_chose(self) -> bool:
        """Alt held (Alt+Tab) or the pointer on a taskbar: the user is switching windows."""
        if self.user.GetAsyncKeyState(0x12) & 0x8000:
            return True
        point, name = wintypes.POINT(), ctypes.create_unicode_buffer(64)
        self.user.GetCursorPos(ctypes.byref(point))
        under = self.user.GetAncestor(self.user.WindowFromPoint(point), 2)
        self.user.GetClassNameW(wintypes.HWND(under), name, 64)
        return name.value in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd")

    def give_focus(self, to: int) -> None:
        kernel = ctypes.windll.kernel32
        mine = kernel.GetCurrentThreadId()
        theirs = self.user.GetWindowThreadProcessId(self.foreground(), None)
        self.user.AttachThreadInput(mine, theirs, True)
        self.user.SetForegroundWindow(to)
        self.user.AttachThreadInput(mine, theirs, False)

    def restore(self, user_wants_it: bool = False) -> None:
        saved = self.user.GetPropW(self.hwnd, self.SAVED)
        if not saved:
            return
        minimized = bool(self.user.GetPropW(self.hwnd, self.MINIMIZED))
        self.user.SetWindowPos(self.hwnd, -2, 0, 0, 0, 0, self.NO_MOVE_SIZE_ACTIVATE)
        if not user_wants_it:                                         # back under the other windows
            self.user.SetWindowPos(self.hwnd, 1, 0, 0, 0, 0, self.NO_MOVE_SIZE_ACTIVATE)
        self.user.SetWindowLongW(self.hwnd, self.EXSTYLE, ctypes.c_long(saved - 1).value)
        if minimized and not user_wants_it:
            self.user.ShowWindow(self.hwnd, 7)                        # minimized, not focused
        self.user.RemovePropW(self.hwnd, self.SAVED)
        self.user.RemovePropW(self.hwnd, self.MINIMIZED)


def walk(control, max_depth: int = 40, depth: int = 0):
    """Depth-first over a control's descendants."""
    for child in control.GetChildren():
        yield child
        if depth < max_depth:
            yield from walk(child, max_depth, depth + 1)


def first(control, predicate, max_depth: int = 40):
    return next((c for c in walk(control, max_depth) if predicate(c)), None)


class GeminiApp:
    def __init__(self):
        import uiautomation as auto
        self.auto = auto
        auto.SetGlobalSearchTimeout(1)
        self.window = self._find_window()
        self.screen = RenderingWindow(self.window.NativeWindowHandle)
        self._doc = None

    def _find_window(self):
        for window in self.auto.GetRootControl().GetChildren():
            if window.ClassName != "Chrome_WidgetWin_1" or window.Name != "Gemini":
                continue
            if _process_name(window.NativeWindowHandle) == "gemini.exe":
                return window
        raise GeminiError("The Gemini app window was not found. Open Gemini and try again.")

    def _value(self, control) -> str:
        try:
            return control.GetValuePattern().Value or ""
        except Exception:
            return ""

    def document(self):
        if self._doc is not None and self._value(self._doc).startswith(GEMINI_URL):
            return self._doc
        for _ in range(20):
            self._doc = first(
                self.window,
                lambda c: c.ControlTypeName == "DocumentControl" and self._value(c).startswith(GEMINI_URL),
                max_depth=14,
            )
            if self._doc is not None:
                return self._doc
            time.sleep(0.3)
        raise GeminiError("Gemini is open but its chat page is not readable yet. Sign in there, then try again.")

    def url(self) -> str:
        return self._value(self.document())

    def invoke(self, control) -> None:
        control.GetInvokePattern().Invoke()

    @contextlib.contextmanager
    def keeping_focus(self, guard: bool = True):
        """Gemini focuses itself after some actions: give the keyboard straight back."""
        self.screen.remember()
        self.screen.acted_at = time.time()
        finished = threading.Event()

        def watch():                                # the action itself can take seconds
            while not finished.wait(0.05):
                self.screen.acted_at = time.time()
                self.screen.settle()

        watcher = threading.Thread(target=watch, daemon=True)
        if guard:                                   # not for menus: they close without focus
            watcher.start()
        try:
            yield
        finally:
            finished.set()
            if guard:
                watcher.join(timeout=1)
            self.screen.acted_at = time.time()
            for _ in range(8):                      # the focus change can also arrive late
                time.sleep(0.1)
                self.screen.settle()

    def open_chat(self, chat_url: str) -> bool:
        """Show `chat_url` if it is open or listed; otherwise start a new chat."""
        if chat_url and self.url() == chat_url:
            return True
        link = None
        if chat_url:
            link = first(self.document(), lambda c: c.ControlTypeName == "HyperlinkControl" and self._value(c) == chat_url)
        resumed = link is not None
        if link is None:
            link = first(self.document(), lambda c: c.ControlTypeName == "HyperlinkControl" and c.Name == "New chat")
        if link is None:
            raise GeminiError("Could not find Gemini's New chat button.")
        with self.keeping_focus():
            self.invoke(link)
            time.sleep(0.6)
        self._doc = None
        return resumed

    def mode_button(self):
        return first(self.document(), lambda c: c.ControlTypeName == "ButtonControl" and c.Name.startswith("Open mode picker"))

    def _menu_row(self, predicate):
        for _ in range(12):
            time.sleep(0.25)
            row = first(self.window, predicate)
            if row is not None:
                return row
        return None

    def _close_menu(self) -> None:
        try:
            self.mode_button().GetExpandCollapsePattern().Collapse()
        except Exception:
            pass

    def _choose(self, wanted: str, submenu: str = "") -> None:
        """Open the picker (and `submenu`), then pick the radio row for `wanted`."""
        with self.keeping_focus(guard=False):
            self._pick(wanted, submenu)

    def _pick(self, wanted: str, submenu: str) -> None:
        self.mode_button().GetExpandCollapsePattern().Expand()
        if submenu:
            entry = self._menu_row(lambda c: c.ControlTypeName == "MenuItemControl" and c.Name == submenu)
            if entry is None:
                self._close_menu()
                raise GeminiError(f"This Gemini chat offers no {submenu.lower()} setting.")
            entry.GetExpandCollapsePattern().Expand()
        row = self._menu_row(lambda c: c.ControlTypeName == "RadioButtonControl" and radio_matches(c.Name, wanted))
        if row is None or not row.IsEnabled:
            self._close_menu()
            raise GeminiError(f"Gemini does not offer {wanted} on this account right now.")
        if not (row.Name or "").startswith("Selected"):
            try:
                row.GetInvokePattern().Invoke()
            except Exception:
                row.GetSelectionItemPattern().Select()
            time.sleep(0.6)
        self._close_menu()
        time.sleep(0.3)

    def select_mode(self, mode: str, level: str = "") -> tuple[str, str]:
        button = self.mode_button()
        if button is None:
            raise GeminiError("Could not find Gemini's model picker.")
        if mode and mode.lower() != mode_from_button(button.Name).lower():
            self._choose(mode)
            selected = mode_from_button(self.mode_button().Name)
            if selected.lower() != mode.lower():
                raise GeminiError(f"Could not switch Gemini to {mode} (it is still on {selected}).")
        # The button names the level only when it is not Low.
        if level and level != (level_from_button(self.mode_button().Name) or "Low"):
            self._choose(level, submenu="Thinking level")
        label = self.mode_button().Name
        return mode_from_button(label), level_from_button(label) or level

    def _named_button(self, name: str):
        return first(self.document(), lambda c: c.ControlTypeName == "ButtonControl" and c.Name == name)

    def use_task_mode(self, task: bool) -> None:
        """A new chat's Chat | Task switch. It toggles without focus; it cannot be invoked."""
        button = None
        for _ in range(12):
            button = self._named_button("Task" if task else "Chat")
            if button is not None:
                break
            time.sleep(0.25)
        toggle = button.GetPattern(self.auto.PatternId.TogglePattern) if button is not None else None
        if toggle is None:
            if task:
                raise GeminiError("This Gemini app shows no Task mode on a new chat.")
            return
        if toggle.ToggleState != 1:
            with self.keeping_focus():
                toggle.Toggle()
                time.sleep(1.0)

    def attach_folder(self, folder: str) -> None:
        """Point a new task at `folder` (it must have been added in Gemini once)."""
        folder = os.path.normpath(folder)
        leaf = os.path.basename(folder)

        def attached() -> bool:
            return self._named_button(leaf) is not None and self._named_button("Remove attached folders") is not None

        opener = None
        for _ in range(16):              # the folder controls render after the Task switch
            if attached():
                return
            opener = self._named_button("Folder")
            if opener is not None:
                break
            time.sleep(0.5)
        if opener is None:
            raise GeminiError("Gemini shows no folder menu for this task.")

        def row(control) -> bool:
            name = control.Name or ""
            return control.ControlTypeName != "GroupControl" and (
                folder.lower() in name.lower() or name.startswith(leaf))

        with self.keeping_focus(guard=False):
            opener.GetExpandCollapsePattern().Expand()
            item = self._menu_row(row)
            if item is None:
                raise GeminiError(f"Add the folder {folder} once in the Gemini app (Task > Folder).")
            self.invoke(item)
            time.sleep(1.0)
        if not attached():
            raise GeminiError(f"Gemini did not attach the folder {leaf}.")

    def turns(self) -> list:
        history = first(self.document(), lambda c: c.AutomationId == "chat-history")
        if history is None:
            return []
        return [c for c in walk(history, 2) if "conversation-container" in (c.ClassName or "")]

    def snapshot(self, control) -> dict:
        kind = control.LocalizedControlType or ""
        # Gemini's suggestion cards are not part of the answer.
        children = [c for c in control.GetChildren() if "elicitations-container" not in (c.ClassName or "")]
        code = next((c for c in children if c.Name == "Code snippet"), None)
        if code is not None:                  # its siblings are the header: language label and buttons
            found = re.search(r"language-([\w+#.-]+)", code.ClassName or "")
            text = "".join(leaf.Name or "" for leaf in walk(code) if not leaf.GetChildren())
            block = {"kind": "codeblock", "name": text, "lang": found.group(1) if found else "", "children": []}
            return {"kind": kind, "name": "", "children": [block]}
        node = {"kind": kind, "name": control.Name or "", "children": [self.snapshot(c) for c in children]}
        if kind == "link":
            node["url"] = self._value(control)
        return node

    def reply_of(self, turn) -> tuple[str, bool]:
        """(markdown so far, whether the reply's action bar is up)."""
        body = first(turn, lambda c: (c.AutomationId or "").startswith("model-response-message-content"))
        finished = first(turn, lambda c: c.ControlTypeName == "ButtonControl" and c.Name == "Copy") is not None
        return (render_markdown(self.snapshot(body)) if body is not None else ""), finished

    def composer(self):
        box = first(self.document(), lambda c: c.ControlTypeName == "EditControl" and "Gemini" in (c.Name or ""))
        if box is None:
            raise GeminiError("Could not find Gemini's message box.")
        return box

    def button(self, prefix: str):
        return first(
            self.document(),
            lambda c: c.ControlTypeName == "ButtonControl" and (c.Name or "").lower().startswith(prefix),
        )

    def send(self, prompt: str) -> None:
        with self.keeping_focus():
            self.composer().GetValuePattern().SetValue(prompt)
            send = None
            for _ in range(16):
                time.sleep(0.25)
                send = self.button("send")
                if send is not None and send.IsEnabled:
                    break
            if send is None:
                raise GeminiError("Gemini did not accept the message (no Send button appeared).")
            self.invoke(send)


def run(request: dict) -> None:
    app = GeminiApp()
    app.screen.restore()          # a killed earlier run may have left it see-through
    try:
        app.screen.keep_drawing()
        time.sleep(0.4)
        _exchange(app, request)
    finally:
        app.screen.settle()       # never finish with Gemini holding the keyboard
        app.screen.restore()


def _exchange(app: "GeminiApp", request: dict) -> None:
    timeout = float(request.get("timeout") or 240)
    chat_url = request.get("chat_url") or ""
    if app.button("stop") is not None:
        raise GeminiError("Gemini is still answering another message. Wait for it to finish.")
    emit(type="status", text="Opening Gemini")
    resumed = app.open_chat(chat_url)
    task = bool(request.get("task"))
    if not resumed:
        app.use_task_mode(task)
        if task and request.get("folder"):
            app.attach_folder(request["folder"])
    # Gemini offers no thinking level inside a task.
    mode, level = app.select_mode(request.get("mode") or "", "" if task else request.get("level") or "")
    level = level or ("" if task else "Low")
    label = f"{mode} {level}".strip()
    prompt = request.get("prompt") or ""
    if not resumed:
        prompt = with_history(prompt, request.get("history") or [])
    before = {t.AutomationId for t in app.turns()}
    app.send(prompt)
    doing = "is working on the task" if task else "is thinking"
    emit(type="status", text=f"Gemini {label} {doing}", mode=mode, level=level)

    deadline = time.time() + timeout
    sent = ""
    turn = None
    last_change = time.time()
    warned = False
    settle_quiet, give_up_quiet = (5.0, 30.0) if task else (0.8, 6.0)   # a task pauses between steps
    while time.time() < deadline:
        time.sleep(POLL_SECONDS)
        app.screen.keep_drawing()
        if turn is None:
            turn = next((t for t in app.turns() if t.AutomationId not in before), None)
            continue
        try:
            text, finished = app.reply_of(turn)
        except Exception:
            turn = None          # the page re-rendered; find the turn again
            continue
        event = stream_event(sent, text)
        if event:
            emit(**event)
            sent, last_change = text, time.time()
            continue
        quiet = time.time() - last_change
        generating = app.button("stop") is not None
        if sent and not generating and ((finished and quiet > settle_quiet) or quiet > give_up_quiet):
            break
        if not generating and quiet > 8 and not warned and app.button("allow") is not None:
            warned = True
            emit(type="status", text="Gemini is waiting for your permission in its own window")
    if not sent:
        raise GeminiError("Gemini did not answer in time.")
    emit(type="done", text=sent, mode=mode, level=level, chat_url=app.url(), timed_out=time.time() >= deadline)


def stop() -> None:
    app = GeminiApp()
    app.screen.restore()
    button = app.button("stop")
    if button is not None:
        app.invoke(button)
    emit(type="done", text="", stopped=button is not None)


def main() -> None:
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    try:
        if "--restore" in sys.argv:
            GeminiApp().screen.restore()
        elif "--stop" in sys.argv:
            stop()
        else:
            run(json.loads(sys.stdin.read() or "{}"))
    except GeminiError as exc:
        emit(type="error", text=str(exc))
    except Exception as exc:  # a changed Gemini layout must surface, not hang
        emit(type="error", text=f"Gemini app automation failed: {exc.__class__.__name__}: {exc}")


if __name__ == "__main__":
    main()
