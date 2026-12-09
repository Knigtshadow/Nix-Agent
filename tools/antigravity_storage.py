"""Antigravity-compatible Storage Manager (port of Electron dist/storage.js).

Key-value persistent storage with change notification, size caps, and
atomic writes. Mirrors Antigravity's StorageManager API so the Nix Agent
backend can replicate the exact desktop-app storage behavior.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Callable, Any


class StorageFullError(Exception):
    """Raised when an update exceeds the store's maxBytes cap."""


class StorageManager:
    """Manages persistent key-value storage for the application.

    Stores items as a JSON file on disk. Listeners are notified on change.
    """

    def __init__(
        self,
        storage_path: str | Path,
        defaults: dict | None = None,
        scope: Callable[[Any, dict], dict] | None = None,
        max_bytes: int = float("inf"),
    ):
        self.storage_path = Path(storage_path)
        self.defaults = dict(defaults or {})
        self.scope = scope or (lambda _win, changes: changes)
        self.max_bytes = max_bytes
        self._lock = threading.RLock()
        self._listeners: list[Callable[[dict], None]] = []
        self._cache: dict[str, Any] = {}
        self._dirty = False
        self._save_scheduled = False
        self._ensure_loaded()

    # ------------------------------------------------------------------ #
    # Loading / persistence
    # ------------------------------------------------------------------ #
    def _ensure_loaded(self) -> None:
        with self._lock:
            self._cache = dict(self.defaults)
            if self.storage_path.is_file():
                try:
                    data = json.loads(self.storage_path.read_text(encoding="utf-8"))
                    if isinstance(data, dict):
                        self._cache.update(data)
                except (ValueError, OSError):
                    # Corrupt or missing store: start from defaults.
                    pass

    def _persist(self) -> None:
        """Write the cache to disk atomically."""
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.storage_path.with_suffix(self.storage_path.suffix + ".tmp")
        payload = json.dumps(self._cache, ensure_ascii=False, indent=2)
        if len(payload.encode("utf-8")) > self.max_bytes:
            raise StorageFullError()
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, self.storage_path)
        self._dirty = False

    def _schedule_save(self) -> None:
        with self._lock:
            if self._save_scheduled:
                return
            self._save_scheduled = True

        def _do_save() -> None:
            try:
                self._persist()
            except StorageFullError:
                # Deletions still apply even when the store is full.
                pass
            except Exception:
                pass
            finally:
                with self._lock:
                    self._save_scheduled = False

        threading.Thread(target=_do_save, daemon=True).start()

    # ------------------------------------------------------------------ #
    # Public API (mirrors Antigravity StorageManager)
    # ------------------------------------------------------------------ #
    def get_items(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._cache)

    def get_items_sync(self) -> dict[str, Any]:
        """Synchronous read (used by sync IPC in Antigravity)."""
        return self.get_items()

    def get_item(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._cache.get(key, default)

    async def update_items(self, changes: dict[str, Any]) -> None:
        """Apply a set of changes (key -> value, or key -> None to delete)."""
        with self._lock:
            scoped = self.scope(None, changes)
            applied: dict[str, Any] = {}
            for key, value in scoped.items():
                if value is None:
                    if key in self._cache:
                        del self._cache[key]
                        applied[key] = None
                else:
                    self._cache[key] = value
                    applied[key] = value
            if applied:
                self._dirty = True
                self._schedule_save()
                # Notify listeners outside the lock.
            listeners = list(self._listeners)
        if applied:
            for listener in listeners:
                try:
                    listener(applied)
                except Exception:
                    pass

    def on_did_change(self, listener: Callable[[dict], None]) -> Callable[[], None]:
        """Register a change listener. Returns an unsubscribe callable."""
        with self._lock:
            self._listeners.append(listener)

        def unsubscribe() -> None:
            with self._lock:
                if listener in self._listeners:
                    self._listeners.remove(listener)

        return unsubscribe

    def flush(self) -> None:
        """Force an immediate write to disk."""
        with self._lock:
            if self._dirty:
                self._persist()

    def close(self) -> None:
        self.flush()


# --------------------------------------------------------------------------- #
# Settings service (port of Electron dist/services/settingsService.js)
# --------------------------------------------------------------------------- #
class SettingKey:
    RUN_IN_BACKGROUND = "runInBackground"
    KEEP_COMPUTER_AWAKE = "keepComputerAwake"
    AUTO_CHECK_FOR_UPDATES = "autoCheckForUpdates"


DEFAULTS: dict[str, Any] = {
    SettingKey.RUN_IN_BACKGROUND: False,
    SettingKey.KEEP_COMPUTER_AWAKE: False,
    SettingKey.AUTO_CHECK_FOR_UPDATES: True,
}


class SettingsService:
    """Thin wrapper around StorageManager with settings side effects."""

    def __init__(self, storage_manager: StorageManager):
        self.storage_manager = storage_manager
        self._listeners: dict[str, list[Callable[[Any], None]]] = {}
        storage_manager.on_did_change(self._apply_side_effects)

    def _apply_side_effects(self, changes: dict[str, Any]) -> None:
        val = changes.get(SettingKey.KEEP_COMPUTER_AWAKE)
        if val is not None:
            prevent_sleep = val is not None and val is not False and val is not None
            try:
                import ctypes  # Windows thread/execution state
                if os.name == "nt":
                    # ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_AWAYMODE_REQUIRED
                    ctypes.windll.kernel32.SetThreadExecutionState(
                        0x80000000 | 0x00000001 | 0x00000040
                        if prevent_sleep
                        else 0x80000000
                    )
            except Exception:
                pass
        # Notify key-specific listeners
        for key, listeners in self._listeners.items():
            if key in changes:
                v = changes[key]
                for fn in list(listeners):
                    try:
                        fn(v)
                    except Exception:
                        pass

    async def get_setting(self, key: str) -> Any:
        items = await self.storage_manager.get_items()
        return items.get(key, DEFAULTS.get(key))

    def get_setting_sync(self, key: str) -> Any:
        items = self.storage_manager.get_items_sync()
        return items.get(key, DEFAULTS.get(key))

    def on_setting_changed(self, key: str, listener: Callable[[Any], None]) -> None:
        self._listeners.setdefault(key, []).append(listener)

    async def get_all(self) -> dict[str, Any]:
        return await self.storage_manager.get_items()
