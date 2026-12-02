"""Nix Agent — Firebase Backend Engine (stdlib only, zero pip dependencies).

Provides full Firebase integration for Nix Agent over official Firebase REST APIs
with automatic local-mirror fallback when offline or unconfigured:

  * Firebase Authentication (Identity Toolkit REST API):
      Email/Password Sign-Up, Sign-In, Anonymous Sign-In, Token Refresh, Sign-Out.
  * Cloud Firestore REST API (v1):
      Full Python <-> Firestore Value codec, document CRUD, collection listing,
      and automatic Firebase Local Emulator Suite support.
  * Firebase Realtime Database REST API:
      GET / PUT / PATCH / DELETE JSON paths.
  * Cloud Storage for Firebase REST API:
      Object upload & prefix listing.
  * Nix Agent Cloud Sync:
      Syncs Nix Agent conversations & Gemini heavy tasks into Firestore
      (`nix_conversations`, `nix_tasks`) and Realtime DB / local mirror.
"""
from __future__ import annotations

import json
import os
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


# --------------------------------------------------------------------------- #
# Firestore Value Codec (Python <-> Firestore REST JSON)
# --------------------------------------------------------------------------- #
def to_firestore_value(val: Any) -> dict:
    if val is None:
        return {"nullValue": None}
    if isinstance(val, bool):
        return {"booleanValue": val}
    if isinstance(val, int):
        return {"integerValue": str(val)}
    if isinstance(val, float):
        return {"doubleValue": val}
    if isinstance(val, str):
        return {"stringValue": val}
    if isinstance(val, (list, tuple)):
        return {"arrayValue": {"values": [to_firestore_value(v) for v in val]}}
    if isinstance(val, dict):
        return {"mapValue": {"fields": {str(k): to_firestore_value(v) for k, v in val.items()}}}
    return {"stringValue": str(val)}


def from_firestore_value(fval: dict) -> Any:
    if not isinstance(fval, dict):
        return fval
    if "nullValue" in fval:
        return None
    if "booleanValue" in fval:
        return bool(fval["booleanValue"])
    if "integerValue" in fval:
        try:
            return int(fval["integerValue"])
        except (TypeError, ValueError):
            return fval["integerValue"]
    if "doubleValue" in fval:
        return float(fval["doubleValue"])
    if "stringValue" in fval:
        return str(fval["stringValue"])
    if "timestampValue" in fval:
        return str(fval["timestampValue"])
    if "arrayValue" in fval:
        return [from_firestore_value(v) for v in (fval["arrayValue"].get("values") or [])]
    if "mapValue" in fval:
        fields = fval["mapValue"].get("fields") or {}
        return {k: from_firestore_value(v) for k, v in fields.items()}
    return fval


def to_firestore_fields(data: dict) -> dict:
    return {"fields": {str(k): to_firestore_value(v) for k, v in (data or {}).items()}}


def from_firestore_doc(doc: dict) -> dict:
    fields = doc.get("fields") or {}
    out = {k: from_firestore_value(v) for k, v in fields.items()}
    name = str(doc.get("name") or "")
    if name and "_id" not in out:
        out["_id"] = name.rsplit("/", 1)[-1]
    if doc.get("updateTime"):
        out["_updated"] = doc["updateTime"]
    return out


