"""Orion Computer Use Actuator (Windows Win32 + PyAutoGUI).

High-precision desktop perception and input control for Computer Use:
  - Per-Monitor DPI Awareness v2 on Windows (1:1 pixel accuracy on 125%/150%/200% displays)
  - Full-screen and cropped region (zoom) screenshots with optional click crosshair
  - Normalized coordinate space (max 1280px wide) for crisp, token-efficient vision
  - Mouse move, left/right/middle click, double/triple click, real hold-and-drag, scroll
  - Keyboard typing, single key press, multi-key hotkeys
  - Win32 window enumeration, window focus, safe app launch, and cursor position
  - Top-left corner (0,0) human-takeover failsafe
"""

from __future__ import annotations

import base64
import ctypes
import io
import os
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

if os.name == "nt":
    try:
        # Per-Monitor DPI Aware v2 so GetSystemMetrics / SetCursorPos / ImageGrab match 1:1
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass


@dataclass
class ScreenSize:
    width: int
    height: int


# Safe desktop app aliases for computer_launch_app (never uses shell=True)
_APP_ALIASES: dict[str, list[str]] = {
    "notepad": ["notepad.exe"],
    "calc": ["calc.exe"],
    "calculator": ["calc.exe"],
    "explorer": ["explorer.exe"],
    "paint": ["mspaint.exe"],
    "mspaint": ["mspaint.exe"],
    "cmd": ["cmd.exe"],
    "terminal": ["wt.exe"],
    "powershell": ["powershell.exe"],
    "edge": ["msedge.exe"],
    "chrome": ["chrome.exe"],
    "firefox": ["firefox.exe"],
    "code": ["code.cmd"],
    "vscode": ["code.cmd"],
    "spotify": ["spotify.exe"],
    "discord": ["discord.exe"],
    "word": ["winword.exe"],
    "excel": ["excel.exe"],
    "powerpoint": ["powerpnt.exe"],
}


