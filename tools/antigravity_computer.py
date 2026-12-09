"""Antigravity-compatible Computer Actuator (port of Electron dist/computer/).

Provides screen/keyboard/mouse control for the desktop, mirroring
Antigravity's computer use (CUA) actuator. Uses PyAutoGUI when available,
with a pure-stdlib fallback on Windows via PowerShell/ctypes.
"""
from __future__ import annotations

import ctypes
import os
import platform
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional


@dataclass
class ScreenSize:
    width: int
    height: int


class ComputerActuator:
    """Cross-platform desktop control: move/click/type, screen capture."""

    def __init__(self):
        self._pyautogui = None
        self._lock = threading.RLock()
        self._try_import_pyautogui()

    def _try_import_pyautogui(self) -> None:
        try:
            import pyautogui  # type: ignore
            pyautogui.FAILSAFE = True
            self._pyautogui = pyautogui
        except Exception:
            self._pyautogui = None

    @property
    def available(self) -> bool:
        return self._pyautogui is not None or os.name == "nt"

    # ------------------------------------------------------------------ #
    # Screen
    # ------------------------------------------------------------------ #
    def screen_size(self) -> ScreenSize:
        if self._pyautogui is not None:
            w, h = self._pyautogui.size()
            return ScreenSize(width=int(w), height=int(h))
        # Windows fallback via GetSystemMetrics
        if os.name == "nt":
            user32 = ctypes.windll.user32
            return ScreenSize(
                width=int(user32.GetSystemMetrics(0)),
                height=int(user32.GetSystemMetrics(1)),
            )
        return ScreenSize(width=1920, height=1080)

    def screenshot(self, path: Optional[str | Path] = None) -> bytes:
        """Capture the screen. Returns PNG bytes; optionally writes to path."""
        if self._pyautogui is not None:
            img = self._pyautogui.screenshot()
            if path is not None:
                img.save(str(path))
            import io
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue()
        # Windows fallback: no built-in screenshot; return empty
        return b""

    # ------------------------------------------------------------------ #
    # Mouse
    # ------------------------------------------------------------------ #
    def move_to(self, x: int, y: int, duration: float = 0.0) -> None:
        with self._lock:
            if self._pyautogui is not None:
                self._pyautogui.moveTo(x, y, duration=duration)
            elif os.name == "nt":
                ctypes.windll.user32.SetCursorPos(int(x), int(y))

    def click(self, x: Optional[int] = None, y: Optional[int] = None, button: str = "left") -> None:
        with self._lock:
            if self._pyautogui is not None:
                if x is not None and y is not None:
                    self._pyautogui.click(x, y, button=button)
                else:
                    self._pyautogui.click(button=button)
            elif os.name == "nt":
                # Windows mouse_event
                MOUSEEVENTF_LEFTDOWN = 0x0002
                MOUSEEVENTF_LEFTUP = 0x0004
                MOUSEEVENTF_RIGHTDOWN = 0x0008
                MOUSEEVENTF_RIGHTUP = 0x0010
                down = MOUSEEVENTF_LEFTDOWN if button == "left" else MOUSEEVENTF_RIGHTDOWN
                up = MOUSEEVENTF_LEFTUP if button == "left" else MOUSEEVENTF_RIGHTUP
                ctypes.windll.user32.mouse_event(down, 0, 0, 0, 0)
                ctypes.windll.user32.mouse_event(up, 0, 0, 0, 0)

    def drag_to(self, x: int, y: int, from_x: Optional[int] = None,
                from_y: Optional[int] = None, duration: float = 0.0) -> None:
        with self._lock:
            if self._pyautogui is not None:
                if from_x is not None and from_y is not None:
                    self._pyautogui.dragTo(x, y, duration=duration)
                else:
                    self._pyautogui.dragTo(x, y, duration=duration)
            elif os.name == "nt":
                if from_x is not None and from_y is not None:
                    self.move_to(from_x, from_y)
                self.click(button="left")  # press
                self.move_to(x, y, duration=duration)
                self.click(button="left")  # release (simplified)

    def scroll(self, clicks: int, x: Optional[int] = None, y: Optional[int] = None) -> None:
        with self._lock:
            if self._pyautogui is not None:
                self._pyautogui.scroll(clicks, x=x, y=y)
            elif os.name == "nt":
                WHEEL_DELTA = 120
                ctypes.windll.user32.mouse_event(
                    0x0800, 0, 0, int(clicks * WHEEL_DELTA), 0
                )

    # ------------------------------------------------------------------ #
    # Keyboard
    # ------------------------------------------------------------------ #
    def typewrite(self, message: str, interval: float = 0.0) -> None:
        with self._lock:
            if self._pyautogui is not None:
                self._pyautogui.typewrite(message, interval=interval)
            elif os.name == "nt":
                # Send each char via SendInput (simplified fallback)
                for ch in message:
                    self._send_char(ch)
                    if interval:
                        time.sleep(interval)

    def press(self, key: str) -> None:
        with self._lock:
            if self._pyautogui is not None:
                self._pyautogui.press(key)
            elif os.name == "nt":
                self._press_vk(key)

    def hotkey(self, *keys: str) -> None:
        with self._lock:
            if self._pyautogui is not None:
                self._pyautogui.hotkey(*keys)
            elif os.name == "nt":
                for k in keys:
                    self._press_vk(k)

    # ------------------------------------------------------------------ #
    # Windows low-level helpers (fallback without PyAutoGUI)
    # ------------------------------------------------------------------ #
    def _send_char(self, ch: str) -> None:
        """Send a single character via Windows SendInput (KEYBDINPUT)."""
        # Map common chars to virtual keys
        vk_map = {
            "Enter": 0x0D, "Tab": 0x09, "Space": 0x20, "Backspace": 0x08,
            "Escape": 0x1B, "Delete": 0x2E, "Home": 0x24, "End": 0x23,
            "PageUp": 0x21, "PageDown": 0x22, "Left": 0x25, "Up": 0x26,
            "Right": 0x27, "Down": 0x28,
        }
        if ch in vk_map:
            self._press_vk(ch)
            return
        if len(ch) == 1 and ch.isprintable():
            # Use SendInput with Unicode char
            INPUT_KEYBOARD = 1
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
                _fields_ = [("type", ctypes.c_ulong),
                            ("ki", KEYBDINPUT)]

            extra = ctypes.c_ulong(0)
            ki_down = KEYBDINPUT(0, ord(ch), KEYEVENTF_UNICODE, 0, ctypes.pointer(extra))
            ki_up = KEYBDINPUT(0, ord(ch), KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, ctypes.pointer(extra))
            inputs = (INPUT * 2)(
                INPUT(INPUT_KEYBOARD, ki_down),
                INPUT(INPUT_KEYBOARD, ki_up),
            )
            ctypes.windll.user32.SendInput(2, inputs, ctypes.sizeof(INPUT))

    def _press_vk(self, key: str) -> None:
        """Press a virtual key by name on Windows."""
        vk_map = {
            "Enter": 0x0D, "Tab": 0x09, "Space": 0x20, "Backspace": 0x08,
            "Escape": 0x1B, "Delete": 0x2E, "Home": 0x24, "End": 0x23,
            "PageUp": 0x21, "PageDown": 0x22, "Left": 0x25, "Up": 0x26,
            "Right": 0x27, "Down": 0x28, "Control": 0x11, "Alt": 0x12,
            "Shift": 0x10, "Win": 0x5B, "Command": 0x5B,
        }
        vk = vk_map.get(key)
        if vk is None:
            return
        KEYEVENTF_KEYUP = 0x0002
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)

    # ------------------------------------------------------------------ #
    # Hotkey / key combos (Windows fallback)
    # ------------------------------------------------------------------ #
    def key_down(self, key: str) -> None:
        if self._pyautogui is not None:
            self._pyautogui.keyDown(key)
        elif os.name == "nt":
            vk_map = {"Control": 0x11, "Alt": 0x12, "Shift": 0x10, "Win": 0x5B}
            vk = vk_map.get(key)
            if vk is not None:
                ctypes.windll.user32.keybd_event(vk, 0, 0, 0)

    def key_up(self, key: str) -> None:
        if self._pyautogui is not None:
            self._pyautogui.keyUp(key)
        elif os.name == "nt":
            KEYEVENTF_KEYUP = 0x0002
            vk_map = {"Control": 0x11, "Alt": 0x12, "Shift": 0x10, "Win": 0x5B}
            vk = vk_map.get(key)
            if vk is not None:
                ctypes.windll.user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)


# Singleton instance
computer_actuator = ComputerActuator()


def get_computer_actuator() -> ComputerActuator:
    return computer_actuator
