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
LOST_TRIES = 8     # times Windows may drop the connection to the page during one answer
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


def stop_reply(home: dict | None = None) -> None:
    """Press Gemini's own Stop button, then show the conversation the user had open before (`home`)."""
    try:
        subprocess.run(_command("--stop"), input=json.dumps(home or {}), capture_output=True, text=True, encoding="utf-8",
                       timeout=45, creationflags=_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        pass


def stream_reply(prompt: str, *, mode: str = "", level: str = "", chat_url: str = "",
                 history: list | None = None, timeout: float = 240.0, cancelled=None,
                  task: bool = False, folder: str = "", restore: bool = False, tool: str = ""):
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
                                     "task": task, "folder": folder, "restore": restore, "tool": tool}))
        proc.stdin.close()
        lines: queue.Queue = queue.Queue()

        def read(out=proc.stdout):
            for line in out:
                lines.put(line)
            lines.put(None)

        threading.Thread(target=read, daemon=True).start()
        deadline = time.time() + timeout + 60
        home = None
        while True:
            if cancelled and cancelled():
                proc.kill()
                stop_reply(home)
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
            if event.get("type") == "home":      # for stop_reply only
                home = event
                continue
            if "gemini asks" in str(event.get("text") or "").lower() and event.get("type") == "status":
                deadline += ASK_SECONDS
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


NEW_CHAT_URL = "https://gemini.google.com/app"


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
        if self.foreground() == self.hwnd and self.user.IsIconic(self.hwnd):
            self.give_focus(self.window_below())          # Windows can leave a minimized window active
        elif self.foreground() == self.hwnd:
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

    def window_below(self) -> int:
        """The next window the user can see, else the desktop."""
        self.user.GetWindow.restype = self.user.GetShellWindow.restype = wintypes.HWND
        self.user.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
        at = self.user.GetWindow(self.hwnd, 0)                         # the topmost one
        while at:
            if (at != self.hwnd and self.user.IsWindowVisible(wintypes.HWND(at)) and not self.user.IsIconic(wintypes.HWND(at))
                    and self.user.GetWindowTextLengthW(wintypes.HWND(at))
                    and not self.user.GetWindowLongW(wintypes.HWND(at), self.EXSTYLE) & 0x08000080):   # not a tool or no-focus window
                return at
            at = self.user.GetWindow(at, 2)
        return self.user.GetShellWindow() or 0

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
        self.user.SetForegroundWindow(wintypes.HWND(to))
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


OPEN_SECONDS = 45      # a cold start of the app
PAGE_SECONDS = 30      # its page, which a window that was just opened or minimized shows late


def _open_app() -> None:
    """Start the Gemini app the user picked as this chat's model."""
    import gemini_desktop_bridge

    exe = gemini_desktop_bridge.find_gemini_desktop_exe()
    if not exe:
        raise GeminiError("The Gemini app is not installed on this PC. Install it, or pick another model.")
    emit(type="status", text="Starting the Gemini app")
    quiet = subprocess.STARTUPINFO()
    quiet.dwFlags, quiet.wShowWindow = subprocess.STARTF_USESHOWWINDOW, 7      # minimized, not focused
    subprocess.Popen([exe], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
                     startupinfo=quiet, creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)