class ComputerActuator:
    """Thread-safe Windows / PyAutoGUI computer-use actuator."""

    def __init__(self, target_max_width: int = 1280) -> None:
        self._lock = threading.Lock()
        self._pyautogui = self._try_import_pyautogui()
        self.target_max_width = max(640, int(target_max_width))
        self._last_scale_x: float = 1.0
        self._last_scale_y: float = 1.0

    @staticmethod
    def _try_import_pyautogui() -> Any:
        try:
            import pyautogui  # type: ignore
            pyautogui.FAILSAFE = False
            pyautogui.PAUSE = 0.02
            return pyautogui
        except Exception:
            return None

    @property
    def available(self) -> bool:
        return self._pyautogui is not None or os.name == "nt"

    # ------------------------------------------------------------------ #
    # Screen & Coordinate Scaling
    # ------------------------------------------------------------------ #
    def screen_size(self) -> ScreenSize:
        if os.name == "nt":
            try:
                user32 = ctypes.windll.user32
                w = int(user32.GetSystemMetrics(0))
                h = int(user32.GetSystemMetrics(1))
                if w > 0 and h > 0:
                    return ScreenSize(width=w, height=h)
            except Exception:
                pass
        if self._pyautogui is not None:
            w, h = self._pyautogui.size()
            return ScreenSize(width=int(w), height=int(h))
        return ScreenSize(width=1920, height=1080)

    def scaled_dimensions(self) -> tuple[int, int, float, float]:
        """Return (view_w, view_h, scale_x, scale_y) where real_x = int(view_x * scale_x)."""
        sz = self.screen_size()
        if sz.width <= self.target_max_width:
            return sz.width, sz.height, 1.0, 1.0
        ratio = sz.width / float(self.target_max_width)
        view_w = self.target_max_width
        view_h = max(1, int(round(sz.height / ratio)))
        return view_w, view_h, sz.width / float(view_w), sz.height / float(view_h)

    def to_real_coords(self, x: Optional[int], y: Optional[int]) -> tuple[Optional[int], Optional[int]]:
        """Map coordinates from normalized screenshot space to real physical screen pixels."""
        if x is None or y is None:
            return x, y
        _, _, sx, sy = self.scaled_dimensions()
        sz = self.screen_size()
        rx = max(0, min(sz.width - 1, int(round(x * sx))))
        ry = max(0, min(sz.height - 1, int(round(y * sy))))
        return rx, ry

    def to_view_coords(self, rx: int, ry: int) -> tuple[int, int]:
        """Map real physical screen pixels back to normalized screenshot space."""
        _, _, sx, sy = self.scaled_dimensions()
        return int(round(rx / sx)), int(round(ry / sy))

    def cursor_position(self) -> tuple[int, int]:
        """Return real physical cursor (x, y)."""
        if os.name == "nt":
            class _POINT(ctypes.Structure):
                _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
            pt = _POINT()
            if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
                return int(pt.x), int(pt.y)
        if self._pyautogui is not None:
            p = self._pyautogui.position()
            return int(p.x), int(p.y)
        return 0, 0

    def is_corner_failsafe_tripped(self) -> bool:
        """True if user yanked mouse into exact top-left (0, 0) emergency corner."""
        x, y = self.cursor_position()
        return x <= 1 and y <= 1

    def _grab_pil_image(self, region: Optional[tuple[int, int, int, int]] = None) -> Any:
        if self._pyautogui is not None:
            try:
                return self._pyautogui.screenshot(region=region)
            except Exception:
                pass
        if os.name == "nt":
            try:
                from PIL import ImageGrab  # type: ignore
                if region is not None:
                    x, y, w, h = region
                    return ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=False)
                return ImageGrab.grab(all_screens=False)
            except Exception:
                return None
        return None

    def screenshot(
        self,
        path: Optional[str | Path] = None,
        *,
        region: Optional[tuple[int, int, int, int]] = None,
        scaled: bool = True,
        crosshair: Optional[tuple[int, int]] = None,
    ) -> bytes:
        """Capture screen (or cropped region) as PNG bytes. Optionally saves to path."""
        img = self._grab_pil_image(region=region)
        if img is None:
            return b""
        if scaled and region is None and img.width > self.target_max_width:
            view_w, view_h, sx, sy = self.scaled_dimensions()
            self._last_scale_x, self._last_scale_y = sx, sy
            try:
                from PIL import Image  # type: ignore
                img = img.resize((view_w, view_h), Image.Resampling.LANCZOS)
            except Exception:
                img = img.resize((view_w, view_h))
        else:
            self._last_scale_x, self._last_scale_y = 1.0, 1.0

        if crosshair is not None:
            try:
                from PIL import ImageDraw  # type: ignore
                draw = ImageDraw.Draw(img)
                cx, cy = int(crosshair[0]), int(crosshair[1])
                r = 14
                draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(239, 68, 68), width=3)
                draw.line((cx - r - 6, cy, cx + r + 6, cy), fill=(239, 68, 68), width=2)
                draw.line((cx, cy - r - 6, cx, cy + r + 6), fill=(239, 68, 68), width=2)
            except Exception:
                pass

        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        png = buf.getvalue()
        if path is not None:
            Path(path).write_bytes(png)
        return png

    def screenshot_b64(self, **kwargs: Any) -> tuple[str, bytes]:
        png = self.screenshot(**kwargs)
        return (base64.b64encode(png).decode("ascii") if png else ""), png

    # ------------------------------------------------------------------ #
    # Mouse
    # ------------------------------------------------------------------ #
    def move_to(self, x: int, y: int, duration: float = 0.0) -> None:
        with self._lock:
            if self._pyautogui is not None:
                self._pyautogui.moveTo(int(x), int(y), duration=max(0.0, float(duration)))
            elif os.name == "nt":
                ctypes.windll.user32.SetCursorPos(int(x), int(y))

    def click(
        self,
        x: Optional[int] = None,
        y: Optional[int] = None,
        button: str = "left",
        clicks: int = 1,
    ) -> None:
        count = max(1, min(3, int(clicks)))
        with self._lock:
            if self._pyautogui is not None:
                if x is not None and y is not None:
                    self._pyautogui.click(int(x), int(y), clicks=count, interval=0.07, button=button)
                else:
                    self._pyautogui.click(clicks=count, interval=0.07, button=button)
            elif os.name == "nt":
                if x is not None and y is not None:
                    ctypes.windll.user32.SetCursorPos(int(x), int(y))
                    time.sleep(0.015)
                btn_map = {
                    "left": (0x0002, 0x0004),
                    "right": (0x0008, 0x0010),
                    "middle": (0x0020, 0x0040),
                }
                down, up = btn_map.get(button, (0x0002, 0x0004))
                for i in range(count):
                    ctypes.windll.user32.mouse_event(down, 0, 0, 0, 0)
                    ctypes.windll.user32.mouse_event(up, 0, 0, 0, 0)
                    if i + 1 < count:
                        time.sleep(0.07)

    def double_click(self, x: Optional[int] = None, y: Optional[int] = None, button: str = "left") -> None:
        self.click(x=x, y=y, button=button, clicks=2)

    def drag_to(
        self,
        x: int,
        y: int,
        from_x: Optional[int] = None,
        from_y: Optional[int] = None,
        duration: float = 0.25,
        button: str = "left",
    ) -> None:
        dur = max(0.05, min(3.0, float(duration)))
        with self._lock:
            if self._pyautogui is not None:
                if from_x is not None and from_y is not None:
                    self._pyautogui.moveTo(int(from_x), int(from_y), duration=0.05)
                self._pyautogui.dragTo(int(x), int(y), duration=dur, button=button)
            elif os.name == "nt":
                sx, sy = (int(from_x), int(from_y)) if (from_x is not None and from_y is not None) else self.cursor_position()
                ctypes.windll.user32.SetCursorPos(sx, sy)
                time.sleep(0.02)
                down, up = (0x0002, 0x0004) if button == "left" else (0x0008, 0x0010)
                ctypes.windll.user32.mouse_event(down, 0, 0, 0, 0)
                steps = max(4, min(40, int(dur * 60)))
                for i in range(1, steps + 1):
                    t = i / float(steps)
                    nx = int(round(sx + (int(x) - sx) * t))
                    ny = int(round(sy + (int(y) - sy) * t))
                    ctypes.windll.user32.SetCursorPos(nx, ny)
                    time.sleep(dur / steps)
                ctypes.windll.user32.mouse_event(up, 0, 0, 0, 0)

    def scroll(self, clicks: int, x: Optional[int] = None, y: Optional[int] = None) -> None:
        with self._lock:
            if self._pyautogui is not None:
                self._pyautogui.scroll(int(clicks), x=x, y=y)
            elif os.name == "nt":
                if x is not None and y is not None:
                    ctypes.windll.user32.SetCursorPos(int(x), int(y))
                MOUSEEVENTF_WHEEL = 0x0800
                ctypes.windll.user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, int(clicks) * 120, 0)

    # ------------------------------------------------------------------ #
    # Keyboard
    # ------------------------------------------------------------------ #
    def typewrite(self, message: str, interval: float = 0.0) -> None:
        with self._lock:
            if self._pyautogui is not None and message.isascii():
                self._pyautogui.write(message, interval=interval)
            elif os.name == "nt":
                for ch in message:
                    self._send_char(ch)
                    if interval > 0:
                        time.sleep(interval)

    def press(self, key: str) -> None:
        with self._lock:
            if self._pyautogui is not None:
                self._pyautogui.press(self._normalize_key(key))
            elif os.name == "nt":
                self._press_vk(key)

    def hotkey(self, *keys: str) -> None:
        with self._lock:
            if self._pyautogui is not None:
                norm = [self._normalize_key(k) for k in keys]
                self._pyautogui.hotkey(*norm)
            elif os.name == "nt":
                vks = [self._vk_of(k) for k in keys]
                vks = [v for v in vks if v]
                for vk in vks:
                    ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
                    time.sleep(0.015)
                for vk in reversed(vks):
                    ctypes.windll.user32.keybd_event(vk, 0, 0x0002, 0)
                    time.sleep(0.015)

    @staticmethod
    def _normalize_key(key: str) -> str:
        k = (key or "").strip().lower()
        aliases = {
            "control": "ctrl", "return": "enter", "esc": "escape",
            "windows": "win", "super": "win", "cmd": "win", "meta": "win",
            "del": "delete", "pgup": "pageup", "pgdn": "pagedown",
        }
        return aliases.get(k, k)

    @staticmethod
    def _vk_of(key: str) -> int:
        vk_map = {
            "enter": 0x0D, "return": 0x0D, "tab": 0x09, "escape": 0x1B, "esc": 0x1B,
            "backspace": 0x08, "delete": 0x2E, "del": 0x2E, "space": 0x20,
            "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
            "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
            "ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10,
            "win": 0x5B, "windows": 0x5B, "super": 0x5B, "meta": 0x5B,
            "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74, "f6": 0x75,
            "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
        }
        kl = (key or "").strip().lower()
        if kl in vk_map:
            return vk_map[kl]
        if len(kl) == 1 and kl.isalnum():
            return ord(kl.upper())
        return 0

    @staticmethod
    def _send_char(ch: str) -> None:
        if os.name != "nt":
            return
        KEYEVENTF_UNICODE = 0x0004
        KEYEVENTF_KEYUP = 0x0002

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [
                ("wVk", ctypes.c_ushort),
                ("wScan", ctypes.c_ushort),
                ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
            ]

        class INPUT(ctypes.Structure):
            class _I(ctypes.Union):
                _fields_ = [("ki", KEYBDINPUT)]
            _anonymous_ = ("_i",)
            _fields_ = [("type", ctypes.c_ulong), ("_i", _I)]

        extra = ctypes.c_ulong(0)
        code = ord(ch)
        for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
            inp = INPUT(
                type=1,
                ki=KEYBDINPUT(wVk=0, wScan=code, dwFlags=flags, time=0, dwExtraInfo=ctypes.pointer(extra)),
            )
            ctypes.windll.user32.SendInput(1, ctypes.pointer(inp), ctypes.sizeof(inp))

    def _press_vk(self, key: str) -> None:
        vk = self._vk_of(key)
        if vk:
            ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
            ctypes.windll.user32.keybd_event(vk, 0, 0x0002, 0)
        elif len(key) == 1:
            self._send_char(key)

    def key_down(self, key: str) -> None:
        with self._lock:
            if self._pyautogui is not None:
                self._pyautogui.keyDown(self._normalize_key(key))
            elif os.name == "nt":
                vk = self._vk_of(key)
                if vk:
                    ctypes.windll.user32.keybd_event(vk, 0, 0, 0)

    def key_up(self, key: str) -> None:
        with self._lock:
            if self._pyautogui is not None:
                self._pyautogui.keyUp(self._normalize_key(key))
            elif os.name == "nt":
                vk = self._vk_of(key)
                if vk:
                    ctypes.windll.user32.keybd_event(vk, 0, 0x0002, 0)

    # ------------------------------------------------------------------ #
    # Windows & Application Management (Win32)
    # ------------------------------------------------------------------ #
    def list_windows(self, limit: int = 30) -> list[dict[str, Any]]:
        """List visible top-level windows with normalized coordinates."""
        if os.name != "nt":
            return []
        user32 = ctypes.windll.user32
        fg = user32.GetForegroundWindow()
        wins: list[dict[str, Any]] = []

        class _RECT(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                        ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def _cb(hwnd: int, _lparam: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if not title or title in ("Program Manager", "Settings", "Windows Input Experience"):
                return True
            rect = _RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            w = rect.right - rect.left
            h = rect.bottom - rect.top
            if w < 50 or h < 30:
                return True
            vx, vy = self.to_view_coords(rect.left, rect.top)
            vx2, vy2 = self.to_view_coords(rect.right, rect.bottom)
            wins.append({
                "hwnd": int(hwnd),
                "title": title[:140],
                "active": bool(hwnd == fg),
                "x": vx, "y": vy, "width": max(1, vx2 - vx), "height": max(1, vy2 - vy),
            })
            return len(wins) < max(1, min(60, int(limit)))

        user32.EnumWindows(WNDENUMPROC(_cb), 0)
        return wins

    def focus_window(self, title_query: str) -> dict[str, Any]:
        """Bring the first visible window whose title contains `title_query` to the foreground."""
        if os.name != "nt":
            return {"ok": False, "error": "Window focus is only supported on Windows."}
        q = (title_query or "").strip().lower()
        if not q:
            return {"ok": False, "error": "title is required"}
        wins = self.list_windows(limit=60)
        match = next((w for w in wins if q in w["title"].lower()), None)
        if not match:
            return {"ok": False, "error": f"No visible window matching '{title_query}'", "windows": [w["title"] for w in wins[:12]]}
        hwnd = int(match["hwnd"])
        user32 = ctypes.windll.user32
        SW_RESTORE = 9
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.15)
        return {"ok": True, "focused": match["title"], "hwnd": hwnd}

    def launch_app(self, app: str) -> dict[str, Any]:
        """Launch a desktop application by friendly alias or executable name (no shell=True)."""
        raw = (app or "").strip()
        if not raw:
            return {"ok": False, "error": "app name is required"}
        key = raw.lower()
        cmd = _APP_ALIASES.get(key)
        if cmd is None:
            # Allow clean executable basename only (no paths/shell metacharacters)
            if any(c in raw for c in "&|;<>`$\n\r/\\") or len(raw) > 64:
                return {"ok": False, "error": f"Unsupported or unsafe app name: {raw}"}
            exe = raw if key.endswith(".exe") else f"{raw}.exe"
            resolved = shutil.which(exe) or shutil.which(raw)
            if not resolved:
                return {"ok": False, "error": f"Application '{raw}' not found on PATH"}
            cmd = [resolved]
        try:
            subprocess.Popen(cmd, shell=False)
            time.sleep(0.35)
            return {"ok": True, "launched": cmd[0]}
        except Exception as exc:
            return {"ok": False, "error": f"Failed to launch '{raw}': {exc}"}

    # ------------------------------------------------------------------ #
    # Windows UI Automation (Accessibility Tree) & Clipboard
    # ------------------------------------------------------------------ #
    def get_ui_elements(self, max_elements: int = 45, query: str = "") -> list[dict[str, Any]]:
        """Inspect interactive UI elements in the focused window via Windows UI Automation."""
        if os.name != "nt":
            return []
        cap = max(5, min(100, int(max_elements)))
        q = (query or "").strip().lower()
        ps_script = (
            "Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes; "
            "$fg = [System.Windows.Automation.AutomationElement]::FocusedElement; "
            "if (-not $fg) { Write-Output '[]'; exit 0 }; "
            "$w = $fg; "
            "while ($w -and $w.Current.ControlType.ProgrammaticName -ne 'ControlType.Window') { "
            "  $p = [System.Windows.Automation.TreeWalker]::ControlViewWalker.GetParent($w); "
            "  if (-not $p -or $p.Current.Name -eq 'Desktop 1') { break }; "
            "  $w = $p "
            "}; "
            "$all = $w.FindAll([System.Windows.Automation.TreeScope]::Descendants, "
            "  [System.Windows.Automation.Condition]::TrueCondition); "
            "$out = @(); "
            "foreach ($el in $all) { "
            "  try { "
            "    $cur = $el.Current; "
            "    if ($cur.IsOffscreen -or -not $cur.IsEnabled) { continue }; "
            "    $ct = ($cur.ControlType.ProgrammaticName -replace '^ControlType\\.', ''); "
            "    if ($ct -notin @('Button','Edit','TabItem','MenuItem','Hyperlink','CheckBox','RadioButton','ComboBox','ListItem','TreeItem','Document')) { continue }; "
            "    $nm = ($cur.Name + '').Trim(); "
            "    if (-not $nm -and $ct -ne 'Edit') { continue }; "
            "    $r = $cur.BoundingRectangle; "
            "    if ([double]::IsInfinity($r.Width) -or $r.Width -lt 4 -or $r.Height -lt 4) { continue }; "
            "    $out += [PSCustomObject]@{ name=$nm; type=$ct; x=[int]($r.X + $r.Width/2); y=[int]($r.Y + $r.Height/2); w=[int]$r.Width; h=[int]$r.Height }; "
            "    if ($out.Count -ge 160) { break } "
            "  } catch {} "
            "}; "
            "if ($out.Count -eq 0) { Write-Output '[]' } else { $out | ConvertTo-Json -Compress }"
        )
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=6,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            raw = (proc.stdout or "").strip()
            if not raw:
                return []
            parsed = __import__("json").loads(raw)
            items = [parsed] if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
        except Exception:
            return []

        results: list[dict[str, Any]] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            name = str(it.get("name") or "").strip()
            ctype = str(it.get("type") or "").strip()
            if q and q not in name.lower() and q not in ctype.lower():
                continue
            vx, vy = self.to_view_coords(int(it.get("x") or 0), int(it.get("y") or 0))
            results.append({
                "name": name[:120],
                "type": ctype,
                "x": vx,
                "y": vy,
                "width": int(it.get("w") or 0),
                "height": int(it.get("h") or 0),
            })
            if len(results) >= cap:
                break
        return results

    def clipboard_read(self) -> str:
        if os.name != "nt":
            return ""
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", "Get-Clipboard -Raw"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return proc.stdout or ""
        except Exception:
            return ""

    def clipboard_write(self, text: str) -> bool:
        if os.name != "nt":
            return False
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", "$input | Set-Clipboard"],
                input=text,
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return proc.returncode == 0
        except Exception:
            return False


_ACTUATOR: Optional[ComputerActuator] = None


def get_computer_actuator() -> ComputerActuator:
    global _ACTUATOR
    if _ACTUATOR is None:
        _ACTUATOR = ComputerActuator()
    return _ACTUATOR
