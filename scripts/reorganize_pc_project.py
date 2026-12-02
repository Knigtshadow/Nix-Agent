#!/usr/bin/env python3
"""Safe, Non-Destructive Project Folder Organizer for Nix-Agent-2 on Windows PC.

Cleans root-level clutter into structured directories without ever touching
frontend/, agent/, tools/, electron/, data/, nix_mcp/, or node_modules/.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parent.parent

# Core root files that MUST stay at project root
KEEP_IN_ROOT = {
    "package.json",
    "package-lock.json",
    "README.md",
    "AGENTS.md",
    "icon.png",
    "nix.pid",
    "Open_Nix_Agent_2_Frontend.bat",
    "start_app.sh",
    "deploy_app.sh",
    "Nix-Agent-Auto-Installer.sh",
    ".gitignore",
    ".env",
}

def reorganize() -> Dict[str, object]:
    logs_dir = ROOT / "logs"
    archive_cleanup = ROOT / "archive" / "root_cleanup"
    docs_dir = ROOT / "docs"
    moved: List[Dict[str, str]] = []
    skipped: List[str] = []

    for item in sorted(ROOT.iterdir()):
        if item.is_dir():
            continue
        name = item.name
        if name in KEEP_IN_ROOT:
            skipped.append(name)
            continue

        low = name.lower()
        dest_dir: Path | None = None
        if low.endswith(".log") or low.endswith(".log.1"):
            dest_dir = logs_dir
        elif low.endswith((".bak", ".old", ".tmp")) or ".dup_" in low or low.startswith("test_") and low.endswith(".py"):
            dest_dir = archive_cleanup
        elif low.endswith(".md") and name not in ("README.md", "AGENTS.md"):
            dest_dir = docs_dir

        if dest_dir is not None:
            dest_dir.mkdir(parents=True, exist_ok=True)
            target = dest_dir / name
            if target.exists():
                target = dest_dir / f"{item.stem}_moved{item.suffix}"
            try:
                shutil.move(str(item), str(target))
                moved.append({"from": name, "to": str(target.relative_to(ROOT)).replace("\\", "/")})
            except Exception as exc:
                skipped.append(f"{name} (in use: {exc})")
        else:
            skipped.append(name)

    top_dirs = sorted(p.name for p in ROOT.iterdir() if p.is_dir() and not p.name.startswith("."))
    top_files = sorted(p.name for p in ROOT.iterdir() if p.is_file())
    summary = {
        "ok": True,
        "root": str(ROOT),
        "moved_count": len(moved),
        "moved": moved,
        "top_level_dirs": top_dirs,
        "top_level_files": top_files,
    }
    print(json.dumps(summary, indent=2))
    return summary


if __name__ == "__main__":
    reorganize()