class GeminiApp:
    def __init__(self, may_open: bool = False):
        import uiautomation as auto
        self.auto = auto
        auto.SetGlobalSearchTimeout(1)
        before = ctypes.windll.user32.GetForegroundWindow() or 0
        self.window, opened = self._find_window(may_open)
        self.screen = RenderingWindow(self.window.NativeWindowHandle)
        if opened:      # the keyboard goes back to where it was
            self.screen.owner, self.screen.acted_at = before, time.time()
            self.screen.settle()
        self._doc = None

    def _find_window(self, may_open: bool = False):
        """(its window, whether it had to be started)"""
        window = self._window_now()
        if window is not None or not may_open:
            if window is None:
                raise GeminiError("The Gemini app window was not found. Open Gemini and try again.")
            return window, False
        _open_app()
        until = time.time() + OPEN_SECONDS
        while time.time() < until:
            time.sleep(0.5)
            window = self._window_now()
            if window is not None:
                return window, True
        raise GeminiError("The Gemini app was started but showed no window. Open it once yourself, then try again.")

    def attach_again(self) -> None:
        """Take hold of the same window afresh after Windows dropped the connection to it."""
        self._doc = None
        window = self._window_now()
        if window is not None and window.NativeWindowHandle == self.screen.hwnd:
            self.window = window

    def _window_now(self):
        for window in self.auto.GetRootControl().GetChildren():
            if window.ClassName != "Chrome_WidgetWin_1" or window.Name != "Gemini":
                continue
            if _process_name(window.NativeWindowHandle) == "gemini.exe":
                return window
        return None

    def _value(self, control) -> str:
        try:
            return control.GetValuePattern().Value or ""
        except Exception:
            return ""

    def document(self):
        if self._doc is not None and self._value(self._doc).startswith(GEMINI_URL):
            return self._doc
        until = time.time() + PAGE_SECONDS
        while time.time() < until:
            self._doc = first(
                self.window,
                lambda c: c.ControlTypeName == "DocumentControl" and self._value(c).startswith(GEMINI_URL),
                max_depth=14,
            )
            if self._doc is not None:
                return self._doc
            if first(self.window, lambda c: c.ControlTypeName == "DocumentControl" and "accounts.google.com" in self._value(c), max_depth=14):
                raise GeminiError("The Gemini app is waiting for you to sign in. Sign in there, then try again.")
            self.screen.keep_drawing()      # minimized, it has no page: shown without taking the keyboard
            time.sleep(0.3)
        raise GeminiError("The Gemini app is open but its chat page did not load in time. Check the internet connection, then try again.")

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
        for _ in range(16 if chat_url else 0):   # the list of chats is redrawn after a page change
            link = first(self.document(), lambda c: c.ControlTypeName == "HyperlinkControl" and self._value(c) == chat_url)
            if link is not None:
                break
            time.sleep(0.4)
            self._doc = None
        resumed = link is not None
        if link is None:
            link = first(self.document(), lambda c: c.ControlTypeName == "HyperlinkControl" and c.Name == "New chat")
        if link is None:
            raise GeminiError("Could not find Gemini's New chat button.")
        wanted = chat_url if resumed else NEW_CHAT_URL
        for _ in range(4):                       # a page that is still loading ignores the press
            with self.keeping_focus():
                self.invoke(link)
                time.sleep(0.6)
            for _ in range(8):
                self._doc = None
                if self.url().split("?")[0].rstrip("/") == wanted:
                    return resumed
                time.sleep(0.4)
                self.screen.keep_drawing()
            link = first(self.document(), lambda c: c.ControlTypeName == "HyperlinkControl"
                         and (self._value(c) == chat_url if resumed else c.Name == "New chat")) or link
        raise GeminiError("Gemini did not open the chat." if resumed else "Gemini did not open a new chat.")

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
        pressed, seen = 0.0, False
        for _ in range(40 if task else 16):   # a page that is still loading shows the switch late, or ignores the press
            self._doc = None
            button = self._named_button("Task" if task else "Chat")
            toggle = button.GetPattern(self.auto.PatternId.TogglePattern) if button is not None else None
            if toggle is not None:
                seen = True
                if toggle.ToggleState == 1:
                    return
                if time.time() - pressed > 2.5:
                    with self.keeping_focus():
                        toggle.Toggle()
                    pressed = time.time()
            time.sleep(0.4)
            self.screen.keep_drawing()
        if task:
            raise GeminiError("Gemini did not switch to Task mode." if seen else "This Gemini app shows no Task mode on a new chat.")

    def use_image_tool(self) -> str:
        """Turn on Gemini's image maker (Nano Banana) from its tools menu. Returns its name, or '' where Gemini offers none."""
        opener = self._named_button("Upload & tools")
        if opener is None:
            return ""
        try:
            with self.keeping_focus(guard=False):
                opener.GetExpandCollapsePattern().Expand()
                row = self._menu_row(lambda c: c.ControlTypeName in ("MenuItemControl", "CheckBoxControl", "ButtonControl", "RadioButtonControl")
                                     and bool(re.search(r"nano banana|(create|make|generate) images?", c.Name or "", re.I)))
                if row is None:
                    opener.GetExpandCollapsePattern().Collapse()
                    return ""
                name = (row.Name or "").splitlines()[0][:60]
                self.invoke(row)
                time.sleep(0.6)
                return name
        except Exception:  # noqa: BLE001 - optional: a task can make pictures without it
            return ""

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

    def asking(self, turn) -> str:
        """The permission question Gemini has open in this reply, or ''. Only the user may answer it."""
        if first(turn, lambda c: c.ControlTypeName == "ButtonControl" and (c.Name or "").lower().startswith("allow")) is None:
            return ""
        line = first(turn, lambda c: c.ControlTypeName == "TextControl" and (c.Name or "").strip().endswith("?"))
        return " ".join(line.Name.split())[:160] if line is not None else "Gemini needs your permission to go on"

    def step_of(self, turn) -> str:
        """What Gemini says it is doing right now, such as "Generating the first picture"."""
        try:
            bar = first(turn, lambda c: c.ControlTypeName == "StatusBarControl")
            line = first(bar, lambda c: c.ControlTypeName == "TextControl" and (c.Name or "").strip()) if bar is not None else None
            return " ".join(line.Name.split())[:120] if line is not None else ""
        except Exception:  # noqa: BLE001 - only a progress line; the page may be redrawing
            return ""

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


ASK_SECONDS = 300      # how long the user has to answer a permission question in Gemini


def run(request: dict) -> None:
    app = GeminiApp(may_open=True)
    app.screen.restore()          # a killed earlier run may have left it see-through
    try:
        app.screen.keep_drawing()
        time.sleep(0.4)
        _exchange(app, request)
    finally:
        app.screen.settle()       # never finish with Gemini holding the keyboard
        app.screen.restore()


