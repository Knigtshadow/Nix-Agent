"""One scratch folder inside the app for everything the agent and its tools cache.

`install()` points this process and every program it starts at `<app>/.cache`,
and clears files there once they are two days old. Uploads, artifacts and project
output are the user's work, not cache, and live elsewhere.
"""
from __future__ import annotations

import os
import stat
import sys
import tempfile
import threading
import time
from pathlib import Path

MAX_AGE = 48 * 3600
_FOLDERS = {
    "TEMP": "tmp", "TMP": "tmp", "TMPDIR": "tmp",
    "PYTHONPYCACHEPREFIX": "pycache",
    "PIP_CACHE_DIR": "pip",
    "npm_config_cache": "npm",
    "XDG_CACHE_HOME": "xdg",
}
_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)


def redirect(root: Path, env) -> Path:
    """Write the cache locations into `env` and return the cache folder."""
    home = Path(root) / ".cache"
    for key, name in _FOLDERS.items():
        (home / name).mkdir(parents=True, exist_ok=True)
        env[key] = str(home / name)
    env["PYTEST_ADDOPTS"] = f'-o cache_dir="{(home / "pytest").as_posix()}"'
    return home


def sweep(home: Path, now: float | None = None, max_age: float = MAX_AGE,
          created_counts: bool = True) -> int:
    """Delete files older than `max_age`; returns how many. Links are never followed."""
    limit = (now or time.time()) - max_age
    removed = 0

    def walk(folder) -> None:
        nonlocal removed
        with os.scandir(folder) as entries:
            for entry in entries:
                try:
                    info = entry.stat(follow_symlinks=False)
                    link = entry.is_symlink() or getattr(info, "st_file_attributes", 0) & _REPARSE
                    if link:
                        (os.rmdir if entry.is_dir() else os.unlink)(entry.path)
                    elif entry.is_dir(follow_symlinks=False):
                        walk(entry.path)
                        if not os.listdir(entry.path) and info.st_mtime < limit:
                            os.rmdir(entry.path)
                    else:
                        # unpacked and copied files keep old dates; creation time protects them
                        newest = max(info.st_mtime, info.st_ctime) if created_counts else info.st_mtime
                        if newest < limit:
                            os.unlink(entry.path)
                            removed += 1
                except OSError:
                    pass          # in use or already gone: try again next time

    if Path(home).is_dir():
        walk(home)
    return removed


def install(root: Path) -> Path:
    home = redirect(root, os.environ)
    tempfile.tempdir = os.environ["TEMP"]
    sys.pycache_prefix = os.environ["PYTHONPYCACHEPREFIX"]

    def keep_tidy() -> None:
        while True:
            sweep(home)
            for name in set(_FOLDERS.values()):
                (home / name).mkdir(exist_ok=True)
            time.sleep(3600)

    threading.Thread(target=keep_tidy, name="cache-sweeper", daemon=True).start()
    return home
