"""Nous Portal OAuth (RFC 8628 device-code flow) for Nix Agent 2.

Responsibilities
----------------
* Log the user in through the Nous Portal device-code flow.
* Persist tokens under ``<workspace>/data/adk/nous_portal/auth.json`` (chmod 600 where supported).
* Transparently refresh the access token and mint short-lived inference "agent keys".
* ``get_api_key()`` always returns a valid bearer credential, or raises ``NousAuthError``.

Everything is stdlib-only so it works on Windows, Linux and Android Termux.

Environment overrides
---------------------
NOUS_API_KEY        Static inference key. If set, OAuth is bypassed entirely.
NOUS_PORTAL_URL     Default https://portal.nousresearch.com
NOUS_INFERENCE_URL  Default https://inference-api.nousresearch.com/v1
NOUS_CLIENT_ID      Default ``nix-agent``
NOUS_SCOPE          Default ``inference:mint_agent_key``
"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

DEFAULT_PORTAL_URL = "https://portal.nousresearch.com"
DEFAULT_INFERENCE_URL = "https://inference-api.nousresearch.com/v1"
DEFAULT_CLIENT_ID = "nix-agent"
DEFAULT_SCOPE = "inference:mint_agent_key"
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"


class NousAuthError(RuntimeError):
    """Raised when authentication with the Nous Portal fails or is missing."""


class NousHTTPError(RuntimeError):
    """Raised for HTTP/network level failures (status 0 means network error)."""

    def __init__(self, status: int, message: str, body: Any = None) -> None:
        super().__init__(f"HTTP {status}: {message}" if status else message)
        self.status = status
        self.body = body if body is not None else {}


def error_message(body: Any) -> str:
    """Extract a human-readable message from an error body."""
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            return str(err.get("message") or err)[:300]
        if isinstance(err, str):
            desc = body.get("error_description")
            return f"{err}: {desc}" if desc else err
        return str(body.get("message") or body)[:300]
    return str(body)[:300]


def http_json(
    method: str,
    url: str,
    *,
    json_body: Optional[Dict[str, Any]] = None,
    form: Optional[Dict[str, str]] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 30.0,
) -> Tuple[int, Any]:
    """Perform an HTTP request and return ``(status, parsed_json_body)``.

    HTTP error statuses are returned (not raised). Network failures raise ``NousHTTPError(0, ...)``.
    """
    hdrs = {"Accept": "application/json", "User-Agent": "nix-agent/2 nous-portal"}
    data: Optional[bytes] = None
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    elif form is not None:
        data = urllib.parse.urlencode(form).encode("utf-8")
        hdrs["Content-Type"] = "application/x-www-form-urlencoded"
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            status = int(resp.status)
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read().decode("utf-8", "replace")
        except Exception:
            raw = ""
        status = int(exc.code)
    except urllib.error.URLError as exc:
        raise NousHTTPError(0, f"network error: {exc.reason}") from exc
    except OSError as exc:
        raise NousHTTPError(0, f"network error: {exc}") from exc
    try:
        body: Any = json.loads(raw) if raw else {}
    except ValueError:
        body = {"raw": raw[:500]}
    return status, body


def parse_expiry(value: Any, now: Optional[float] = None) -> float:
    """Convert an expiry (epoch seconds, relative seconds, or ISO-8601 string) to epoch seconds.

    Returns 0.0 when the value cannot be interpreted.
    """
    now = time.time() if now is None else now
    if value is None or value == "":
        return 0.0
    if isinstance(value, bool):
        return 0.0
    if isinstance(value, (int, float)):
        v = float(value)
        return v if v > 1e9 else now + v
    text = str(value).strip()
    try:
        v = float(text)
        return v if v > 1e9 else now + v
    except ValueError:
        pass
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return 0.0


class NousPortalAuth:
    """Device-code OAuth session manager for the Nous Portal."""

    def __init__(
        self,
        workspace: str | Path = ".",
        portal_url: Optional[str] = None,
        inference_url: Optional[str] = None,
        client_id: Optional[str] = None,
        scope: Optional[str] = None,
    ) -> None:
        self.workspace = Path(workspace).resolve()
        self.store_dir = self.workspace / "data" / "adk" / "nous_portal"
        self.auth_file = self.store_dir / "auth.json"
        self.portal_url = (portal_url or os.environ.get("NOUS_PORTAL_URL") or DEFAULT_PORTAL_URL).rstrip("/")
        self.inference_url = (
            inference_url or os.environ.get("NOUS_INFERENCE_URL") or DEFAULT_INFERENCE_URL
        ).rstrip("/")
        self.client_id = client_id or os.environ.get("NOUS_CLIENT_ID") or DEFAULT_CLIENT_ID
        self.scope = scope or os.environ.get("NOUS_SCOPE") or DEFAULT_SCOPE
        self._lock = threading.RLock()

    # ------------------------------------------------------------------ storage
    def _load(self) -> Dict[str, Any]:
        if not self.auth_file.exists():
            return {}
        try:
            data = json.loads(self.auth_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save(self, state: Dict[str, Any]) -> None:
        self.store_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.auth_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except Exception:
            pass
        os.replace(tmp, self.auth_file)

    # ------------------------------------------------------------- device flow
    def start_device_flow(self) -> Dict[str, Any]:
        status, body = http_json(
            "POST",
            f"{self.portal_url}/api/oauth/device/code",
            form={"client_id": self.client_id, "scope": self.scope},
        )
        if status >= 400 or not isinstance(body, dict) or "device_code" not in body:
            raise NousAuthError(f"Device authorization failed ({status}): {error_message(body)}")
        return body

    def poll_device_flow(self, device: Dict[str, Any], sleep: Callable[[float], None] = time.sleep) -> Dict[str, Any]:
        interval = max(1, int(device.get("interval", 5) or 5))
        deadline = time.time() + int(device.get("expires_in", 900) or 900)
        while time.time() < deadline:
            sleep(interval)
            status, body = http_json(
                "POST",
                f"{self.portal_url}/api/oauth/token",
                form={
                    "grant_type": DEVICE_GRANT,
                    "device_code": str(device["device_code"]),
                    "client_id": self.client_id,
                },
            )
            if status == 200 and isinstance(body, dict) and body.get("access_token"):
                return body
            err = body.get("error", "") if isinstance(body, dict) else ""
            if err == "authorization_pending":
                continue
            if err == "slow_down":
                interval += 5
                continue
            if err in ("access_denied", "expired_token"):
                raise NousAuthError(f"Login {err.replace('_', ' ')}.")
            raise NousAuthError(f"Token exchange failed ({status}): {error_message(body)}")
        raise NousAuthError("Login timed out before the device code was approved.")

    def _store_tokens(self, body: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            state = self._load()
            now = time.time()
            state["access_token"] = body["access_token"]
            state["access_expires_at"] = parse_expiry(body.get("expires_in"), now) or (now + 3600)
            if body.get("refresh_token"):
                state["refresh_token"] = body["refresh_token"]
            state["token_type"] = body.get("token_type", "Bearer")
            state["portal_url"] = self.portal_url
            state["client_id"] = self.client_id
            state["updated_at"] = now
            self._save(state)
            return state

    def login(
        self,
        open_browser: bool = True,
        printer: Callable[[str], None] = print,
    ) -> Dict[str, Any]:
        """Run the interactive device-code login and return ``status()``."""
        device = self.start_device_flow()
        url = device.get("verification_uri_complete") or device.get("verification_uri") or self.portal_url
        printer("Nous Portal login")
        printer(f"  1. Open: {url}")
        if device.get("user_code"):
            printer(f"  2. Confirm code: {device['user_code']}")
        printer("Waiting for approval...")
        if open_browser:
            try:
                webbrowser.open(url)
            except Exception:
                pass
        tokens = self.poll_device_flow(device)
        self._store_tokens(tokens)
        try:
            self.get_api_key()
        except Exception as exc:  # login succeeded, minting can be retried later
            printer(f"Logged in, but inference key minting is pending: {exc}")
        return self.status()

    def logout(self) -> bool:
        with self._lock:
            if self.auth_file.exists():
                self.auth_file.unlink()
                return True
            return False

    # ----------------------------------------------------------------- refresh
    def _refresh_locked(self) -> Dict[str, Any]:
        state = self._load()
        refresh = state.get("refresh_token")
        if not refresh:
            raise NousAuthError("Session expired and no refresh token is stored. Run login again.")
        status, body = http_json(
            "POST",
            f"{self.portal_url}/api/oauth/token",
            form={"grant_type": "refresh_token", "refresh_token": refresh, "client_id": self.client_id},
        )
        if status != 200 or not isinstance(body, dict) or not body.get("access_token"):
            raise NousAuthError(f"Token refresh failed ({status}): {error_message(body)}. Run login again.")
        return self._store_tokens(body)

    def refresh_access_token(self) -> Dict[str, Any]:
        with self._lock:
            return self._refresh_locked()

    def _mint_locked(self, min_ttl: int = 1800) -> str:
        state = self._load()
        access = state.get("access_token")
        if not access:
            raise NousAuthError("Not logged in. Run login first.")
        status, body = http_json(
            "POST",
            f"{self.portal_url}/api/oauth/agent-key",
            json_body={"min_ttl_seconds": int(min_ttl)},
            headers={"Authorization": f"Bearer {access}"},
        )
        if status == 404:
            # Portal without agent-key minting: the access token itself is the inference credential.
            state["agent_key"] = access
            state["agent_key_expires_at"] = float(state.get("access_expires_at", 0))
            self._save(state)
            return access
        if status >= 400 or not isinstance(body, dict):
            raise NousHTTPError(status, f"agent key mint failed: {error_message(body)}", body)
        key = body.get("api_key") or body.get("agent_key") or body.get("key")
        if not key:
            raise NousAuthError("Portal did not return an inference key.")
        now = time.time()
        expires = parse_expiry(body.get("expires_at"), now) or parse_expiry(body.get("expires_in"), now)
        state["agent_key"] = key
        state["agent_key_expires_at"] = expires or (now + min_ttl)
        state["updated_at"] = now
        self._save(state)
        return str(key)

    def invalidate_agent_key(self) -> None:
        """Forget the cached inference key (call after a 401 from the inference API)."""
        with self._lock:
            state = self._load()
            if state.pop("agent_key", None) is not None:
                state["agent_key_expires_at"] = 0
                self._save(state)

    # ------------------------------------------------------------- public API
    def get_api_key(self, min_ttl: int = 120) -> str:
        """Return a valid inference bearer credential, refreshing/minting as needed."""
        env_key = os.environ.get("NOUS_API_KEY", "").strip()
        if env_key:
            return env_key
        with self._lock:
            state = self._load()
            key = state.get("agent_key")
            if key and float(state.get("agent_key_expires_at", 0)) - time.time() > min_ttl:
                return str(key)
            if not state.get("access_token") and not state.get("refresh_token"):
                raise NousAuthError("Not logged in to Nous Portal. Run: python -m agent.adk_engine.nous_portal_cli login")
            if float(state.get("access_expires_at", 0)) - time.time() < 60:
                self._refresh_locked()
            try:
                return self._mint_locked()
            except NousHTTPError as exc:
                if exc.status != 401:
                    raise
                self._refresh_locked()
                return self._mint_locked()

    def is_authenticated(self) -> bool:
        if os.environ.get("NOUS_API_KEY", "").strip():
            return True
        state = self._load()
        return bool(state.get("access_token") or state.get("refresh_token"))

    def status(self) -> Dict[str, Any]:
        """Non-secret session summary."""
        now = time.time()
        if os.environ.get("NOUS_API_KEY", "").strip():
            return {"logged_in": True, "source": "env:NOUS_API_KEY", "portal_url": self.portal_url,
                    "inference_url": self.inference_url}
        state = self._load()
        logged_in = bool(state.get("access_token") or state.get("refresh_token"))
        return {
            "logged_in": logged_in,
            "source": "oauth" if logged_in else None,
            "portal_url": self.portal_url,
            "inference_url": self.inference_url,
            "client_id": self.client_id,
            "access_expires_in_s": int(float(state.get("access_expires_at", 0)) - now) if logged_in else 0,
            "agent_key_expires_in_s": int(float(state.get("agent_key_expires_at", 0)) - now) if state.get("agent_key") else 0,
            "has_refresh_token": bool(state.get("refresh_token")),
        }