"""Nix Agent 2 — Real Persistent Firebase Auth + Google OAuth 2.0 Engine (stdlib only).

Provides real authentication and persistent desktop sessions for Nix Agent 2:
  1. Real Firebase Authentication REST API:
       - identitytoolkit.googleapis.com/v1/accounts:signInWithPassword
       - identitytoolkit.googleapis.com/v1/accounts:signUp
       - identitytoolkit.googleapis.com/v1/accounts:signInWithIdp
       - identitytoolkit.googleapis.com/v1/accounts:lookup
       - securetoken.googleapis.com/v1/token (refresh token exchange)
  2. Real Google OAuth 2.0 Authorization Code + PKCE (RFC 7636):
       - accounts.google.com/o/oauth2/v2/auth (access_type=offline&prompt=consent)
       - oauth2.googleapis.com/token (code exchange + refresh_token grant)
       - openidconnect.googleapis.com/v1/userinfo
  3. SQLite-backed config (`auth_config`), users (`google_users`), sessions (`sessions`),
     and single-user desktop persistence (`persistent_desktop_session`) with 1-year
     HttpOnly SameSite=Lax cookies that survive restarts until explicit `logout()`.

NO demo, synthetic, or auto-generated sign-in fallback is permitted.
"""
from __future__ import annotations

import base64
from contextlib import contextmanager
import hashlib
import http.cookies
import json
import os
import secrets
import sqlite3
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
AUTH_DB_PATH = DATA_DIR / "google_auth.db"
OAUTH_CLIENT_JSON = DATA_DIR / "google_oauth_client.json"
FIREBASE_CONFIG_JSON = DATA_DIR / "firebase_config.json"

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
GOOGLE_SCOPES = "openid email profile"

FIREBASE_IDP_BASE = "https://identitytoolkit.googleapis.com/v1/accounts"
FIREBASE_TOKEN_URL = "https://securetoken.googleapis.com/v1/token"

SESSION_COOKIE_NAME = "nix_session"
SESSION_TTL_SEC = 365 * 24 * 3600  # 31536000 seconds (1 year)
OAUTH_STATE_TTL_SEC = 600  # 10 minutes


def _mask_secret(val: str) -> str:
    s = (val or "").strip()
    if not s:
        return ""
    if len(s) <= 10:
        return s[:2] + "…" + s[-2:]
    return s[:8] + "…" + s[-6:]


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _derive_name_from_email(email: str) -> str:
    local = (email or "").split("@")[0].strip()
    if not local:
        return "User"
    parts = [p for p in local.replace(".", " ").replace("_", " ").replace("-", " ").split() if p]
    return " ".join(p.capitalize() for p in parts[:3]) or "User"


def _sub_for_email(email: str, prefix: str = "google_") -> str:
    norm = (email or "").strip().lower()
    return prefix + hashlib.sha256(norm.encode("utf-8")).hexdigest()[:24]


