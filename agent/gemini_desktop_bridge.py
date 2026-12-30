"""Google Gemini Desktop App Bridge for Nix-Agent-2 (Windows).

Connects Nix-Agent-2 directly to the installed Google Gemini Desktop App
(%LOCALAPPDATA%\\Google\\Gemini\\app-*\\Gemini.exe) so NA2 can generate responses
using the user's Gemini Desktop App session and quota without paid API keys.
"""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import Any

import gemini_app_driver

_WIN_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def find_gemini_desktop_exe() -> str:
    if os.name != "nt":
        return ""
    local_app = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    base = local_app / "Google" / "Gemini"
    if not base.is_dir():
        return ""
    candidates = sorted(base.glob("app-*/Gemini.exe"), reverse=True)
    direct = base / "Gemini.exe"
    if direct.is_file():
        candidates.append(direct)
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return ""


def _running_gemini_pids() -> list[int]:
    if os.name != "nt":
        return []
    try:
        out = subprocess.check_output(
            ["tasklist", "/FI", "IMAGENAME eq Gemini.exe", "/FO", "CSV", "/NH"],
            text=True, errors="ignore", timeout=5, creationflags=_WIN_NO_WINDOW,
        )
        pids: list[int] = []
        for line in out.splitlines():
            parts = [p.strip().strip('"') for p in line.split(",")]
            if len(parts) >= 2 and parts[0].lower() == "gemini.exe" and parts[1].isdigit():
                pids.append(int(parts[1]))
        return pids
    except Exception:
        return []


def gemini_desktop_status() -> dict[str, Any]:
    exe = find_gemini_desktop_exe()
    pids = _running_gemini_pids()
    return {
        "ok": True,
        "installed": bool(exe),
        "running": bool(pids),
        "pids": pids,
        "executable": exe,
        "ready": bool(exe and pids),
        "provider": "gemini_desktop",
        "model_id": "gemini-desktop/gemini-app",
    }


def launch_gemini_desktop() -> dict[str, Any]:
    st = gemini_desktop_status()
    if st["running"]:
        return {**st, "launched": False, "message": "Gemini Desktop App is already running."}
    exe = st.get("executable") or ""
    if not exe:
        return {**st, "ok": False, "launched": False, "error": "Gemini Desktop App (Gemini.exe) not found."}
    try:
        subprocess.Popen([exe], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(15):
            time.sleep(0.4)
            if _running_gemini_pids():
                break
        return {**gemini_desktop_status(), "launched": True, "message": "Launched Gemini Desktop App."}
    except Exception as exc:
        return {**st, "ok": False, "launched": False, "error": str(exc)}


def complete_with_gemini_desktop(prompt: str, *, timeout: float = 90.0) -> tuple[bool, str, str, dict[str, Any]]:
    """One question in a new Gemini chat, asked in the background."""
    if os.name != "nt":
        return False, "", "Gemini Desktop App bridge is only supported on Windows.", {}
    st = gemini_desktop_status()
    if not st["running"]:
        if not st["installed"]:
            return False, "", "Google Gemini Desktop App (Gemini.exe) is not installed.", {}
        launch_gemini_desktop()
        time.sleep(2.5)
    t0 = time.perf_counter()
    for event in gemini_app_driver.stream_reply(prompt or "", timeout=timeout):
        if event["type"] == "error":
            return False, "", event.get("text") or "Gemini Desktop bridge failed", {}
        if event["type"] == "done":
            reply = event.get("text") or ""
            return True, reply, "", {
                "provider": "gemini_desktop",
                "model": "gemini-desktop/" + (event.get("mode") or "neon").lower(),
                "input_tokens": max(1, len(prompt or "") // 4),
                "output_tokens": max(1, len(reply) // 4),
                "cached_tokens": 0,
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                "estimated_tokens": True,
            }
    return False, "", "Gemini Desktop bridge failed", {}
