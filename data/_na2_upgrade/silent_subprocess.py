"""
silent_subprocess.py — Global Windows CREATE_NO_WINDOW guard for Nix Agent 2.

Importing this module once at server/agent startup ensures that every subprocess
spawned by NA2 (ffmpeg, ffprobe, rclone, git, node, python workers) on Windows
runs completely silently without flashing a black cmd/conhost window.
"""

from __future__ import annotations

import os
import subprocess

_PATCHED = False


def install_silent_subprocess() -> bool:
    """Monkey-patch subprocess.Popen on Windows to enforce CREATE_NO_WINDOW."""
    global _PATCHED
    if _PATCHED or os.name != "nt":
        return _PATCHED

    CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    DETACHED_PROCESS = 0x00000008
    CREATE_NEW_CONSOLE = 0x00000010

    _orig_init = subprocess.Popen.__init__

    def _silent_popen_init(self, *args, **kwargs):
        flags = int(kwargs.get("creationflags", 0) or 0)
        # Never combine CREATE_NO_WINDOW with DETACHED_PROCESS or explicit CREATE_NEW_CONSOLE
        if not (flags & (DETACHED_PROCESS | CREATE_NEW_CONSOLE)):
            kwargs["creationflags"] = flags | CREATE_NO_WINDOW
        return _orig_init(self, *args, **kwargs)

    subprocess.Popen.__init__ = _silent_popen_init  # type: ignore[assignment]
    _PATCHED = True
    return True


install_silent_subprocess()