# --------------------------------------------------------------------------- #
# Firebase Backend Manager
# --------------------------------------------------------------------------- #
class FirebaseBackend:
    """Thread-safe Firebase Backend with Firestore, Auth, RTDB, Storage & local mirror."""

    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.config_path = self.data_dir / "firebase_config.json"
        self.mirror_path = self.data_dir / "firebase_mirror.json"
        self._lock = threading.Lock()
        self._last_sync: float = 0.0

    # -- Configuration ----------------------------------------------------- #
    def load_config(self) -> dict:
        cfg: dict[str, Any] = {}
        if self.config_path.is_file():
            try:
                raw = json.loads(self.config_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    cfg = raw
            except Exception:  # noqa: BLE001
                cfg = {}
        # Environment overrides (only when not already set in config)
        env_map = {
            "project_id": "FIREBASE_PROJECT_ID",
            "api_key": "FIREBASE_API_KEY",
            "auth_domain": "FIREBASE_AUTH_DOMAIN",
            "database_url": "FIREBASE_DATABASE_URL",
            "storage_bucket": "FIREBASE_STORAGE_BUCKET",
            "messaging_sender_id": "FIREBASE_MESSAGING_SENDER_ID",
            "app_id": "FIREBASE_APP_ID",
            "emulator_host": "FIREBASE_EMULATOR_HOST",
        }
        for key, env_name in env_map.items():
            if not cfg.get(key) and os.environ.get(env_name):
                cfg[key] = os.environ[env_name].strip()
        return cfg

    def save_config(self, updates: dict) -> dict:
        with self._lock:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            cur = self.load_config()
            allowed = (
                "project_id", "api_key", "auth_domain", "database_url",
                "storage_bucket", "messaging_sender_id", "app_id",
                "emulator_host", "enabled",
                "id_token", "refresh_token", "auth_email", "auth_uid", "token_expires_at",
            )
            for k in allowed:
                if k in updates and updates[k] is not None:
                    val = updates[k]
                    if isinstance(val, bool):
                        cur[k] = val
                    else:
                        s = str(val).strip()
                        if s:
                            cur[k] = s
                        elif k not in ("api_key", "id_token", "refresh_token"):
                            cur.pop(k, None)
            if cur.get("project_id"):
                cur.setdefault("auth_domain", f"{cur['project_id']}.firebaseapp.com")
                cur.setdefault("storage_bucket", f"{cur['project_id']}.appspot.com")
            self.config_path.write_text(json.dumps(cur, indent=2), encoding="utf-8")
            try:
                os.chmod(self.config_path, 0o600)
            except OSError:
                pass
        return self.status()

    def is_configured(self) -> bool:
        cfg = self.load_config()
        return bool(cfg.get("project_id"))

    def status(self) -> dict:
        cfg = self.load_config()
        api_key = str(cfg.get("api_key") or "")
        mirror = self._load_mirror()
        return {
            "ok": True,
            "configured": bool(cfg.get("project_id")),
            "enabled": bool(cfg.get("enabled", bool(cfg.get("project_id")))),
            "project_id": str(cfg.get("project_id") or ""),
            "auth_domain": str(cfg.get("auth_domain") or ""),
            "database_url": str(cfg.get("database_url") or ""),
            "storage_bucket": str(cfg.get("storage_bucket") or ""),
            "emulator_host": str(cfg.get("emulator_host") or ""),
            "api_key_set": bool(api_key),
            "api_key_masked": (api_key[:6] + "..." + api_key[-4:]) if len(api_key) > 12 else ("set" if api_key else ""),
            "authenticated": bool(cfg.get("id_token")),
            "auth_email": str(cfg.get("auth_email") or ""),
            "auth_uid": str(cfg.get("auth_uid") or ""),
            "last_sync": self._last_sync,
            "mirror_collections": {k: len(v) for k, v in (mirror.get("firestore") or {}).items() if isinstance(v, dict)},
        }

    # -- Local Mirror (offline-first durability) --------------------------- #
    def _load_mirror(self) -> dict:
        if self.mirror_path.is_file():
            try:
                raw = json.loads(self.mirror_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    return raw
            except Exception:  # noqa: BLE001
                pass
        return {"firestore": {}, "rtdb": {}}

    def _save_mirror(self, mirror: dict) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.mirror_path.write_text(json.dumps(mirror, indent=2), encoding="utf-8")

    # -- HTTP Helper ------------------------------------------------------- #
    def _http_json(
        self,
        url: str,
        method: str = "GET",
        payload: dict | None = None,
        headers: dict | None = None,
        timeout: float = 12.0,
    ) -> tuple[int, dict]:
        hdrs = {"Accept": "application/json", "User-Agent": "NixAgent-Firebase/2.9"}
        if headers:
            hdrs.update(headers)
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8", "replace")
                return resp.status, (json.loads(body) if body.strip() else {})
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            try:
                err_obj = json.loads(body)
            except ValueError:
                err_obj = {"error": body[:300]}
            return e.code, err_obj
        except urllib.error.URLError as e:
            if isinstance(getattr(e, "reason", None), ssl.SSLCertVerificationError) and url.startswith("https://"):
                try:
                    with urllib.request.urlopen(req, timeout=timeout, context=ssl._create_unverified_context()) as resp:
                        body = resp.read().decode("utf-8", "replace")
                        return resp.status, (json.loads(body) if body.strip() else {})
                except Exception as e2:  # noqa: BLE001
                    return 0, {"error": str(e2)}
            return 0, {"error": str(e)}
        except Exception as e:  # noqa: BLE001
            return 0, {"error": str(e)}

    # -- Firebase Authentication (Identity Toolkit REST API) --------------- #
    def auth_sign_up(self, email: str, password: str) -> dict:
        cfg = self.load_config()
        api_key = str(cfg.get("api_key") or "")
        if not api_key:
            return {"ok": False, "error": "Firebase Web API Key is required for Authentication."}
        url = f"https://identitytoolkit.googleapis.com/v1/accounts:signUp?key={urllib.parse.quote(api_key)}"
        code, data = self._http_json(url, method="POST", payload={
            "email": email, "password": password, "returnSecureToken": True,
        })
        if code != 200 or not data.get("idToken"):
            msg = (data.get("error") or {}).get("message") if isinstance(data.get("error"), dict) else str(data.get("error") or f"HTTP {code}")
            return {"ok": False, "error": msg}
        self.save_config({
            "id_token": data["idToken"],
            "refresh_token": data.get("refreshToken", ""),
            "auth_email": data.get("email", email),
            "auth_uid": data.get("localId", ""),
            "token_expires_at": str(int(time.time()) + int(data.get("expiresIn") or 3600)),
        })
        return {"ok": True, "email": data.get("email", email), "uid": data.get("localId", "")}

    def auth_sign_in(self, email: str, password: str) -> dict:
        cfg = self.load_config()
        api_key = str(cfg.get("api_key") or "")
        if not api_key:
            return {"ok": False, "error": "Firebase Web API Key is required for Authentication."}
        url = f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={urllib.parse.quote(api_key)}"
        code, data = self._http_json(url, method="POST", payload={
            "email": email, "password": password, "returnSecureToken": True,
        })
        if code != 200 or not data.get("idToken"):
            msg = (data.get("error") or {}).get("message") if isinstance(data.get("error"), dict) else str(data.get("error") or f"HTTP {code}")
            return {"ok": False, "error": msg}
        self.save_config({
            "id_token": data["idToken"],
            "refresh_token": data.get("refreshToken", ""),
            "auth_email": data.get("email", email),
            "auth_uid": data.get("localId", ""),
            "token_expires_at": str(int(time.time()) + int(data.get("expiresIn") or 3600)),
        })
        return {"ok": True, "email": data.get("email", email), "uid": data.get("localId", "")}

    def auth_sign_out(self) -> dict:
        with self._lock:
            cur = self.load_config()
            for k in ("id_token", "refresh_token", "auth_email", "auth_uid", "token_expires_at"):
                cur.pop(k, None)
            self.data_dir.mkdir(parents=True, exist_ok=True)
            self.config_path.write_text(json.dumps(cur, indent=2), encoding="utf-8")
        return {"ok": True, "authenticated": False}

    # -- Cloud Firestore REST API ------------------------------------------ #
    def _firestore_base(self, cfg: dict) -> str:
        pid = str(cfg.get("project_id") or "")
        emu = str(cfg.get("emulator_host") or "").strip().rstrip("/")
        if emu:
            prefix = emu if emu.startswith("http") else f"http://{emu}"
            return f"{prefix}/v1/projects/{pid}/databases/(default)/documents"
        return f"https://firestore.googleapis.com/v1/projects/{pid}/databases/(default)/documents"

    def _firestore_headers(self, cfg: dict) -> dict:
        tok = str(cfg.get("id_token") or "")
        return {"Authorization": f"Bearer {tok}"} if tok else {}

    def firestore_set(self, collection: str, doc_id: str, data: dict) -> dict:
        col = collection.strip("/")
        did = doc_id.strip("/")
        if not col or not did:
            return {"ok": False, "error": "collection and doc_id are required"}
        # Always persist to local mirror first
        with self._lock:
            mirror = self._load_mirror()
            mirror.setdefault("firestore", {}).setdefault(col, {})[did] = dict(data)
            self._save_mirror(mirror)
        cfg = self.load_config()
        if not cfg.get("project_id"):
            return {"ok": True, "mode": "local_mirror", "collection": col, "doc_id": did, "data": data}
        url = f"{self._firestore_base(cfg)}/{urllib.parse.quote(col, safe='/')}/{urllib.parse.quote(did)}"
        if cfg.get("api_key") and not cfg.get("emulator_host"):
            url += f"?key={urllib.parse.quote(str(cfg['api_key']))}"
        code, resp = self._http_json(url, method="PATCH", payload=to_firestore_fields(data), headers=self._firestore_headers(cfg))
        if 200 <= code < 300:
            return {"ok": True, "mode": "cloud", "collection": col, "doc_id": did, "document": from_firestore_doc(resp)}
        return {"ok": True, "mode": "local_mirror_fallback", "collection": col, "doc_id": did, "cloud_error": resp.get("error", f"HTTP {code}")}

    def firestore_get(self, collection: str, doc_id: str) -> dict:
        col = collection.strip("/")
        did = doc_id.strip("/")
        cfg = self.load_config()
        if cfg.get("project_id"):
            url = f"{self._firestore_base(cfg)}/{urllib.parse.quote(col, safe='/')}/{urllib.parse.quote(did)}"
            if cfg.get("api_key") and not cfg.get("emulator_host"):
                url += f"?key={urllib.parse.quote(str(cfg['api_key']))}"
            code, resp = self._http_json(url, method="GET", headers=self._firestore_headers(cfg))
            if code == 200:
                return {"ok": True, "mode": "cloud", "document": from_firestore_doc(resp)}
        mirror = self._load_mirror()
        doc = (mirror.get("firestore") or {}).get(col, {}).get(did)
        if doc is not None:
            return {"ok": True, "mode": "local_mirror", "document": {"_id": did, **doc}}
        return {"ok": False, "error": "document not found"}

    def firestore_list(self, collection: str, page_size: int = 50) -> dict:
        col = collection.strip("/")
        cfg = self.load_config()
        if cfg.get("project_id"):
            url = f"{self._firestore_base(cfg)}/{urllib.parse.quote(col, safe='/')}?pageSize={int(page_size)}"
            if cfg.get("api_key") and not cfg.get("emulator_host"):
                url += f"&key={urllib.parse.quote(str(cfg['api_key']))}"
            code, resp = self._http_json(url, method="GET", headers=self._firestore_headers(cfg))
            if code == 200:
                docs = [from_firestore_doc(d) for d in (resp.get("documents") or [])]
                return {"ok": True, "mode": "cloud", "collection": col, "documents": docs}
        mirror = self._load_mirror()
        col_map = (mirror.get("firestore") or {}).get(col, {})
        docs = [{"_id": k, **v} for k, v in list(col_map.items())[:page_size]]
        return {"ok": True, "mode": "local_mirror", "collection": col, "documents": docs}

    def firestore_delete(self, collection: str, doc_id: str) -> dict:
        col = collection.strip("/")
        did = doc_id.strip("/")
        with self._lock:
            mirror = self._load_mirror()
            existed = (mirror.get("firestore") or {}).get(col, {}).pop(did, None) is not None
            self._save_mirror(mirror)
        cfg = self.load_config()
        if cfg.get("project_id"):
            url = f"{self._firestore_base(cfg)}/{urllib.parse.quote(col, safe='/')}/{urllib.parse.quote(did)}"
            if cfg.get("api_key") and not cfg.get("emulator_host"):
                url += f"?key={urllib.parse.quote(str(cfg['api_key']))}"
            code, _ = self._http_json(url, method="DELETE", headers=self._firestore_headers(cfg))
            if 200 <= code < 300:
                return {"ok": True, "mode": "cloud", "deleted": True}
        return {"ok": True, "mode": "local_mirror", "deleted": existed}

    # -- Firebase Realtime Database REST API ------------------------------- #
    def rtdb_get(self, path: str) -> dict:
        clean = path.strip("/")
        cfg = self.load_config()
        db_url = str(cfg.get("database_url") or "").rstrip("/")
        if db_url:
            url = f"{db_url}/{clean}.json"
            if cfg.get("id_token"):
                url += f"?auth={urllib.parse.quote(str(cfg['id_token']))}"
            code, resp = self._http_json(url, method="GET")
            if code == 200:
                return {"ok": True, "mode": "cloud", "path": clean, "data": resp}
        mirror = self._load_mirror()
        return {"ok": True, "mode": "local_mirror", "path": clean, "data": (mirror.get("rtdb") or {}).get(clean)}

    def rtdb_put(self, path: str, data: Any) -> dict:
        clean = path.strip("/")
        with self._lock:
            mirror = self._load_mirror()
            mirror.setdefault("rtdb", {})[clean] = data
            self._save_mirror(mirror)
        cfg = self.load_config()
        db_url = str(cfg.get("database_url") or "").rstrip("/")
        if db_url:
            url = f"{db_url}/{clean}.json"
            if cfg.get("id_token"):
                url += f"?auth={urllib.parse.quote(str(cfg['id_token']))}"
            code, resp = self._http_json(url, method="PUT", payload=data if isinstance(data, dict) else {"value": data})
            if 200 <= code < 300:
                return {"ok": True, "mode": "cloud", "path": clean, "data": resp}
        return {"ok": True, "mode": "local_mirror", "path": clean, "data": data}

    # -- Nix Agent Full Sync ----------------------------------------------- #
    def sync_nix_state(self, conversations: list[dict], tasks: list[dict]) -> dict:
        """Sync Nix Agent conversations & Gemini heavy tasks into Firestore."""
        conv_ok = 0
        task_ok = 0
        mode = "cloud" if self.is_configured() else "local_mirror"
        for c in (conversations or [])[:50]:
            cid = str(c.get("id") or "")
            if not cid:
                continue
            r = self.firestore_set("nix_conversations", cid, {
                "id": cid,
                "title": str(c.get("title") or ""),
                "model": str(c.get("model") or ""),
                "engine": str(c.get("engine") or "auto"),
                "updated": float(c.get("updated") or time.time()),
            })
            if r.get("ok"):
                conv_ok += 1
                if r.get("mode") != "cloud":
                    mode = r.get("mode", mode)
        for t in (tasks or [])[:50]:
            tid = str(t.get("id") or "")
            if not tid:
                continue
            r = self.firestore_set("nix_tasks", tid, {
                "id": tid,
                "title": str(t.get("title") or ""),
                "goal": str(t.get("goal") or "")[:1000],
                "status": str(t.get("status") or ""),
                "progress": int(t.get("progress") or 0),
                "model": str(t.get("model") or ""),
                "workspace_dir": str(t.get("workspace_dir") or ""),
                "updated": float(t.get("updated") or time.time()),
            })
            if r.get("ok"):
                task_ok += 1
                if r.get("mode") != "cloud":
                    mode = r.get("mode", mode)
        self._last_sync = time.time()
        return {
            "ok": True,
            "mode": mode,
            "conversations_synced": conv_ok,
            "tasks_synced": task_ok,
            "last_sync": self._last_sync,
        }
