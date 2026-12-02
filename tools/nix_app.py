#!/usr/bin/env python3
"""Nix Agent — self-contained standalone launcher (stdlib only).

Starts the Nix Agent backend locally and opens the app directly in a standalone
window (or system browser/intent on Android) without requiring any external
terminal window to stay open.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PID_FILE = ROOT / "nix.pid"
LOG_FILE = ROOT / "server.log"


def is_healthy(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1.5) as r:
            return r.status == 200
    except Exception:
        return False


def start_server(port: int, workspace: Path) -> int | None:
    if is_healthy(port):
        return None
    (workspace / "data").mkdir(parents=True, exist_ok=True)
    (workspace / ".nix" / "skills").mkdir(parents=True, exist_ok=True)
    (workspace / ".nix" / "rules").mkdir(parents=True, exist_ok=True)
    (workspace / "updates").mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    env["NIX_PORT"] = str(port)
    env["NIX_WORKSPACE"] = str(workspace)
    env.setdefault("NIX_UPDATE_DIR", str(ROOT / "updates"))
    local_bin = str(Path.home() / ".local" / "bin")
    if local_bin not in env.get("PATH", ""):
        env["PATH"] = f"{local_bin}:{env.get('PATH', '')}"

    log_f = open(LOG_FILE, "ab")
    kw: dict = {
        "cwd": str(ROOT),
        "env": env,
        "stdin": subprocess.DEVNULL,
        "stdout": log_f,
        "stderr": log_f,
    }
    if os.name == "nt":
        kw["creationflags"] = 0x00000008 | 0x00000200
    else:
        kw["start_new_session"] = True

    proc = subprocess.Popen([sys.executable, "-u", str(ROOT / "tools" / "server.py")], **kw)
    PID_FILE.write_text(str(proc.pid), encoding="utf-8")

    for _ in range(40):
        if is_healthy(port):
            return proc.pid
        if proc.poll() is not None:
            raise RuntimeError(f"Nix Agent server exited early (code {proc.returncode}). Check {LOG_FILE}")
        time.sleep(0.25)
    raise RuntimeError(f"Timed out waiting for Nix Agent on port {port}")


def open_app_window(url: str) -> str:
    """Open Nix Agent in standalone app mode where supported, falling back cleanly."""
    # 1. Android / Termux native opener
    if shutil.which("termux-open-url"):
        subprocess.Popen(["termux-open-url", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return "termux-open-url"

    # 2. Chromium / Chrome / Edge / Brave standalone --app window (no browser chrome)
    for browser in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "brave-browser"):
        b = shutil.which(browser)
        if b:
            subprocess.Popen(
                [b, f"--app={url}", "--new-window"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=(os.name != "nt"),
            )
            return f"{browser} --app"

    # 3. Desktop OS default opener / stdlib webbrowser
    if sys.platform.startswith("linux") and shutil.which("xdg-open"):
        subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return "xdg-open"
    webbrowser.open(url, new=1)
    return "webbrowser"


def stop_server() -> bool:
    if not PID_FILE.is_file():
        return False
    try:
        pid = int(PID_FILE.read_text(encoding="utf-8").strip())
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        else:
            os.kill(pid, 15)
        PID_FILE.unlink(missing_ok=True)
        return True
    except Exception:
        return False


def main() -> None:
    ap = argparse.ArgumentParser(description="Nix Agent standalone launcher")
    ap.add_argument("--port", type=int, default=int(os.environ.get("NIX_PORT", "8080")))
    ap.add_argument("--workspace", default=os.environ.get("NIX_WORKSPACE") or str(ROOT))
    ap.add_argument("--headless", action="store_true", help="Start server without opening a window")
    ap.add_argument("--stop", action="store_true", help="Stop running Nix Agent server")
    ap.add_argument("--status", action="store_true", help="Print server health JSON")
    args = ap.parse_args()

    if args.stop:
        print(json.dumps({"ok": stop_server()}))
        return
    if args.status:
        print(json.dumps({"ok": is_healthy(args.port), "port": args.port, "root": str(ROOT)}))
        return

    pid = start_server(args.port, Path(args.workspace).resolve())
    url = f"http://127.0.0.1:{args.port}/"
    opened = "headless" if args.headless else open_app_window(url)
    print(json.dumps({"ok": True, "url": url, "pid": pid, "opened_via": opened, "root": str(ROOT)}))


if __name__ == "__main__":
    main()
