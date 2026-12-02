"""Custom provider registry + lightweight backend research for Nix-Agent-2.

The plus button in Settings → Providers opens a two-step flow:
  1. choose connection mode (API key or OAuth/device login)
  2. name the provider — `research()` identifies it, proposes endpoints and
     auth, and `add()` registers it so it appears in the provider list.

Registry is persisted under data/auth/custom_providers.json.
"""
from __future__ import annotations

import json
import re
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILE = ROOT / "data" / "auth" / "custom_providers.json"
FILE.parent.mkdir(parents=True, exist_ok=True)


# Researched provider signatures: id -> (aliases, auth, base_url, models_url, docs)
CATALOG = {
    "openai": (["openai", "gpt", "chatgpt"], "api_key", "https://api.openai.com/v1", "https://api.openai.com/v1/models", "https://platform.openai.com/docs/api-reference"),
    "anthropic": (["anthropic", "claude"], "api_key", "https://api.anthropic.com/v1", "https://api.anthropic.com/v1/models", "https://docs.anthropic.com/en/api"),
    "groq": (["groq"], "api_key", "https://api.groq.com/openai/v1", "https://api.groq.com/openai/v1/models", "https://console.groq.com/docs/api"),
    "openrouter": (["openrouter", "open router"], "api_key", "https://openrouter.ai/api/v1", "https://openrouter.ai/api/v1/models", "https://openrouter.ai/docs/api-reference"),
    "together": (["together", "together ai"], "api_key", "https://api.together.xyz/v1", "https://api.together.xyz/v1/models", "https://docs.together.ai/docs/introduction"),
    "deepseek": (["deepseek"], "api_key", "https://api.deepseek.com/v1", "https://api.deepseek.com/v1/models", "https://api-docs.deepseek.com/"),
    "mistral": (["mistral", "mistral ai"], "api_key", "https://api.mistral.ai/v1", "https://api.mistral.ai/v1/models", "https://docs.mistral.ai/api/"),
    "xai": (["xai", "grok", "x.ai"], "api_key", "https://api.x.ai/v1", "https://api.x.ai/v1/models", "https://docs.x.ai/docs"),
    "ollama": (["ollama", "local llama"], "local", "http://127.0.0.1:11434/v1", "http://127.0.0.1:11434/v1/models", "https://docs.ollama.com/api"),
    "lmstudio": (["lm studio", "lmstudio"], "local", "http://127.0.0.1:1234/v1", "http://127.0.0.1:1234/v1/models", "https://lmstudio.ai/docs/api"),
    "nous-portal": (["nous", "nous portal", "nousportal"], "oauth", "http://127.0.0.1:8645/v1", "http://127.0.0.1:8645/v1/models", "https://portal.nousresearch.com"),
    "antigravity": (["antigravity", "agy", "gemini cli"], "oauth", "", "", "https://antigravity.google.com"),
    "google-gemini": (["gemini api", "google ai studio", "generativelanguage"], "api_key", "https://generativelanguage.googleapis.com/v1beta/openai", "https://generativelanguage.googleapis.com/v1beta/models", "https://aistudio.google.com/app/apikey"),
}


def _load() -> list[dict]:
    try:
        data = json.loads(FILE.read_text(encoding="utf-8")) if FILE.is_file() else []
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save(items: list[dict]) -> None:
    FILE.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")


def list_providers() -> list[dict]:
    return _load()


def research(name: str, mode: str = "api_key") -> dict:
    """Identify a provider by name and propose a concrete integration config."""
    raw = (name or "").strip().lower()
    if not raw:
        return {"ok": False, "error": "Enter a provider name"}
    found = None
    for key, (aliases, auth, base, models, docs) in CATALOG.items():
        if raw == key or raw in aliases or any(a in raw for a in aliases):
            found = (key, auth, base, models, docs)
            break
    if not found:
        key = re.sub(r"[^a-z0-9-]+", "-", raw).strip("-")[:32] or "provider"
        found = (key, mode if mode in ("api_key", "oauth", "local") else "api_key", "", "", "")
        certainty = "unrecognised — using your supplied details"
    else:
        certainty = "matched researched provider signature"
    pid, auth, base, models, docs = found
    result = {
        "ok": True,
        "id": pid,
        "name": (name or "").strip(),
        "mode": mode if mode in ("api_key", "oauth", "local") else "api_key",
        "detected_auth": auth,
        "base_url": base,
        "models_url": models,
        "docs": docs,
        "certainty": certainty,
        "signals": ["openai-compatible /v1/chat/completions", "/v1/models discovery"],
    }
    # Probe a known endpoint when we have one, so the UI reports real evidence.
    if models:
        try:
            req = urllib.request.Request(models, headers={"User-Agent": "nix-agent-2"})
            with urllib.request.urlopen(req, timeout=8) as r:
                data = json.loads(r.read().decode("utf-8", "replace"))
            ids = [m.get("id") for m in (data.get("data") or []) if m.get("id")]
            result["reachable"] = True
            result["sample_models"] = ids[:6]
            result["model_count"] = len(ids)
        except Exception as e:
            result["reachable"] = False
            result["probe_note"] = type(e).__name__
    return result


def add_provider(payload: dict) -> dict:
    items = _load()
    name = str(payload.get("name") or "").strip()
    if not name:
        return {"ok": False, "error": "Name is required"}
    pid = re.sub(r"[^a-z0-9-]+", "-", str(payload.get("id") or name).lower()).strip("-") or "provider"
    if any(p.get("id") == pid for p in items):
        return {"ok": False, "error": "Provider already exists"}
    entry = {
        "id": pid,
        "name": name,
        "mode": str(payload.get("mode") or "api_key"),
        "base_url": str(payload.get("base_url") or "").strip(),
        "models_url": str(payload.get("models_url") or "").strip(),
        "docs": str(payload.get("docs") or "").strip(),
        "api_key_ref": str(payload.get("api_key_ref") or "").strip(),
        "added_at": int(time.time()),
        "enabled": True,
    }
    items.append(entry)
    _save(items)
    return {"ok": True, "provider": entry, "providers": items}


def remove_provider(pid: str) -> dict:
    items = [p for p in _load() if p.get("id") != pid]
    _save(items)
    return {"ok": True, "providers": items}


def custom_models() -> list[dict]:
    """Discover models from every custom provider with a models URL."""
    out = []
    for p in _load():
        url = p.get("models_url")
        if not p.get("enabled") or not url:
            continue
        try:
            headers = {"User-Agent": "nix-agent-2"}
            if p.get("api_key_ref"):
                headers["Authorization"] = "Bearer " + p["api_key_ref"]
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=10) as r:
                data = json.loads(r.read().decode("utf-8", "replace"))
            for m in data.get("data", []):
                if m.get("id"):
                    out.append({
                        "id": f"{p['id']}/{m['id']}",
                        "name": m.get("name") or m["id"],
                        "provider": p["id"],
                        "provider_group": p["id"],
                        "engine": "nix_native",
                        "usable": True,
                    })
        except Exception:
            continue
    return out
