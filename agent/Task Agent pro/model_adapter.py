"""Multi-Provider Model Adapter & Auto-Router for Task Agent pro v3.0 (stdlib only).

Automatically discovers and wires:
1. Google Gemini API (`GEMINI_API_KEY` / `GOOGLE_API_KEY`)
2. Google Gemini Account CLI (`gemini` CLI installed on PC)
3. Nous Portal / Hermes Local Proxy (`http://127.0.0.1:8645/v1` — live on Katana271)
   and Direct Nous Portal (`https://inference-api.nousresearch.com/v1`)
4. Local OpenAI-Compatible Engines (Ollama `:11434/v1`, LM Studio `:1234/v1`)
5. Offline Deterministic Fallback (`OfflineNoModelAdapter`) — guarantees 100%
   offline operation even when disconnected or unauthenticated.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import shutil
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

_WIN_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


@dataclass
class ModelResponse:
    ok: bool
    text: str = ""
    structured: Optional[Dict[str, Any]] = None
    provider: str = "none"
    model: str = "offline_deterministic"
    error: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)


class BaseModelAdapter:
    name: str = "base"
    wired: bool = False

    def probe(self) -> Dict[str, Any]:
        return {"provider": self.name, "available": False, "models": [], "detail": "base"}

    def status(self) -> Dict[str, Any]:
        info = self.probe()
        return {"adapter": self.name, "wired": bool(info.get("available")), **info}

    def generate(self, prompt: str, *, system: str = "", model: Optional[str] = None, timeout: float = 35.0) -> ModelResponse:
        raise NotImplementedError


class OfflineNoModelAdapter(BaseModelAdapter):
    """Zero-network deterministic fallback adapter."""

    name = "offline_deterministic"
    wired = False

    def probe(self) -> Dict[str, Any]:
        return {
            "provider": self.name,
            "available": True,
            "wired": False,
            "models": ["offline-deterministic-dag"],
            "detail": "100% offline deterministic engine (always available)",
        }

    def generate(self, prompt: str, *, system: str = "", model: Optional[str] = None, timeout: float = 35.0) -> ModelResponse:
        return ModelResponse(
            ok=False,
            text="",
            provider=self.name,
            model="offline_deterministic",
            error="offline_deterministic_mode",
        )


class GoogleGeminiAPIAdapter(BaseModelAdapter):
    """Direct Google Gemini REST API adapter (uses GEMINI_API_KEY / GOOGLE_API_KEY)."""

    name = "google_gemini_api"

    def __init__(self, models: Optional[List[str]] = None) -> None:
        self.api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""
        self.models = models or ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-4-hydrogen", "gemini-4-neon"]
        self.wired = bool(self.api_key)

    def probe(self) -> Dict[str, Any]:
        return {
            "provider": self.name,
            "available": bool(self.api_key),
            "models": self.models if self.api_key else [],
            "detail": "API key detected" if self.api_key else "GEMINI_API_KEY / GOOGLE_API_KEY not set",
        }

    def generate(self, prompt: str, *, system: str = "", model: Optional[str] = None, timeout: float = 35.0) -> ModelResponse:
        if not self.api_key:
            return ModelResponse(ok=False, provider=self.name, error="No Google Gemini API key set")
        mdl = model or self.models[0]
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent"
        payload: Dict[str, Any] = {"contents": [{"parts": [{"text": prompt}]}]}
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": self.api_key},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
            cands = data.get("candidates") or []
            text = ""
            if cands:
                parts = (cands[0].get("content") or {}).get("parts") or []
                text = "\n".join(str(p.get("text") or "") for p in parts).strip()
            return ModelResponse(ok=bool(text), text=text, provider=self.name, model=mdl)
        except Exception as exc:
            _k = getattr(self, "api_key", "")
            err_msg = str(exc).replace(_k, "***") if _k else str(exc)
            return ModelResponse(ok=False, provider=self.name, model=mdl, error=err_msg[:240])


class GoogleGeminiCLIAdapter(BaseModelAdapter):
    """Local Google Account Gemini CLI adapter (`gemini` binary) with safe tree-kill timeout."""

    name = "google_gemini_cli"

    def __init__(self, models: Optional[List[str]] = None) -> None:
        self.bin_path = shutil.which("gemini") or ""
        self.models = models or ["gemini-2.5-pro", "gemini-2.5-flash"]
        self._has_oauth = self._check_oauth_creds()
        self.wired = bool(self.bin_path and self._has_oauth)

    @staticmethod
    def _check_oauth_creds() -> bool:
        from pathlib import Path as _P
        if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
            return True
        for base in (_P.home(), _P(r"C:\Users\amr22")):
            for rel in (".gemini/oauth_creds.json", ".gemini/google_accounts.json", ".config/gemini/oauth_creds.json"):
                if (base / rel).is_file():
                    return True
        return False

    def probe(self) -> Dict[str, Any]:
        self._has_oauth = self._check_oauth_creds()
        if not self.bin_path:
            return {"provider": self.name, "available": False, "authenticated": False, "models": [], "detail": "gemini CLI not found on PATH"}
        if not self._has_oauth:
            return {
                "provider": self.name,
                "available": False,
                "authenticated": False,
                "binary": self.bin_path,
                "models": self.models,
                "detail": "gemini CLI installed, but Google OAuth sign-in required (run `gemini` once to sign in)",
            }
        return {
            "provider": self.name,
            "available": True,
            "authenticated": True,
            "binary": self.bin_path,
            "models": self.models,
            "detail": f"gemini CLI authenticated ({self.bin_path})",
        }

    def generate(self, prompt: str, *, system: str = "", model: Optional[str] = None, timeout: float = 25.0) -> ModelResponse:
        if not self.bin_path:
            return ModelResponse(ok=False, provider=self.name, error="gemini CLI not installed")
        if not self._check_oauth_creds():
            return ModelResponse(ok=False, provider=self.name, error="gemini CLI sign-in required")
        full_prompt = f"{system}\n\n{prompt}".strip() if system else prompt
        cmd = [self.bin_path, "-p", full_prompt, "--output-format", "text"]
        if model:
            cmd.extend(["-m", model])
        kw: Dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
        }
        if os.name == "nt":
            kw["creationflags"] = _WIN_NO_WINDOW
        else:
            kw["start_new_session"] = True
        proc = None
        try:
            proc = subprocess.Popen(cmd, **kw)
            out, err = proc.communicate(timeout=timeout)
            out = (out or "").strip()
            if proc.returncode == 0 and out:
                return ModelResponse(ok=True, text=out, provider=self.name, model=model or "gemini-cli-default")
            return ModelResponse(ok=False, provider=self.name, error=(err or out or f"exit {proc.returncode}")[:240])
        except subprocess.TimeoutExpired:
            if proc and proc.pid:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=_WIN_NO_WINDOW)
                else:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                try:
                    proc.communicate(timeout=2)
                except Exception:
                    try:
                        proc.kill()
                        proc.wait(timeout=2)
                    except Exception:
                        pass
            return ModelResponse(ok=False, provider=self.name, error=f"gemini CLI timed out after {timeout}s (tree-killed)")
        except Exception as exc:
            return ModelResponse(ok=False, provider=self.name, error=str(exc)[:240])


class NousPortalHermesAdapter(BaseModelAdapter):
    """Nous Portal / Hermes local proxy (:8645/v1) & direct API adapter."""

    name = "nous_portal_hermes"

    def __init__(
        self,
        local_base_url: str = "http://127.0.0.1:8645/v1",
        direct_base_url: str = "https://inference-api.nousresearch.com/v1",
        preferred_models: Optional[List[str]] = None,
    ) -> None:
        self.local_base_url = local_base_url.rstrip("/")
        self.direct_base_url = direct_base_url.rstrip("/")
        self.api_key = os.environ.get("NOUS_API_KEY") or os.environ.get("HERMES_API_KEY") or "hermes-local"
        self.preferred_models = preferred_models or [
            "Hermes-4-70B",
            "Hermes-4-405B",
            "DeepHermes-3-Mistral-24B-Preview",
            "Hermes-3-Llama-3.1-405B",
        ]
        self._cached_models: List[str] = []
        self._active_base_url: str = self.local_base_url

    def _fetch_models(self, base_url: str, timeout: float = 2.5) -> List[str]:
        req = urllib.request.Request(
            f"{base_url}/models",
            headers={"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        items = (data.get("data") or []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        out: List[str] = []
        for it in items:
            if isinstance(it, dict) and it.get("id"):
                out.append(str(it["id"]))
        return out

    def _pick_best_model(self, models: List[str]) -> str:
        if not models:
            return self.preferred_models[0]
        _skip = (":batch", "-batch", "/batch", "embed", "whisper", "tts", "audio", "rerank", "moderation", "dall-e")
        usable = [m for m in models if not any(tok in m.lower() for tok in _skip)]
        pool = usable or models
        for pref in self.preferred_models:
            for m in pool:
                if pref.lower() in m.lower():
                    return m
        for kw in ("nousresearch/", "hermes", ":free", "gemini", "qwen", "llama", "deepseek"):
            for m in pool:
                if kw in m.lower():
                    return m
        return pool[0]

    def probe(self) -> Dict[str, Any]:
        candidates = [(self.local_base_url, "local Nous/Hermes proxy")]
        if self.direct_base_url and self.api_key and self.api_key != "hermes-local":
            candidates.append((self.direct_base_url, "direct Nous Portal API"))
        last_err = ""
        for base_url, label in candidates:
            try:
                models = self._fetch_models(base_url, timeout=2.5)
                if models:
                    self._cached_models = models
                    self._active_base_url = base_url
                    self.wired = True
                    best = self._pick_best_model(models)
                    return {
                        "provider": self.name,
                        "available": True,
                        "base_url": base_url,
                        "models_count": len(models),
                        "selected_model": best,
                        "models": models[:25],
                        "detail": f"Connected via {label} ({len(models)} models, selected={best})",
                    }
                last_err = f"{label} returned 0 models"
            except Exception as exc:
                last_err = f"{label} unreachable: {str(exc)[:120]}"
        self._cached_models = []
        self.wired = False
        return {
            "provider": self.name,
            "available": False,
            "base_url": self.local_base_url,
            "models_count": 0,
            "selected_model": None,
            "models": [],
            "detail": last_err or "Nous/Hermes proxy unavailable",
        }

    def generate(self, prompt: str, *, system: str = "", model: Optional[str] = None, timeout: float = 40.0) -> ModelResponse:
        if not self._cached_models:
            self.probe()
        if not self._cached_models:
            return ModelResponse(ok=False, provider=self.name, error="Nous/Hermes proxy not available")
        mdl = model or self._pick_best_model(self._cached_models)
        messages: List[Dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        payload = {"model": mdl, "messages": messages, "temperature": 0.2, "max_tokens": 1800}
        req = urllib.request.Request(
            f"{self._active_base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
            choices = data.get("choices") or []
            text = ""
            if choices:
                msg = choices[0].get("message") or {}
                text = str(msg.get("content") or "").strip()
            return ModelResponse(ok=bool(text), text=text, provider=self.name, model=mdl)
        except Exception as exc:
            _k = getattr(self, "api_key", "")
            err_msg = str(exc).replace(_k, "***") if _k else str(exc)
            return ModelResponse(ok=False, provider=self.name, model=mdl, error=err_msg[:240])


class LocalOpenAIAdapter(BaseModelAdapter):
    """Detects local Ollama (:11434/v1) or LM Studio (:1234/v1) if running."""

    name = "local_openai"

    def __init__(self) -> None:
        self.endpoints = ["http://127.0.0.1:11434/v1", "http://127.0.0.1:1234/v1"]
        self._active_url = ""
        self._models: List[str] = []

    def probe(self) -> Dict[str, Any]:
        for ep in self.endpoints:
            try:
                with urllib.request.urlopen(f"{ep}/models", timeout=1.5) as resp:
                    data = json.loads(resp.read().decode("utf-8", "replace"))
                items = data.get("data") or []
                models = [str(x.get("id")) for x in items if isinstance(x, dict) and x.get("id")]
                if models:
                    self._active_url = ep
                    self._models = models
                    self.wired = True
                    return {"provider": self.name, "available": True, "base_url": ep, "models": models[:15], "detail": f"Connected to {ep}"}
            except Exception:
                continue
        self._active_url = ""
        self._models = []
        self.wired = False
        return {"provider": self.name, "available": False, "models": [], "detail": "No local Ollama/LM Studio server running"}

    def generate(self, prompt: str, *, system: str = "", model: Optional[str] = None, timeout: float = 40.0) -> ModelResponse:
        if not self._active_url:
            self.probe()
        if not self._active_url or not self._models:
            return ModelResponse(ok=False, provider=self.name, error="No local OpenAI server")
        mdl = model or self._models[0]
        messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        req = urllib.request.Request(
            f"{self._active_url}/chat/completions",
            data=json.dumps({"model": mdl, "messages": messages, "temperature": 0.2}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
            text = str(((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
            return ModelResponse(ok=bool(text), text=text, provider=self.name, model=mdl)
        except Exception as exc:
            _k = getattr(self, "api_key", "")
            err_msg = str(exc).replace(_k, "***") if _k else str(exc)
            return ModelResponse(ok=False, provider=self.name, model=mdl, error=err_msg[:240])


class ModelRegistry:
    """Auto-discovers Google Gemini + Nous Portal + Local OpenAI with seamless offline fallback."""

    def __init__(self, adapter: Optional[BaseModelAdapter] = None, config: Optional[Dict[str, Any]] = None) -> None:
        self.config = config or {}
        self.offline_fallback = OfflineNoModelAdapter()
        self.providers: List[BaseModelAdapter] = [
            GoogleGeminiAPIAdapter(self.config.get("google_gemini_models")),
            GoogleGeminiCLIAdapter(self.config.get("google_gemini_models")),
            NousPortalHermesAdapter(
                local_base_url=str(self.config.get("nous_portal_base_url") or "http://127.0.0.1:8645/v1"),
                direct_base_url=str(self.config.get("nous_portal_direct_url") or "https://inference-api.nousresearch.com/v1"),
                preferred_models=self.config.get("nous_preferred_models"),
            ),
            LocalOpenAIAdapter(),
        ]
        prio = self.config.get("model_routing_priority")
        if isinstance(prio, list) and prio:
            rank = {str(name): idx for idx, name in enumerate(prio)}
            self.providers.sort(key=lambda pr: rank.get(pr.name, len(rank)))
        self._manual_adapter: Optional[BaseModelAdapter] = adapter
        self._probe_lock = threading.Lock()
        self._probe_cache: Optional[Dict[str, Any]] = None
        self._probe_cache_ts: float = 0.0
        self._probe_ttl: float = float(self.config.get("probe_cache_ttl", 5.0))
        self.circuit_breaker_threshold: int = max(1, int(self.config.get("circuit_breaker_threshold", 3)))
        self.circuit_breaker_cooldown_sec: float = max(0.0, float(self.config.get("circuit_breaker_cooldown_sec", 30.0)))
        self._provider_stats: Dict[str, Dict[str, Any]] = {
            p.name: self._empty_provider_stat() for p in self.providers
        }

    @staticmethod
    def _empty_provider_stat() -> Dict[str, Any]:
        return {
            "calls": 0, "successes": 0, "failures": 0, "consecutive_failures": 0,
            "avg_latency_ms": 0.0, "cooldown_until": 0.0, "_total_latency_ms": 0.0,
        }

    def _ensure_stat_locked(self, provider_name: str) -> Dict[str, Any]:
        st = self._provider_stats.get(provider_name)
        if st is None:
            st = self._empty_provider_stat()
            self._provider_stats[provider_name] = st
        return st

    def _is_provider_in_cooldown(self, provider_name: str) -> bool:
        now = time.monotonic()
        with self._probe_lock:
            st = self._ensure_stat_locked(provider_name)
            cooldown_until = float(st["cooldown_until"])
            if cooldown_until > 0.0:
                if now < cooldown_until:
                    return True
                st["cooldown_until"] = 0.0
                st["consecutive_failures"] = 0
            return False

    def _record_provider_call(self, provider_name: str, *, ok: bool, latency_ms: float) -> None:
        now = time.monotonic()
        with self._probe_lock:
            st = self._ensure_stat_locked(provider_name)
            st["calls"] += 1
            st["_total_latency_ms"] += max(0.0, float(latency_ms))
            st["avg_latency_ms"] = round(st["_total_latency_ms"] / st["calls"], 2)
            if ok:
                st["successes"] += 1
                st["consecutive_failures"] = 0
                st["cooldown_until"] = 0.0
            else:
                st["failures"] += 1
                st["consecutive_failures"] += 1
                if st["consecutive_failures"] >= self.circuit_breaker_threshold and self.circuit_breaker_cooldown_sec > 0.0:
                    st["cooldown_until"] = now + self.circuit_breaker_cooldown_sec

    def provider_stats(self) -> Dict[str, Dict[str, Any]]:
        """Return a clean telemetry snapshot of all providers under _probe_lock."""
        now = time.monotonic()
        with self._probe_lock:
            for p in self.providers:
                self._ensure_stat_locked(p.name)
            if self._manual_adapter is not None:
                self._ensure_stat_locked(self._manual_adapter.name)
            out: Dict[str, Dict[str, Any]] = {}
            for name, st in self._provider_stats.items():
                cooldown_until = float(st["cooldown_until"])
                if cooldown_until > 0.0 and now >= cooldown_until:
                    st["cooldown_until"] = 0.0
                    st["consecutive_failures"] = 0
                    cooldown_until = 0.0
                in_cooldown = cooldown_until > 0.0 and now < cooldown_until
                out[name] = {
                    "calls": int(st["calls"]),
                    "successes": int(st["successes"]),
                    "failures": int(st["failures"]),
                    "consecutive_failures": int(st["consecutive_failures"]),
                    "avg_latency_ms": float(st["avg_latency_ms"]),
                    "cooldown_until": round(cooldown_until, 3) if in_cooldown else 0.0,
                    "in_cooldown": in_cooldown,
                    "cooldown_remaining_sec": round(max(0.0, cooldown_until - now), 2) if in_cooldown else 0.0,
                }
            return out

    def attach(self, adapter: BaseModelAdapter) -> None:
        with self._probe_lock:
            self._manual_adapter = adapter
            self._probe_cache = None

    def detach(self) -> None:
        with self._probe_lock:
            self._manual_adapter = None
            self._probe_cache = None

    @staticmethod
    def _safe_probe(provider: BaseModelAdapter) -> Dict[str, Any]:
        try:
            return provider.probe()
        except Exception as exc:
            return {"provider": provider.name, "available": False, "models": [], "detail": f"probe error: {str(exc)[:120]}"}

    def probe_all(self, *, force: bool = False) -> Dict[str, Any]:
        with self._probe_lock:
            if self._manual_adapter is not None:
                info = self._safe_probe(self._manual_adapter)
                return {
                    "wired": bool(info.get("available")) and self._manual_adapter.name != "offline_deterministic",
                    "active_provider": self._manual_adapter.name,
                    "providers": [info, self.offline_fallback.probe()],
                }
            now = time.monotonic()
            if not force and self._probe_cache is not None and (now - self._probe_cache_ts) < self._probe_ttl:
                return dict(self._probe_cache)
            if len(self.providers) > 1:
                with concurrent.futures.ThreadPoolExecutor(max_workers=len(self.providers)) as pool:
                    probed = list(pool.map(self._safe_probe, self.providers))
            else:
                probed = [self._safe_probe(p) for p in self.providers]
            active = next((p["provider"] for p in probed if p.get("available")), "offline_deterministic")
            result = {
                "wired": active != "offline_deterministic",
                "active_provider": active,
                "providers": probed + [self.offline_fallback.probe()],
            }
            self._probe_cache = result
            self._probe_cache_ts = time.monotonic()
            return dict(result)

    @property
    def is_wired(self) -> bool:
        return bool(self.probe_all().get("wired"))

    def status(self) -> Dict[str, Any]:
        info = self.probe_all()
        return {
            "adapter": info["active_provider"],
            "wired": info["wired"],
            "offline_fallback": True,
            "providers": [
                {
                    "provider": p.get("provider"),
                    "available": p.get("available"),
                    "selected_model": p.get("selected_model") or ((p.get("models") or [None])[0]),
                    "models_count": p.get("models_count", len(p.get("models") or [])),
                    "detail": p.get("detail", ""),
                }
                for p in info["providers"]
            ],
            "provider_stats": self.provider_stats(),
        }

    def generate(self, prompt: str, *, system: str = "", prefer_provider: Optional[str] = None, timeout: float = 35.0) -> ModelResponse:
        with self._probe_lock:
            manual = self._manual_adapter
        if manual is not None:
            t0 = time.monotonic()
            try:
                resp = manual.generate(prompt, system=system, timeout=timeout)
                self._record_provider_call(manual.name, ok=bool(resp.ok and resp.text), latency_ms=(time.monotonic() - t0) * 1000.0)
                return resp
            except Exception as exc:
                self._record_provider_call(manual.name, ok=False, latency_ms=(time.monotonic() - t0) * 1000.0)
                return ModelResponse(ok=False, provider=manual.name, error=str(exc)[:240])

        ordered = list(self.providers)
        if prefer_provider:
            ordered.sort(key=lambda p: 0 if p.name == prefer_provider else 1)

        errors: List[str] = []
        for p in ordered:
            if self._is_provider_in_cooldown(p.name):
                errors.append(f"{p.name}: circuit_breaker_cooldown")
                continue
            info = self._safe_probe(p)
            if not info.get("available"):
                continue
            t0 = time.monotonic()
            try:
                resp = p.generate(prompt, system=system, timeout=timeout)
            except Exception as exc:
                self._record_provider_call(p.name, ok=False, latency_ms=(time.monotonic() - t0) * 1000.0)
                errors.append(f"{p.name}: {str(exc)[:240]}")
                continue
            latency_ms = (time.monotonic() - t0) * 1000.0
            if resp.ok and resp.text:
                self._record_provider_call(p.name, ok=True, latency_ms=latency_ms)
                return resp
            self._record_provider_call(p.name, ok=False, latency_ms=latency_ms)
            errors.append(f"{p.name}: {resp.error or 'empty_response'}")
        return ModelResponse(ok=False, provider="offline_deterministic", error="; ".join(errors) or "no_live_provider")
