#!/usr/bin/env python3
"""Nix Agent — Manual Uninstaller & Clean Setup Installer (stdlib only).

Removes all traces of the old Nix Agent / Antigravity app (including Termux
`~/nix-agent`, old processes on port 8080, legacy scripts, and `antigravity_*`
files) and installs the new self-contained Nix Agent package cleanly.

Usage:
  python3 setup.py                  # full uninstall of old app + install & start new app
  python3 setup.py --uninstall-only # only remove old app copies & stop old processes
  python3 setup.py --no-open        # install & start server without opening browser window
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import py_compile
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

SETUP_DIR = Path(__file__).resolve().parent
APP_ROOT = SETUP_DIR.parent
HOME = Path.home()

# All known locations where the old app or legacy staging files were installed
OLD_APP_DIRS = [
    HOME / "nix-agent",
    HOME / ".nix-build",
    HOME / ".antigravity-mcp",
    Path("/data/data/com.termux/files/home/nix-agent"),
    Path("/data/data/com.termux/files/home/.nix-build"),
    Path("/data/data/com.termux/files/home/.antigravity-mcp"),
    Path("/sdcard/nix-stage"),
    Path("/sdcard/nix-agent-src"),
    Path("/sdcard/AI Product/Nix Agent"),
    Path("/sdcard/AI Product/Cosmic_Nix"),
    Path("/mnt/shared/nix-stage"),
    Path("/mnt/shared/nix-agent-src"),
    Path("/mnt/shared/AI Product/Nix Agent"),
    Path("/mnt/shared/AI Product/Cosmic_Nix"),
    APP_ROOT / "archive",
    APP_ROOT / "scripts" / "legacy",
    APP_ROOT / "antigravity_mcp",
    APP_ROOT / ".antigravity",
]

OLD_APP_FILES = [
    Path("/sdcard/nix-boot.sh"),
    Path("/sdcard/nix-install.sh"),
    Path("/sdcard/nix-up"),
    Path("/sdcard/nix_deploy_and_restart.sh"),
    Path("/sdcard/termux_boot_nix.sh"),
    Path("/sdcard/termux_deploy.sh"),
    Path("/sdcard/termux_chat_test.sh"),
    Path("/sdcard/nix-status.out"),
    Path("/sdcard/nixup.out"),
    Path("/sdcard/deploy.out"),
    APP_ROOT / "antigravity_ui.html",
    APP_ROOT / "tools" / "agy_cli_engine.py",
]


def banner(msg: str) -> None:
    print(f"\n=== {msg} ===")


def stop_old_processes() -> None:
    banner("1/4 Stopping running old app processes")
    if (APP_ROOT / "nix.pid").is_file():
        try:
            pid = int((APP_ROOT / "nix.pid").read_text(encoding="utf-8").strip())
            os.kill(pid, signal.SIGTERM)
            print(f"  Stopped PID {pid} from nix.pid")
        except Exception:
            pass
        (APP_ROOT / "nix.pid").unlink(missing_ok=True)

    for pat in ("tools/server.py", "nix-agent/tools/server.py", "antigravity_mcp"):
        subprocess.run(["pkill", "-f", pat], capture_output=True)
    time.sleep(1)
    print("  Old server processes stopped.")


def uninstall_old_app(migrate_db: bool = True) -> list[str]:
    banner("2/4 Removing old app installations & legacy files")
    removed: list[str] = []

    # Optional: rescue conversations/memories DB from Termux ~/nix-agent/data/nix.db if canonical DB doesn't exist
    old_termux_db = Path("/data/data/com.termux/files/home/nix-agent/data/nix.db")
    if not old_termux_db.is_file():
        old_termux_db = HOME / "nix-agent" / "data" / "nix.db"
    target_db = APP_ROOT / "data" / "nix.db"
    if migrate_db and old_termux_db.is_file() and old_termux_db.resolve() != target_db.resolve():
        target_db.parent.mkdir(parents=True, exist_ok=True)
        if not target_db.is_file() or old_termux_db.stat().st_mtime > target_db.stat().st_mtime:
            bak = APP_ROOT / "data" / "nix_termux_migrated.db"
            shutil.copy2(old_termux_db, bak)
            print(f"  Backed up Termux database -> {bak}")

    for d in OLD_APP_DIRS:
        try:
            if d.exists() and d.resolve() != APP_ROOT.resolve():
                shutil.rmtree(d, ignore_errors=True)
                removed.append(str(d))
                print(f"  [REMOVED DIR]  {d}")
        except Exception as e:
            print(f"  [WARN] Could not remove {d}: {e}")

    for f in OLD_APP_FILES:
        try:
            if f.exists():
                f.unlink(missing_ok=True)
                removed.append(str(f))
                print(f"  [REMOVED FILE] {f}")
        except Exception as e:
            print(f"  [WARN] Could not remove {f}: {e}")

    # Remove any stray *antigravity* files inside APP_ROOT
    for p in list(APP_ROOT.rglob("*antigravity*")):
        try:
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            else:
                p.unlink(missing_ok=True)
            removed.append(str(p))
            print(f"  [REMOVED LEGACY] {p}")
        except Exception:
            pass

    if not removed:
        print("  No legacy old-app folders found (already clean).")
    return removed


def install_new_app() -> dict:
    banner("3/4 Installing new Nix Agent package")
    # Locate package zip: setup/Nix-Agent-Latest-Setup.zip or updates/latest.zip
    pkg_zip = SETUP_DIR / "Nix-Agent-Latest-Setup.zip"
    if not pkg_zip.is_file():
        pkg_zip = APP_ROOT / "updates" / "latest.zip"
    if not pkg_zip.is_file():
        raise RuntimeError(f"Package archive not found at {pkg_zip}")

    print(f"  Source package: {pkg_zip}")
    with zipfile.ZipFile(pkg_zip, "r") as zf:
        man = json.loads(zf.read("manifest.json").decode("utf-8"))
        files = man.get("files") or {}
        total = len(files)
        installed: list[str] = []
        for idx, (rel, info) in enumerate(files.items(), 1):
            data = zf.read(rel)
            digest = hashlib.sha256(data).hexdigest()
            if info.get("sha256") and digest != info["sha256"]:
                raise RuntimeError(f"SHA-256 mismatch on {rel}")
            dst = APP_ROOT / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)
            if rel.endswith(".sh") or rel.endswith("nix_app.py"):
                try:
                    os.chmod(dst, 0o755)
                except OSError:
                    pass
            installed.append(rel)
            print(f"  [{idx:02d}/{total:02d}] Installed {rel} ({len(data)} bytes)")

    for sub in ("data", ".nix/skills", ".nix/rules", "updates"):
        (APP_ROOT / sub).mkdir(parents=True, exist_ok=True)

    # Compile-verify all Python modules
    py_files = sorted(
        list((APP_ROOT / "tools").glob("*.py"))
        + list((APP_ROOT / "nix_mcp").glob("*.py"))
        + list((APP_ROOT / "plugins").glob("*.py"))
    )
    for p in py_files:
        py_compile.compile(str(p), doraise=True)
    print(f"  Verified Python syntax across {len(py_files)}/{len(py_files)} modules.")

    # Save update state
    state_path = APP_ROOT / "data" / "update_state.json"
    state_path.write_text(
        json.dumps(
            {
                "last_apply": time.strftime("%Y%m%d-%H%M%S"),
                "version": man.get("version", ""),
                "package_id": man.get("id", ""),
                "release_name": man.get("release_name", "Nix Agent 2.0"),
                "changelog": man.get("changelog", []),
                "source": str(pkg_zip),
                "files": installed,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    # Create CLI launcher (~/.local/bin/nix-up) and Termux Widget shortcut (~/.shortcuts/Nix Agent)
    local_bin = HOME / ".local" / "bin"
    local_bin.mkdir(parents=True, exist_ok=True)
    nix_up = local_bin / "nix-up"
    nix_up.write_text(
        f'#!/usr/bin/env bash\nexec bash "{APP_ROOT}/start_app.sh" --open "$@"\n',
        encoding="utf-8",
    )
    try:
        os.chmod(nix_up, 0o755)
    except OSError:
        pass
    print(f"  Installed launcher: {nix_up}")

    shortcuts_dir = HOME / ".shortcuts"
    tasks_dir = shortcuts_dir / "tasks"
    try:
        tasks_dir.mkdir(parents=True, exist_ok=True)
        # Background task in ~/.shortcuts/tasks/ does NOT require "Display over other apps" permission on Android >= 10!
        bg_sc = tasks_dir / "Nix Agent"
        bg_sc.write_text(
            f'#!/data/data/com.termux/files/usr/bin/bash\nbash "{APP_ROOT}/start_app.sh" --open\n',
            encoding="utf-8",
        )
        os.chmod(bg_sc, 0o755)
        sc = shortcuts_dir / "Nix Agent"
        sc.write_text(
            f'#!/data/data/com.termux/files/usr/bin/bash\nexport TMOUT=0\nbash "{APP_ROOT}/start_app.sh" --open\nexec bash -i\n',
            encoding="utf-8",
        )
        os.chmod(sc, 0o755)
        print(f"  Installed Android background & persistent shortcuts in: {shortcuts_dir}")
    except OSError:
        pass

    return man


def start_and_verify(port: int, open_window: bool) -> None:
    banner("4/4 Starting new Nix Agent & verifying health")
    cmd = [sys.executable, str(APP_ROOT / "tools" / "nix_app.py"), "--port", str(port)]
    if not open_window:
        cmd.append("--headless")
    out = subprocess.check_output(cmd, cwd=str(APP_ROOT), text=True).strip()
    print(f"  Launcher output: {out}")

    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=5) as r:
        health = json.loads(r.read().decode("utf-8"))
    print(f"  Live health check: server={health.get('server')}, workspace={health.get('workspace')}")
    print(f"\nSUCCESS: Old app removed and new Nix Agent is running at http://127.0.0.1:{port}/")


def main() -> None:
    ap = argparse.ArgumentParser(description="Nix Agent Manual Setup & Old App Uninstaller")
    ap.add_argument("--uninstall-only", action="store_true", help="Only uninstall the old app and stop old processes")
    ap.add_argument("--no-open", action="store_true", help="Do not open browser/app window after starting")
    ap.add_argument("--port", type=int, default=int(os.environ.get("NIX_PORT", "8080")))
    args = ap.parse_args()

    stop_old_processes()
    uninstall_old_app(migrate_db=True)
    if args.uninstall_only:
        print("\nOld app uninstall complete.")
        return
    install_new_app()
    start_and_verify(args.port, open_window=not args.no_open)


if __name__ == "__main__":
    main()