def _exchange(app: "GeminiApp", request: dict) -> None:
    for _ in range(8):       # a minimized window shows its last picture until it draws again
        if app.button("stop") is None:
            break
        time.sleep(0.5)
        app._doc = None
    else:
        raise GeminiError("Gemini is still answering another message. Wait for it to finish.")
    home = None
    if request.get("restore"):
        button = app.mode_button()
        home = (app.url(), mode_from_button(button.Name), level_from_button(button.Name)) if button is not None else None
        if home:
            emit(type="home", url=home[0], mode=home[1], level=home[2])
    try:
        done = _ask(app, request)
    finally:
        if home:
            _go_home(app, *home)
    emit(**done)


def _go_home(app: "GeminiApp", url: str, mode: str, level: str) -> None:
    """Back to the conversation and model the user had before. Never hides the answer or the real error."""
    try:
        if app.button("stop") is not None:      # timed out: leaving would not stop it, so leave it in view
            return
        app.open_chat(url)
        time.sleep(0.8)
        app.select_mode(mode if mode in MODES else "")
        if level:
            with contextlib.suppress(GeminiError):     # a task offers no thinking level
                app.select_mode("", level)
        emit(type="status", text=f"Gemini is back on {mode} {level}".strip())
    except Exception as exc:  # noqa: BLE001
        emit(type="status", text=f"Gemini could not be put back on {mode}: {exc}")


def _ask(app: "GeminiApp", request: dict) -> dict:
    timeout = float(request.get("timeout") or 240)
    chat_url = request.get("chat_url") or ""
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
    if request.get("tool") == "image":
        picked = app.use_image_tool()
        emit(type="status", text=f"Gemini: {picked} is on" if picked else f"Gemini {label} picks its own image model")
    prompt = request.get("prompt") or ""
    if not resumed:
        prompt = with_history(prompt, request.get("history") or [])
    before = {t.AutomationId for t in app.turns()}
    app.send(prompt)
    doing = "is working on the task" if task else "is thinking"
    emit(type="status", text=f"Gemini {label} {doing}", mode=mode, level=level)

    deadline = time.time() + timeout
    sent = shown_step = asked = ""
    turn = None
    last_change = time.time()
    warned = False
    lost = 0
    settle_quiet, give_up_quiet = (5.0, 30.0) if task else (0.8, 6.0)   # a task pauses between steps
    while time.time() < deadline:
        time.sleep(POLL_SECONDS)
        app.screen.keep_drawing()
        try:
            if turn is None:
                turn = next((t for t in app.turns() if t.AutomationId not in before), None)
                continue
            try:
                text, finished = app.reply_of(turn)
            except Exception:
                turn = None          # the page re-rendered; find the turn again
                continue
            question = app.asking(turn)
            if question:         # its box has a Copy button too, so it looks like a finished answer
                if not asked:
                    asked = question
                    emit(type="status", text=f"Gemini asks in its own window: {question}")
                    deadline = max(deadline, time.time() + ASK_SECONDS)
                last_change = time.time()
                continue
            asked = ""
            step = app.step_of(turn) if task and not finished else ""
            if step and step != shown_step:
                shown_step, last_change = step, time.time()
                emit(type="status", text=step)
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
        except Exception as exc:  # noqa: BLE001
            # Windows lost its hold on the page ("unable to invoke any of the subscribers"); the reply itself goes on
            lost += 1
            if exc.__class__.__name__ != "COMError" or lost > LOST_TRIES:
                raise
            app.attach_again()
            turn = None
    if asked:
        raise GeminiError(f"Gemini is waiting for your answer in its own window: {asked}")
    if not sent:
        raise GeminiError("Gemini did not answer in time.")
    return {"type": "done", "text": sent, "mode": mode, "level": level, "chat_url": app.url(), "timed_out": time.time() >= deadline}


def stop() -> None:
    home = json.loads(sys.stdin.read() or "{}")
    app = GeminiApp()
    app.screen.restore()
    try:
        app.screen.keep_drawing()       # a window that does not draw does not react either
        time.sleep(0.8)
        stopped, quiet, pressed = False, 0, 0.0
        for _ in range(40):
            app._doc = None
            sure, button = app._named_button("Yes, cancel"), app.button("stop")    # Gemini's "Cancel response generation?" about this same reply
            if sure is None and button is None:
                quiet += 1
                if quiet > 2:            # the question takes a moment to appear
                    break
            else:
                quiet = 0
                if sure is not None or time.time() - pressed > 4:
                    with app.keeping_focus():
                        app.invoke(sure or button)
                    stopped, pressed = True, time.time()
            time.sleep(0.6)
            app.screen.keep_drawing()
        if home.get("url"):
            _go_home(app, home["url"], home.get("mode") or "", home.get("level") or "")
    finally:
        app.screen.settle()
        app.screen.restore()
    emit(type="done", text="", stopped=stopped)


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
