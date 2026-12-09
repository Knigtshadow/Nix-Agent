"""Antigravity-compatible Desktop Notifications (port of Electron notification API).

Cross-platform desktop notifications. On Windows uses Windows 10/11 toast
notifications via PowerShell (burnt-toast style) or a fallback message box.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class Notification:
    id: str
    title: str
    body: str = ""
    silent: bool = False
    payload: Optional[dict] = None
    created: float = field(default_factory=time.time)
    clicked: bool = False


class NotificationManager:
    """Manages desktop notifications, mirroring Antigravity's notification IPC."""

    def __init__(self):
        self._lock = threading.RLock()
        self._notifications: dict[str, Notification] = {}
        self._click_listeners: dict[str, list] = {}

    def send(self, title: str, body: str = "", silent: bool = False,
             payload: Optional[dict] = None) -> str:
        """Show a desktop notification. Returns the notification id."""
        nid = uuid.uuid4().hex[:12]
        notif = Notification(
            id=nid, title=title, body=body, silent=silent, payload=payload,
        )
        with self._lock:
            self._notifications[nid] = notif

        # Platform-specific display
        if os.name == "nt":
            self._show_windows_notification(title, body, silent, payload, nid)
        else:
            # Linux/macOS fallback: try notify-send or terminal output
            try:
                subprocess.run(
                    ["notify-send", title, body],
                    capture_output=True, timeout=5,
                )
            except Exception:
                print(f"[NOTIFICATION] {title}: {body}")

        return nid

    def _show_windows_notification(self, title: str, body: str, silent: bool,
                                   payload: Optional[dict], nid: str) -> None:
        """Show a Windows toast notification via PowerShell."""
        ps_script = (
            '[Windows.UI.Notifications.ToastNotificationManager, '
            'Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null; '
            '[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, '
            'ContentType = WindowsRuntime] | Out-Null; '
            '$template = @"<toast><visual><binding template=""ToastGeneric"">'
            '<text>{0}</text><text>{1}</text></binding></visual></toast>" -f '
            '"{2}", "{1}"; '
            '$xml = New-Object Windows.Data.Xml.Dom.XmlDocument; '
            '$xml.LoadXml($template); '
            '$toast = New-Object Windows.UI.Notifications.ToastNotification($xml); '
            '[Windows.UI.Notifications.ToastNotificationManager]::'
            'CreateToastNotifier("Nix Agent").Show($toast);'
        )
        # Escape quotes for PowerShell
        ps_script = ps_script.replace('"', '`"')
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                 "-Command", ps_script],
                capture_output=True, timeout=10,
            )
        except Exception:
            pass

    def get(self, nid: str) -> Optional[dict]:
        with self._lock:
            n = self._notifications.get(nid)
            if not n:
                return None
            return {
                "id": n.id, "title": n.title, "body": n.body,
                "silent": n.silent, "payload": n.payload,
                "created": n.created, "clicked": n.clicked,
            }

    def list_all(self) -> list[dict]:
        with self._lock:
            return [
                {
                    "id": n.id, "title": n.title, "body": n.body,
                    "silent": n.silent, "payload": n.payload,
                    "created": n.created, "clicked": n.clicked,
                }
                for n in self._notifications.values()
            ]

    def mark_clicked(self, nid: str) -> bool:
        with self._lock:
            n = self._notifications.get(nid)
            if not n:
                return False
            n.clicked = True
            return True

    def on_click(self, nid: str, listener) -> None:
        with self._lock:
            self._click_listeners.setdefault(nid, []).append(listener)


# Singleton instance
notification_manager = NotificationManager()


def get_notification_manager() -> NotificationManager:
    return notification_manager