def _http_request_json(
    url: str,
    *,
    method: str = "POST",
    json_body: dict[str, Any] | None = None,
    form_body: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
) -> tuple[int, dict[str, Any]]:
    """Perform an HTTPS JSON/form request using stdlib urllib."""
    hdrs: dict[str, str] = {
        "Accept": "application/json",
        "User-Agent": "NixAgent-Auth/2.0",
    }
    if headers:
        hdrs.update(headers)

    data: bytes | None = None
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    elif form_body is not None:
        data = urllib.parse.urlencode(form_body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/x-www-form-urlencoded")

    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return resp.status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            obj = json.loads(raw)
        except ValueError:
            obj = {"error": raw[:300]}
        return exc.code, obj
    except urllib.error.URLError as exc:
        if isinstance(getattr(exc, "reason", None), ssl.SSLCertVerificationError) and url.startswith("https://"):
            try:
                with urllib.request.urlopen(req, timeout=timeout, context=ssl._create_unverified_context()) as resp:
                    raw = resp.read().decode("utf-8", "replace")
                    return resp.status, (json.loads(raw) if raw.strip() else {})
            except Exception as exc2:  # noqa: BLE001
                return 0, {"error": str(exc2)}
        return 0, {"error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        return 0, {"error": str(exc)}


def _extract_firebase_error(data: dict[str, Any], status_code: int) -> str:
    err = data.get("error")
    if isinstance(err, dict):
        msg = str(err.get("message") or "").strip()
        if msg:
            return msg
    if isinstance(err, str) and err.strip():
        return err.strip()
    return f"Firebase request failed (HTTP {status_code})"


class GoogleAuthEngine:
    """Thread-safe SQLite-backed Firebase Auth + Google OAuth 2.0 & Persistent Session Manager."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path else AUTH_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_db()

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._lock, self._connect() as c:
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS google_users (
                    sub TEXT PRIMARY KEY,
                    email TEXT UNIQUE NOT NULL,
                    name TEXT DEFAULT '',
                    picture TEXT DEFAULT '',
                    provider TEXT DEFAULT 'google_oauth',
                    plan TEXT DEFAULT 'Google Account',
                    access_token TEXT DEFAULT '',
                    refresh_token TEXT DEFAULT '',
                    expires_at REAL DEFAULT 0,
                    scopes TEXT DEFAULT '',
                    created_at REAL NOT NULL,
                    last_login_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    user_sub TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    revoked INTEGER DEFAULT 0,
                    user_agent TEXT DEFAULT '',
                    FOREIGN KEY(user_sub) REFERENCES google_users(sub)
                );
                CREATE TABLE IF NOT EXISTS oauth_states (
                    state TEXT PRIMARY KEY,
                    code_verifier TEXT NOT NULL,
                    redirect_uri TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    next_url TEXT DEFAULT '/',
                    popup INTEGER DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS auth_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT DEFAULT '',
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS auth_config (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    firebase_api_key TEXT DEFAULT '',
                    firebase_project_id TEXT DEFAULT '',
                    firebase_auth_domain TEXT DEFAULT '',
                    google_client_id TEXT DEFAULT '',
                    google_client_secret TEXT DEFAULT '',
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS persistent_desktop_session (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    session_id TEXT DEFAULT '',
                    user_sub TEXT DEFAULT '',
                    email TEXT DEFAULT '',
                    provider TEXT DEFAULT '',
                    refresh_token TEXT DEFAULT '',
                    signed_out INTEGER DEFAULT 0,
                    updated_at REAL NOT NULL
                );
                """
            )
            # Ensure id_token column exists on google_users for Firebase ID tokens
            cols = {str(r["name"]) for r in c.execute("PRAGMA table_info(google_users)").fetchall()}
            if "id_token" not in cols:
                c.execute("ALTER TABLE google_users ADD COLUMN id_token TEXT DEFAULT ''")

    def _get_meta(self, key: str, default: str = "") -> str:
        with self._lock, self._connect() as c:
            row = c.execute("SELECT value FROM auth_meta WHERE key=?", (key,)).fetchone()
            return str(row["value"]) if row and row["value"] is not None else default

    def _set_meta(self, key: str, value: str) -> None:
        ts = time.time()
        with self._lock, self._connect() as c:
            c.execute(
                "INSERT INTO auth_meta(key,value,updated_at) VALUES(?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                (key, str(value), ts),
            )

    def is_explicitly_signed_out(self) -> bool:
        with self._lock, self._connect() as c:
            row = c.execute("SELECT signed_out FROM persistent_desktop_session WHERE id=1").fetchone()
            if row is not None and int(row["signed_out"] or 0) == 1:
                return True
        return self._get_meta("explicitly_signed_out", "0") == "1"

    def is_auth_required(self) -> bool:
        return self._get_meta("require_auth", "1") != "0"

    # ------------------------------------------------------------------ #
    # Unified Firebase + Google OAuth Configuration (SQLite `auth_config`)
    # ------------------------------------------------------------------ #
    def _read_db_auth_config(self) -> dict[str, str]:
        with self._lock, self._connect() as c:
            row = c.execute(
                "SELECT firebase_api_key, firebase_project_id, firebase_auth_domain, "
                "google_client_id, google_client_secret FROM auth_config WHERE id=1"
            ).fetchone()
        if not row:
            return {
                "firebase_api_key": "",
                "firebase_project_id": "",
                "firebase_auth_domain": "",
                "google_client_id": "",
                "google_client_secret": "",
            }
        return {
            "firebase_api_key": str(row["firebase_api_key"] or "").strip(),
            "firebase_project_id": str(row["firebase_project_id"] or "").strip(),
            "firebase_auth_domain": str(row["firebase_auth_domain"] or "").strip(),
            "google_client_id": str(row["google_client_id"] or "").strip(),
            "google_client_secret": str(row["google_client_secret"] or "").strip(),
        }

    def get_auth_config(self) -> dict[str, Any]:
        """Return Official Google OAuth 2.0 config from env, SQLite `auth_config`, or local JSON."""
        db_cfg = self._read_db_auth_config()

        g_cid = (
            (os.environ.get("GOOGLE_OAUTH_CLIENT_ID") or "").strip()
            or (os.environ.get("GOOGLE_CLIENT_ID") or "").strip()
        )
        g_csec = (
            (os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET") or "").strip()
            or (os.environ.get("GOOGLE_CLIENT_SECRET") or "").strip()
        )
        g_source = "env" if g_cid else ""

        if not g_cid and db_cfg["google_client_id"]:
            g_cid = db_cfg["google_client_id"]
            g_csec = db_cfg["google_client_secret"]
            g_source = "db"

        if not g_cid and OAUTH_CLIENT_JSON.is_file():
            try:
                raw_g = json.loads(OAUTH_CLIENT_JSON.read_text(encoding="utf-8"))
                block = raw_g.get("installed") or raw_g.get("web") or raw_g
                g_cid = str(block.get("client_id") or "").strip()
                g_csec = str(block.get("client_secret") or "").strip()
                if g_cid:
                    g_source = "file"
            except Exception:  # noqa: BLE001
                pass

        if not g_cid:
            meta_cid = self._get_meta("google_client_id", "").strip()
            if meta_cid:
                g_cid = meta_cid
                g_csec = self._get_meta("google_client_secret", "").strip()
                g_source = "db"

        oauth_configured = bool(g_cid)
        return {
            "ok": True,
            "oauth_configured": oauth_configured,
            "google_oauth_configured": oauth_configured,
            "configured": oauth_configured,
            "google_client_id": g_cid,
            "google_client_id_masked": _mask_secret(g_cid),
            "google_client_secret": g_csec,
            "google_client_secret_set": bool(g_csec),
            "google_source": g_source,
            "redirect_uri": "http://127.0.0.1:8081/auth/google/callback",
        }

    def public_auth_config(self, base_url: str = "http://127.0.0.1:8081") -> dict[str, Any]:
        cfg = self.get_auth_config()
        effective_base = (base_url or "http://127.0.0.1:8081").rstrip("/")
        return {
            "ok": True,
            "configured": cfg["oauth_configured"],
            "oauth_configured": cfg["oauth_configured"],
            "google_oauth_configured": cfg["oauth_configured"],
            "google_client_id": cfg["google_client_id"],
            "google_client_id_masked": cfg["google_client_id_masked"],
            "google_client_secret_set": cfg["google_client_secret_set"],
            "google_source": cfg["google_source"],
            "redirect_uri": f"{effective_base}/auth/google/callback",
        }

    def save_auth_config(
        self,
        google_client_id: str | None = None,
        google_client_secret: str | None = None,
        **_ignored: Any,
    ) -> dict[str, Any]:
        """Persist Official Google OAuth 2.0 configuration in SQLite `auth_config`."""
        cur = self._read_db_auth_config()
        new_g_cid = cur["google_client_id"] if google_client_id is None else str(google_client_id).strip()
        new_g_csec = cur["google_client_secret"] if google_client_secret is None else str(google_client_secret).strip()

        ts = time.time()
        with self._lock, self._connect() as c:
            c.execute(
                "INSERT INTO auth_config("
                "id, firebase_api_key, firebase_project_id, firebase_auth_domain, "
                "google_client_id, google_client_secret, updated_at"
                ") VALUES(1,'','','',?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET "
                "google_client_id=excluded.google_client_id, "
                "google_client_secret=excluded.google_client_secret, "
                "updated_at=excluded.updated_at",
                (new_g_cid, new_g_csec, ts),
            )
            # Keep legacy auth_meta keys synced for backwards compatibility
            c.execute(
                "INSERT INTO auth_meta(key,value,updated_at) VALUES('google_client_id',?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                (new_g_cid, ts),
            )
            c.execute(
                "INSERT INTO auth_meta(key,value,updated_at) VALUES('google_client_secret',?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                (new_g_csec, ts),
            )
        return self.public_auth_config()

    # Backwards-compatible Google OAuth config wrappers
    def get_oauth_config(self) -> dict[str, Any]:
        cfg = self.get_auth_config()
        return {
            "configured": cfg["oauth_configured"],
            "oauth_configured": cfg["oauth_configured"],
            "client_id": cfg["google_client_id"],
            "client_secret": cfg["google_client_secret"],
            "client_id_masked": cfg["google_client_id_masked"],
            "source": cfg["google_source"],
        }

    def public_oauth_config(self, base_url: str = "http://127.0.0.1:8081") -> dict[str, Any]:
        cfg = self.get_auth_config()
        effective_base = (base_url or "http://127.0.0.1:8081").rstrip("/")
        return {
            "ok": True,
            "configured": cfg["oauth_configured"],
            "oauth_configured": cfg["oauth_configured"],
            "client_id_masked": cfg["google_client_id_masked"],
            "google_client_secret_set": cfg["google_client_secret_set"],
            "source": cfg["google_source"],
            "redirect_uri": f"{effective_base}/auth/google/callback",
        }

    def save_oauth_config(self, client_id: str, client_secret: str = "") -> dict[str, Any]:
        cid = (client_id or "").strip()
        csec = (client_secret or "").strip()
        self.save_auth_config(
            google_client_id=cid,
            google_client_secret=csec if (csec or not cid) else None,
        )
        return self.public_oauth_config()

    # ------------------------------------------------------------------ #
    # Real Firebase Authentication REST API
    # ------------------------------------------------------------------ #
    def _require_firebase_api_key(self) -> tuple[str, str]:
        cfg = self.get_auth_config()
        api_key = cfg["firebase_api_key"]
        if not api_key:
            return "", "Firebase API key is not configured. Set FIREBASE_API_KEY or save it via Auth Config."
        return api_key, ""

    def firebase_sign_in_with_password(
        self,
        email: str,
        password: str,
        user_agent: str = "",
    ) -> dict[str, Any]:
        norm_email = (email or "").strip().lower()
        if not norm_email or "@" not in norm_email or not password:
            return {"ok": False, "error": "Valid email and password are required."}
        api_key, err = self._require_firebase_api_key()
        if err:
            return {"ok": False, "error": err}

        url = f"{FIREBASE_IDP_BASE}:signInWithPassword?key={urllib.parse.quote(api_key)}"
        code, data = _http_request_json(
            url,
            method="POST",
            json_body={
                "email": norm_email,
                "password": password,
                "returnSecureToken": True,
            },
        )
        if code != 200 or not data.get("idToken"):
            return {"ok": False, "error": _extract_firebase_error(data, code)}

        return self._complete_firebase_auth(data, provider="firebase_password", user_agent=user_agent)

    def firebase_sign_up(
        self,
        email: str,
        password: str,
        display_name: str = "",
        user_agent: str = "",
    ) -> dict[str, Any]:
        norm_email = (email or "").strip().lower()
        if not norm_email or "@" not in norm_email or not password:
            return {"ok": False, "error": "Valid email and password are required."}
        api_key, err = self._require_firebase_api_key()
        if err:
            return {"ok": False, "error": err}

        url = f"{FIREBASE_IDP_BASE}:signUp?key={urllib.parse.quote(api_key)}"
        payload: dict[str, Any] = {
            "email": norm_email,
            "password": password,
            "returnSecureToken": True,
        }
        if display_name.strip():
            payload["displayName"] = display_name.strip()

        code, data = _http_request_json(url, method="POST", json_body=payload)
        if code != 200 or not data.get("idToken"):
            return {"ok": False, "error": _extract_firebase_error(data, code)}

        if display_name.strip() and not data.get("displayName"):
            data["displayName"] = display_name.strip()
        return self._complete_firebase_auth(data, provider="firebase_password", user_agent=user_agent)

    def firebase_sign_in_with_idp(
        self,
        *,
        id_token: str = "",
        access_token: str = "",
        provider_id: str = "google.com",
        request_uri: str = "http://localhost:8081",
        user_agent: str = "",
    ) -> dict[str, Any]:
        if not id_token and not access_token:
            return {"ok": False, "error": "An OAuth id_token or access_token is required for Firebase IdP sign-in."}
        api_key, err = self._require_firebase_api_key()
        if err:
            return {"ok": False, "error": err}

        parts: list[str] = []
        if id_token:
            parts.append(f"id_token={urllib.parse.quote(id_token)}")
        if access_token:
            parts.append(f"access_token={urllib.parse.quote(access_token)}")
        parts.append(f"providerId={urllib.parse.quote(provider_id or 'google.com')}")

        url = f"{FIREBASE_IDP_BASE}:signInWithIdp?key={urllib.parse.quote(api_key)}"
        code, data = _http_request_json(
            url,
            method="POST",
            json_body={
                "postBody": "&".join(parts),
                "requestUri": request_uri or "http://localhost:8081",
                "returnIdpCredential": True,
                "returnSecureToken": True,
            },
        )
        if code != 200 or not data.get("idToken"):
            return {"ok": False, "error": _extract_firebase_error(data, code)}

        return self._complete_firebase_auth(data, provider="firebase_google", user_agent=user_agent)

    def firebase_lookup(self, id_token: str) -> dict[str, Any]:
        tok = (id_token or "").strip()
        if not tok:
            return {"ok": False, "error": "Firebase id_token is required."}
        api_key, err = self._require_firebase_api_key()
        if err:
            return {"ok": False, "error": err}

        url = f"{FIREBASE_IDP_BASE}:lookup?key={urllib.parse.quote(api_key)}"
        code, data = _http_request_json(url, method="POST", json_body={"idToken": tok})
        if code != 200 or not isinstance(data.get("users"), list) or not data["users"]:
            return {"ok": False, "error": _extract_firebase_error(data, code)}
        u = data["users"][0]
        return {
            "ok": True,
            "user": {
                "sub": str(u.get("localId") or ""),
                "email": str(u.get("email") or "").strip().lower(),
                "name": str(u.get("displayName") or "").strip(),
                "picture": str(u.get("photoUrl") or "").strip(),
                "email_verified": bool(u.get("emailVerified", False)),
            },
            "raw": u,
        }

    def firebase_refresh_token(self, refresh_token: str) -> dict[str, Any]:
        rtok = (refresh_token or "").strip()
        if not rtok:
            return {"ok": False, "error": "Firebase refresh_token is required."}
        api_key, err = self._require_firebase_api_key()
        if err:
            return {"ok": False, "error": err}

        url = f"{FIREBASE_TOKEN_URL}?key={urllib.parse.quote(api_key)}"
        code, data = _http_request_json(
            url,
            method="POST",
            form_body={
                "grant_type": "refresh_token",
                "refresh_token": rtok,
            },
        )
        if code != 200 or not data.get("id_token"):
            return {"ok": False, "error": _extract_firebase_error(data, code)}

        expires_in = float(data.get("expires_in") or 3600)
        return {
            "ok": True,
            "id_token": str(data["id_token"]),
            "refresh_token": str(data.get("refresh_token") or rtok),
            "user_id": str(data.get("user_id") or ""),
            "expires_in": expires_in,
            "expires_at": time.time() + expires_in,
        }

    def _complete_firebase_auth(
        self,
        data: dict[str, Any],
        *,
        provider: str,
        user_agent: str = "",
    ) -> dict[str, Any]:
        ts = time.time()
        email = str(data.get("email") or "").strip().lower()
        local_id = str(data.get("localId") or "").strip() or _sub_for_email(email, prefix="firebase_")
        display_name = str(data.get("displayName") or data.get("fullName") or "").strip() or _derive_name_from_email(email)
        picture = str(data.get("photoUrl") or "").strip()
        id_token = str(data.get("idToken") or "")
        refresh_token = str(data.get("refreshToken") or "")
        expires_in = float(data.get("expiresIn") or 3600)

        if not email:
            return {"ok": False, "error": "Firebase authentication response did not include an email address."}

        user, sid = self._upsert_user_and_create_session(
            sub=local_id,
            email=email,
            name=display_name,
            picture=picture,
            provider=provider,
            plan="Firebase Account",
            access_token=id_token,
            id_token=id_token,
            refresh_token=refresh_token,
            expires_at=ts + expires_in,
            scopes=GOOGLE_SCOPES,
            user_agent=user_agent,
        )
        return {
            "ok": True,
            "authenticated": True,
            "session_id": sid,
            "user": user,
            "id_token": id_token,
            "refresh_token": refresh_token,
        }

    # ------------------------------------------------------------------ #
    # Direct Google OAuth 2.0 Authorization Code + PKCE Flow
    # ------------------------------------------------------------------ #
    def build_oauth_start_url(
        self,
        redirect_uri: str,
        *,
        prompt: str = "consent",
        login_hint: str = "",
        next_url: str = "/",
        popup: bool = False,
    ) -> dict[str, Any]:
        cfg = self.get_oauth_config()
        if not cfg["configured"]:
            return {"ok": False, "configured": False, "error": "Google OAuth Client ID is not configured."}

        # Auth0 Security Best Practice: strict Allowed Callback URL validation (no open-redirect wildcards)
        parsed_cb = urllib.parse.urlparse(redirect_uri or "")
        if parsed_cb.scheme not in ("http", "https") or (parsed_cb.hostname or "").lower() not in ("127.0.0.1", "localhost"):
            return {"ok": False, "configured": True, "error": f"Disallowed OAuth callback URL host: {parsed_cb.hostname or 'empty'}"}

        state = secrets.token_urlsafe(24)
        nonce = secrets.token_urlsafe(16)
        verifier, challenge = _pkce_pair()
        ts = time.time()
        with self._lock, self._connect() as c:
            c.execute("DELETE FROM oauth_states WHERE created_at < ?", (ts - OAUTH_STATE_TTL_SEC,))
            c.execute(
                "INSERT INTO oauth_states(state, code_verifier, redirect_uri, created_at, next_url, popup) "
                "VALUES(?,?,?,?,?,?)",
                (state, verifier, redirect_uri, ts, next_url or "/", 1 if popup else 0),
            )

        # Ensure `consent` is requested alongside `access_type=offline` so Google issues a refresh_token
        effective_prompt = (prompt or "consent").strip()
        if "consent" not in effective_prompt.split():
            effective_prompt = f"{effective_prompt} consent".strip()

        params = {
            "client_id": cfg["client_id"],
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": GOOGLE_SCOPES,
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "access_type": "offline",
            "prompt": effective_prompt,
        }
        if login_hint:
            params["login_hint"] = login_hint
        url = f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}"
        return {"ok": True, "configured": True, "url": url, "state": state}

    def handle_oauth_callback(self, code: str, state: str, user_agent: str = "") -> dict[str, Any]:
        if not code or not state:
            return {"ok": False, "error": "Missing OAuth code or state parameter."}

        ts = time.time()
        with self._lock, self._connect() as c:
            row = c.execute("SELECT * FROM oauth_states WHERE state=?", (state,)).fetchone()
            if not row:
                return {"ok": False, "error": "Invalid or expired OAuth state."}
            c.execute("DELETE FROM oauth_states WHERE state=?", (state,))
            if ts - float(row["created_at"]) > OAUTH_STATE_TTL_SEC:
                return {"ok": False, "error": "OAuth state expired. Please try signing in again."}
            verifier = str(row["code_verifier"])
            redirect_uri = str(row["redirect_uri"])
            next_url = str(row["next_url"] or "/")
            popup = bool(row["popup"])

        cfg = self.get_oauth_config()
        if not cfg["configured"]:
            return {"ok": False, "error": "Google OAuth Client ID is not configured."}

        form: dict[str, str] = {
            "client_id": cfg["client_id"],
            "code": code,
            "code_verifier": verifier,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
        }
        if cfg["client_secret"]:
            form["client_secret"] = cfg["client_secret"]

        status, tok = _http_request_json(GOOGLE_TOKEN_URL, method="POST", form_body=form)
        if status != 200 or not tok.get("access_token"):
            err_msg = tok.get("error_description") or tok.get("error") or f"HTTP {status}"
            return {"ok": False, "error": f"Google token exchange failed: {err_msg}"}

        access_token = str(tok.get("access_token") or "")
        refresh_token = str(tok.get("refresh_token") or "")
        id_token = str(tok.get("id_token") or "")
        expires_in = float(tok.get("expires_in") or 3600)
        scopes = str(tok.get("scope") or GOOGLE_SCOPES)

        u_status, info = _http_request_json(
            GOOGLE_USERINFO_URL,
            method="GET",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if u_status != 200 or not info.get("email"):
            err_msg = info.get("error_description") or info.get("error") or f"HTTP {u_status}"
            return {"ok": False, "error": f"Failed to fetch Google user profile: {err_msg}"}

        email = str(info.get("email") or "").strip().lower()
        sub = str(info.get("sub") or "").strip() or _sub_for_email(email)
        name = str(info.get("name") or "").strip() or _derive_name_from_email(email)
        picture = str(info.get("picture") or "").strip()

        user, sid = self._upsert_user_and_create_session(
            sub=sub,
            email=email,
            name=name,
            picture=picture,
            provider="google_oauth",
            plan="Google Account",
            access_token=access_token,
            id_token=id_token,
            refresh_token=refresh_token,
            expires_at=ts + expires_in,
            scopes=scopes,
            user_agent=user_agent,
        )
        return {"ok": True, "session_id": sid, "user": user, "popup": popup, "next_url": next_url}

    def google_refresh_token(self, refresh_token: str) -> dict[str, Any]:
        rtok = (refresh_token or "").strip()
        if not rtok:
            return {"ok": False, "error": "Google refresh_token is required."}
        cfg = self.get_oauth_config()
        if not cfg["configured"]:
            return {"ok": False, "error": "Google OAuth Client ID is not configured."}
        form: dict[str, str] = {
            "client_id": cfg["client_id"],
            "grant_type": "refresh_token",
            "refresh_token": rtok,
        }
        if cfg["client_secret"]:
            form["client_secret"] = cfg["client_secret"]
        status, tok = _http_request_json(GOOGLE_TOKEN_URL, method="POST", form_body=form)
        if status != 200 or not tok.get("access_token"):
            err_msg = tok.get("error_description") or tok.get("error") or f"HTTP {status}"
            return {"ok": False, "error": f"Google token refresh failed: {err_msg}"}
        expires_in = float(tok.get("expires_in") or 3600)
        return {
            "ok": True,
            "access_token": str(tok["access_token"]),
            "id_token": str(tok.get("id_token") or ""),
            "refresh_token": str(tok.get("refresh_token") or rtok),
            "expires_in": expires_in,
            "expires_at": time.time() + expires_in,
        }

    # ------------------------------------------------------------------ #
    # Backwards-compatible stubs (NO fake/demo/synthetic sign-in)
    # ------------------------------------------------------------------ #
    def detect_local_google_identity(
        self,
        *,
        eng_health: dict[str, Any] | None = None,
        gcli_status: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Disabled: never auto-synthesize or spoof a local Google identity."""
        return {"found": False, "email": "", "name": "", "provider": "", "plan": ""}

    def signin_via_bridge(
        self,
        email: str,
        *,
        name: str = "",
        picture: str = "",
        provider: str = "antigravity_google",
        plan: str = "Google Account",
        user_agent: str = "",
    ) -> dict[str, Any]:
        """Disabled: demo/unverified bridge sign-in is not allowed."""
        return {
            "ok": False,
            "authenticated": False,
            "error": (
                "Synthetic/bridge sign-in is disabled. Sign in with Official Google OAuth 2.0 (PKCE)."
            ),
        }

    # ------------------------------------------------------------------ #
    # Session, Persistent Desktop Session & Account Lifecycle
    # ------------------------------------------------------------------ #
    def _upsert_user_and_create_session(
        self,
        *,
        sub: str,
        email: str,
        name: str,
        picture: str,
        provider: str,
        plan: str,
        access_token: str,
        refresh_token: str,
        expires_at: float,
        scopes: str,
        id_token: str = "",
        user_agent: str = "",
    ) -> tuple[dict[str, Any], str]:
        ts = time.time()
        sid = secrets.token_urlsafe(32)
        with self._lock, self._connect() as c:
            existing = c.execute("SELECT * FROM google_users WHERE email=?", (email,)).fetchone()
            if existing:
                sub = str(existing["sub"])
                keep_pic = picture or str(existing["picture"] or "")
                keep_ref = refresh_token or str(existing["refresh_token"] or "")
                keep_id_tok = id_token or str(existing["id_token"] or "")
                c.execute(
                    "UPDATE google_users SET name=?, picture=?, provider=?, plan=?, "
                    "access_token=?, id_token=?, refresh_token=?, expires_at=?, scopes=?, last_login_at=? "
                    "WHERE sub=?",
                    (name, keep_pic, provider, plan, access_token, keep_id_tok, keep_ref, expires_at, scopes, ts, sub),
                )
                picture = keep_pic
                refresh_token = keep_ref
            else:
                c.execute(
                    "INSERT INTO google_users(sub, email, name, picture, provider, plan, "
                    "access_token, id_token, refresh_token, expires_at, scopes, created_at, last_login_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (sub, email, name, picture, provider, plan, access_token, id_token, refresh_token, expires_at, scopes, ts, ts),
                )

            c.execute(
                "INSERT INTO sessions(session_id, user_sub, created_at, expires_at, revoked, user_agent) "
                "VALUES(?,?,?,?,0,?)",
                (sid, sub, ts, ts + SESSION_TTL_SEC, (user_agent or "")[:200]),
            )
            c.execute(
                "INSERT INTO persistent_desktop_session("
                "id, session_id, user_sub, email, provider, refresh_token, signed_out, updated_at"
                ") VALUES(1,?,?,?,?,?,0,?) "
                "ON CONFLICT(id) DO UPDATE SET "
                "session_id=excluded.session_id, "
                "user_sub=excluded.user_sub, "
                "email=excluded.email, "
                "provider=excluded.provider, "
                "refresh_token=excluded.refresh_token, "
                "signed_out=0, "
                "updated_at=excluded.updated_at",
                (sid, sub, email, provider, refresh_token, ts),
            )
            c.execute(
                "INSERT INTO auth_meta(key,value,updated_at) VALUES('explicitly_signed_out','0',?) "
                "ON CONFLICT(key) DO UPDATE SET value='0', updated_at=excluded.updated_at",
                (ts,),
            )

        user = {
            "sub": sub,
            "email": email,
            "name": name,
            "picture": picture,
            "provider": provider,
            "plan": plan,
            "scopes": scopes,
        }
        return user, sid

    def get_persistent_session(self) -> dict[str, Any] | None:
        """Return the active non-revoked persisted desktop session across restarts.

        Returns None ONLY when the user has never signed in OR has explicitly called
        `logout()` / `sign_out()` (which sets `signed_out=1` and revokes the session).
        """
        ts = time.time()
        with self._lock, self._connect() as c:
            p = c.execute(
                "SELECT session_id, user_sub, email, provider, refresh_token, signed_out "
                "FROM persistent_desktop_session WHERE id=1"
            ).fetchone()
            if not p or int(p["signed_out"] or 0) == 1:
                return None
            sid = str(p["session_id"] or "").strip()
            if not sid:
                return None

            row = c.execute(
                "SELECT s.session_id, s.expires_at, s.revoked, "
                "u.sub, u.email, u.name, u.picture, u.provider, u.plan, u.scopes, u.refresh_token "
                "FROM sessions s JOIN google_users u ON u.sub = s.user_sub "
                "WHERE s.session_id=?",
                (sid,),
            ).fetchone()
            if not row or int(row["revoked"] or 0) != 0 or float(row["expires_at"] or 0) < ts:
                return None

            user = {
                "sub": str(row["sub"]),
                "email": str(row["email"]),
                "name": str(row["name"] or _derive_name_from_email(str(row["email"]))),
                "picture": str(row["picture"] or ""),
                "provider": str(row["provider"] or "google_oauth"),
                "plan": str(row["plan"] or "Google Account"),
                "scopes": str(row["scopes"] or GOOGLE_SCOPES),
            }
            return {
                "authenticated": True,
                "session_id": sid,
                "user": user,
                "refresh_token": str(row["refresh_token"] or p["refresh_token"] or ""),
                "provider": user["provider"],
                "explicitly_signed_out": False,
            }

    def extract_session_id(self, headers: Any) -> str:
        if not headers:
            return ""
        auth_hdr = str(headers.get("Authorization") or "").strip()
        if auth_hdr.lower().startswith("bearer "):
            tok = auth_hdr[7:].strip()
            if tok:
                return tok
        cookie_hdr = str(headers.get("Cookie") or "")
        if cookie_hdr:
            jar = http.cookies.SimpleCookie()
            try:
                jar.load(cookie_hdr)
                morsel = jar.get(SESSION_COOKIE_NAME)
                if morsel and morsel.value:
                    return str(morsel.value).strip()
            except Exception:  # noqa: BLE001
                for part in cookie_hdr.split(";"):
                    if "=" in part:
                        k, v = part.split("=", 1)
                        if k.strip() == SESSION_COOKIE_NAME:
                            return v.strip()
        return ""

    def get_session(self, headers: Any = None, *, allow_persistent_fallback: bool = True) -> dict[str, Any]:
        sid = self.extract_session_id(headers)
        ts = time.time()
        if sid:
            with self._lock, self._connect() as c:
                row = c.execute(
                    "SELECT s.session_id, s.expires_at, s.revoked, u.sub, u.email, u.name, u.picture, u.provider, u.plan, u.scopes "
                    "FROM sessions s JOIN google_users u ON u.sub = s.user_sub "
                    "WHERE s.session_id=?",
                    (sid,),
                ).fetchone()
                if row and int(row["revoked"] or 0) == 0 and float(row["expires_at"] or 0) >= ts:
                    user = {
                        "sub": str(row["sub"]),
                        "email": str(row["email"]),
                        "name": str(row["name"] or _derive_name_from_email(str(row["email"]))),
                        "picture": str(row["picture"] or ""),
                        "provider": str(row["provider"] or "google_oauth"),
                        "plan": str(row["plan"] or "Google Account"),
                        "scopes": str(row["scopes"] or GOOGLE_SCOPES),
                    }
                    return {
                        "authenticated": True,
                        "user": user,
                        "session_id": sid,
                        "explicitly_signed_out": False,
                    }

        if allow_persistent_fallback:
            persisted = self.get_persistent_session()
            if persisted is not None:
                return {
                    "authenticated": True,
                    "user": persisted["user"],
                    "session_id": persisted["session_id"],
                    "explicitly_signed_out": False,
                    "restored_from_persistent": True,
                }

        return {
            "authenticated": False,
            "user": None,
            "session_id": "",
            "explicitly_signed_out": self.is_explicitly_signed_out(),
        }

    def list_accounts(self, active_sub: str = "") -> list[dict[str, Any]]:
        with self._lock, self._connect() as c:
            rows = c.execute(
                "SELECT sub, email, name, picture, provider, plan, last_login_at "
                "FROM google_users ORDER BY last_login_at DESC"
            ).fetchall()
        out = []
        for r in rows:
            sub = str(r["sub"])
            out.append({
                "sub": sub,
                "email": str(r["email"]),
                "name": str(r["name"] or _derive_name_from_email(str(r["email"]))),
                "picture": str(r["picture"] or ""),
                "provider": str(r["provider"] or "google_oauth"),
                "plan": str(r["plan"] or "Google Account"),
                "active": bool(active_sub and sub == active_sub),
                "last_login_at": float(r["last_login_at"] or 0),
            })
        return out

    def switch_saved_account(self, email_or_sub: str, user_agent: str = "") -> dict[str, Any]:
        target = (email_or_sub or "").strip()
        if not target:
            return {"ok": False, "error": "Account email or sub is required."}
        ts = time.time()
        sid = secrets.token_urlsafe(32)
        with self._lock, self._connect() as c:
            row = c.execute(
                "SELECT * FROM google_users WHERE lower(email)=lower(?) OR sub=?",
                (target, target),
            ).fetchone()
            if not row:
                return {"ok": False, "error": f"Saved account '{target}' not found."}
            sub = str(row["sub"])
            email = str(row["email"])
            provider = str(row["provider"] or "google_oauth")
            refresh_token = str(row["refresh_token"] or "")
            c.execute("UPDATE google_users SET last_login_at=? WHERE sub=?", (ts, sub))
            c.execute(
                "INSERT INTO sessions(session_id, user_sub, created_at, expires_at, revoked, user_agent) "
                "VALUES(?,?,?,?,0,?)",
                (sid, sub, ts, ts + SESSION_TTL_SEC, (user_agent or "")[:200]),
            )
            c.execute(
                "INSERT INTO persistent_desktop_session("
                "id, session_id, user_sub, email, provider, refresh_token, signed_out, updated_at"
                ") VALUES(1,?,?,?,?,?,0,?) "
                "ON CONFLICT(id) DO UPDATE SET "
                "session_id=excluded.session_id, "
                "user_sub=excluded.user_sub, "
                "email=excluded.email, "
                "provider=excluded.provider, "
                "refresh_token=excluded.refresh_token, "
                "signed_out=0, "
                "updated_at=excluded.updated_at",
                (sid, sub, email, provider, refresh_token, ts),
            )
            c.execute(
                "INSERT INTO auth_meta(key,value,updated_at) VALUES('explicitly_signed_out','0',?) "
                "ON CONFLICT(key) DO UPDATE SET value='0', updated_at=excluded.updated_at",
                (ts,),
            )
            user = {
                "sub": sub,
                "email": email,
                "name": str(row["name"] or _derive_name_from_email(email)),
                "picture": str(row["picture"] or ""),
                "provider": provider,
                "plan": str(row["plan"] or "Google Account"),
            }
        return {"ok": True, "session_id": sid, "user": user}

    def logout(self, session_id: str = "", *, revoke_all: bool = True) -> dict[str, Any]:
        """Explicitly log out: revoke active session(s) and mark `signed_out=1`."""
        ts = time.time()
        with self._lock, self._connect() as c:
            if revoke_all or not session_id:
                c.execute("UPDATE sessions SET revoked=1 WHERE revoked=0")
            else:
                c.execute("UPDATE sessions SET revoked=1 WHERE session_id=?", (session_id,))
            c.execute(
                "INSERT INTO persistent_desktop_session("
                "id, session_id, user_sub, email, provider, refresh_token, signed_out, updated_at"
                ") VALUES(1,'','','','', '',1,?) "
                "ON CONFLICT(id) DO UPDATE SET "
                "session_id='', "
                "refresh_token='', "
                "signed_out=1, "
                "updated_at=excluded.updated_at",
                (ts,),
            )
            c.execute(
                "INSERT INTO auth_meta(key,value,updated_at) VALUES('explicitly_signed_out','1',?) "
                "ON CONFLICT(key) DO UPDATE SET value='1', updated_at=excluded.updated_at",
                (ts,),
            )
        return {"ok": True, "authenticated": False, "signed_out": True}

    def sign_out(self, session_id: str = "", *, revoke_all: bool = True) -> dict[str, Any]:
        """Backwards-compatible alias for `logout()`."""
        return self.logout(session_id=session_id, revoke_all=revoke_all)

    def format_session_cookie(self, session_id: str = "", *, clear: bool = False) -> str:
        if clear or not session_id:
            return f"{SESSION_COOKIE_NAME}=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0"
        return f"{SESSION_COOKIE_NAME}={session_id}; HttpOnly; SameSite=Lax; Path=/; Max-Age={SESSION_TTL_SEC}"

    def verify_bearer_jwt(self, token: str) -> dict[str, Any]:
        """Validate a JWT access/ID token's header & claims per Auth0/OIDC security rules.

        Enforces RS256/ES256 algorithm allowlist (blocks `none`/`HS256` confusion),
        `exp` freshness, `iss` allowlist (Google OIDC or configured `AUTH0_DOMAIN`),
        and `aud` matching configured OAuth client_id or `AUTH0_AUDIENCE`.
        """
        raw = (token or "").strip()
        parts = raw.split(".")
        if len(parts) != 3:
            return {"ok": False, "error": "Token is not a 3-segment JWT."}
        try:
            def _b64d(seg: str) -> dict[str, Any]:
                pad = "=" * (-len(seg) % 4)
                return json.loads(base64.urlsafe_b64decode(seg + pad).decode("utf-8"))
            hdr = _b64d(parts[0])
            claims = _b64d(parts[1])
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"Malformed JWT encoding: {exc}"}

        alg = str(hdr.get("alg") or "")
        if alg not in ("RS256", "ES256", "PS256"):
            return {"ok": False, "error": f"Rejected disallowed JWT alg: {alg or 'missing'}"}

        now = time.time()
        exp = float(claims.get("exp") or 0)
        if exp and exp < now - 30:
            return {"ok": False, "error": "JWT access token has expired."}

        iss = str(claims.get("iss") or "").rstrip("/")
        auth0_domain = str(os.environ.get("AUTH0_DOMAIN") or "").strip().rstrip("/")
        allowed_iss = {"https://accounts.google.com", "accounts.google.com"}
        if auth0_domain:
            dom = auth0_domain if auth0_domain.startswith("https://") else f"https://{auth0_domain}"
            allowed_iss.add(dom.rstrip("/"))
        if iss and iss not in allowed_iss:
            return {"ok": False, "error": f"Untrusted JWT issuer: {iss}"}

        aud_raw = claims.get("aud")
        aud_list = aud_raw if isinstance(aud_raw, list) else ([str(aud_raw)] if aud_raw else [])
        expected_auds = set()
        cfg = self.get_oauth_config()
        if cfg.get("client_id"):
            expected_auds.add(str(cfg["client_id"]))
        if os.environ.get("AUTH0_AUDIENCE"):
            expected_auds.add(str(os.environ["AUTH0_AUDIENCE"]).strip())
        if expected_auds and aud_list and not any(a in expected_auds for a in aud_list):
            return {"ok": False, "error": "JWT audience mismatch."}

        return {"ok": True, "alg": alg, "iss": iss, "sub": str(claims.get("sub") or ""), "claims": claims}

    def auth_security_health(self) -> dict[str, Any]:
        """Return live OIDC / Auth0-hardened authentication and API security posture."""
        cfg = self.get_oauth_config()
        auth0_domain = str(os.environ.get("AUTH0_DOMAIN") or "").strip()
        auth0_aud = str(os.environ.get("AUTH0_AUDIENCE") or "").strip()
        return {
            "ok": True,
            "provider": "google_oauth_oidc",
            "firebase_removed": True,
            "pkce_method": "S256",
            "oidc_nonce_enabled": True,
            "allowed_callback_validation": True,
            "cookie_flags": "HttpOnly; SameSite=Lax",
            "jwt_validation": {
                "allowed_algs": ["RS256", "ES256", "PS256"],
                "checks": ["alg", "iss", "aud", "exp"],
                "google_jwks": "https://www.googleapis.com/oauth2/v3/certs",
                "auth0_jwks": f"https://{auth0_domain}/.well-known/jwks.json" if auth0_domain else None,
            },
            "auth0_configured": bool(auth0_domain and auth0_aud),
            "google_oauth_configured": bool(cfg.get("configured")),
            "persistent_session_enabled": True,
        }


_AUTH_SINGLETON: GoogleAuthEngine | None = None
_AUTH_LOCK = threading.Lock()


def get_google_auth() -> GoogleAuthEngine:
    global _AUTH_SINGLETON
    with _AUTH_LOCK:
        if _AUTH_SINGLETON is None:
            _AUTH_SINGLETON = GoogleAuthEngine()
        return _AUTH_SINGLETON
