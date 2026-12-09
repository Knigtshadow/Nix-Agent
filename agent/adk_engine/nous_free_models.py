"""Always-fresh discovery of every FREE model exposed by the Nous inference API.

The catalog re-reads ``GET <inference_url>/models`` whenever its cache is older than the TTL
(default 120 s, ``NOUS_MODELS_TTL`` env), can optionally refresh in a background thread, persists
the last good result to disk, and falls back to that cache when the network or login is unavailable.
"""

from __future__ import annotations

import json
import os
import threading
import time
from typing import Any, Dict, List, Optional

from .nous_portal_oauth import (
    NousAuthError,
    NousHTTPError,
    NousPortalAuth,
    error_message,
    http_json,
)

_PRICE_KEYS = ("prompt", "completion", "input", "output")


def _to_float(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(str(value).replace("$", "").strip())
    except ValueError:
        return None


def is_free_model(model: Dict[str, Any]) -> bool:
    """Return True when a model entry is free to use.

    A model is free if any of these hold:
    * its id ends with ``:free``
    * it carries ``free`` / ``is_free`` set to True, or ``tier`` == ``free``
    * it has pricing for prompt/completion (or input/output) and every such price is zero
    Models with unknown pricing are treated as NOT free. Embedding models are excluded.
    """
    if not isinstance(model, dict):
        return False
    mid = str(model.get("id", "")).strip().lower()
    if not mid or "embed" in mid:
        return False
    if mid.endswith(":free"):
        return True
    if model.get("free") is True or model.get("is_free") is True:
        return True
    if str(model.get("tier", "")).lower() == "free":
        return True
    pricing = model.get("pricing")
    if isinstance(pricing, dict):
        prices = [_to_float(pricing[k]) for k in _PRICE_KEYS if k in pricing]
        prices = [p for p in prices if p is not None]
        if prices and all(p == 0.0 for p in prices):
            return True
    return False


def _normalize(model: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": str(model.get("id")),
        "name": str(model.get("name") or model.get("id")),
        "context_length": model.get("context_length") or model.get("context_window"),
        "pricing": model.get("pricing"),
        "free": True,
    }


class NousModelCatalog:
    """Thread-safe, self-refreshing catalog of free Nous models."""

    def __init__(self, auth: NousPortalAuth, ttl: Optional[float] = None) -> None:
        self.auth = auth
        try:
            env_ttl = float(os.environ.get("NOUS_MODELS_TTL", "120"))
        except ValueError:
            env_ttl = 120.0
        self.ttl = float(ttl) if ttl is not None else env_ttl
        self.cache_file = auth.store_dir / "models_cache.json"
        self.last_error = ""
        self.total_models = 0
        self._free: List[Dict[str, Any]] = []
        self._fetched_at = 0.0
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._load_disk()

    # ---------------------------------------------------------------- disk cache
    def _load_disk(self) -> None:
        try:
            data = json.loads(self.cache_file.read_text(encoding="utf-8"))
            models = data.get("models", [])
            if isinstance(models, list):
                self._free = [m for m in models if isinstance(m, dict) and m.get("id")]
                self._fetched_at = float(data.get("fetched_at", 0))
                self.total_models = int(data.get("total_models", len(self._free)))
        except Exception:
            pass

    def _save_disk(self) -> None:
        try:
            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
            payload = {"fetched_at": self._fetched_at, "total_models": self.total_models, "models": self._free}
            self.cache_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except Exception:
            pass

    # -------------------------------------------------------------------- refresh
    def refresh(self) -> List[Dict[str, Any]]:
        """Force a network read. On failure keep (and return) the last good list."""
        with self._lock:
            try:
                key = self.auth.get_api_key()
                status, body = http_json(
                    "GET",
                    f"{self.auth.inference_url}/models",
                    headers={"Authorization": f"Bearer {key}"},
                    timeout=20,
                )
                if status >= 400:
                    raise NousHTTPError(status, error_message(body), body)
                items = body.get("data") if isinstance(body, dict) else body
                if not isinstance(items, list):
                    raise NousHTTPError(status, "unexpected /models response shape", body)
                free = [_normalize(m) for m in items if is_free_model(m)]
                seen: set[str] = set()
                unique: List[Dict[str, Any]] = []
                for m in free:
                    if m["id"] not in seen:
                        seen.add(m["id"])
                        unique.append(m)
                self._free = unique
                self.total_models = len(items)
                self._fetched_at = time.time()
                self.last_error = ""
                self._save_disk()
            except (NousAuthError, NousHTTPError) as exc:
                self.last_error = str(exc)
            except Exception as exc:  # never let discovery crash the agent
                self.last_error = f"{type(exc).__name__}: {exc}"
            return list(self._free)

    def get_free_models(self, force: bool = False) -> List[Dict[str, Any]]:
        """Return all currently available free models, re-reading the API when the cache is stale."""
        with self._lock:
            fresh = bool(self._free) and (time.time() - self._fetched_at) < self.ttl
        if force or not fresh:
            return self.refresh()
        with self._lock:
            return list(self._free)

    def free_model_ids(self, force: bool = False) -> List[str]:
        return [m["id"] for m in self.get_free_models(force=force)]

    # ---------------------------------------------------------- background refresh
    def start_background_refresh(self, interval: Optional[float] = None) -> None:
        """Keep the catalog current in a daemon thread (idempotent)."""
        if self._thread and self._thread.is_alive():
            return
        period = max(15.0, float(interval if interval is not None else self.ttl))
        self._stop.clear()

        def _loop() -> None:
            while not self._stop.wait(period):
                self.refresh()

        self._thread = threading.Thread(target=_loop, name="nous-model-refresh", daemon=True)
        self._thread.start()

    def stop_background_refresh(self) -> None:
        self._stop.set()

    def summary(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "free_count": len(self._free),
                "total_count": self.total_models,
                "fetched_at": self._fetched_at,
                "age_s": int(time.time() - self._fetched_at) if self._fetched_at else None,
                "last_error": self.last_error,
            }