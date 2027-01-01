"""Live LLM Execution Bridge for Orion ADK Subagents & Gemini Task Agent (ADK 2.0 Parity).

Implements Google Gemini Task Agent capabilities and multi-provider routing:
  1. Persistent Google Agent Models (`PersistentGoogleAgentClient`):
     - Google Gemini 4 Carbon / Neon / Hydrogen / Argon & Gemini 2.5 Pro/Flash
     - Explicit Context Caching (`cachedContent` handles persisted to SQLite/JSON
       for Google's 90% cached-input token discount)
     - Native `thinkingConfig` (`thinkingLevel` / `thinkingBudget`)
     - Native Parallel Function Calling (`functionDeclarations` + concurrent tool runner)
     - Thought Signature (`thoughtSignature`) round-trip preservation
     - Persistent profile/session state across restarts
  2. Nous Portal Models (`NousPortalClient`):
     - OpenAI-compatible Nous Research Portal (`https://inference-api.nousresearch.com/v1`)
     - Supports `Hermes-4-405B`, `Hermes-4-70B`, `Hermes-3-Llama-3.1-405B`,
       `DeepHermes-3-Mistral-24B-Preview` with parallel `tool_calls`
  3. Direct Anthropic Messages API (`claude-sonnet-4-5`, `claude-opus-5-5`)
  4. Local CLI Backends (`orion_cli_engine` / `gemini_cli_brain`)

Set `ORION_ADK_LIVE_LLM=0` to disable live network/CLI calls during offline unit tests.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .base import MODEL_ROUTING
from .telemetry_otel import get_telemetry_exporter

TOOLS_DIR = Path(__file__).resolve().parent.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

# ---------------------------------------------------------------------------
# Model Catalogs: Google Persistent Agent Models & Nous Portal Models
# ---------------------------------------------------------------------------

GOOGLE_PERSISTENT_AGENT_MODELS: Dict[str, Dict[str, Any]] = {
    "gemini-4-carbon": {"api_model": "gemini-4-carbon", "context_window": 1_000_000, "default_thinking": "high", "role": "orchestrator_frontier"},
    "gemini-4-neon": {"api_model": "gemini-4-neon", "context_window": 1_000_000, "default_thinking": "high", "role": "agentic_coding_video"},
    "gemini-4-hydrogen": {"api_model": "gemini-4-hydrogen", "context_window": 1_000_000, "default_thinking": "medium", "role": "fast_automation"},
    "gemini-4-argon": {"api_model": "gemini-4-argon", "context_window": 1_000_000, "default_thinking": "low", "role": "quota_backup"},
    "gemini-2.5-pro": {"api_model": "gemini-2.5-pro", "context_window": 1_000_000, "default_thinking": "high", "role": "production_stable"},
    "gemini-2.5-flash": {"api_model": "gemini-2.5-flash", "context_window": 1_000_000, "default_thinking": "low", "role": "low_latency_router"},
}

NOUS_PORTAL_MODELS: Dict[str, Dict[str, Any]] = {
    "Hermes-4-405B": {"api_model": "Hermes-4-405B", "context_window": 131_072, "role": "frontier_reasoning_fallback"},
    "Hermes-4-70B": {"api_model": "Hermes-4-70B", "context_window": 131_072, "role": "fast_agentic_tool_caller"},
    "Hermes-3-Llama-3.1-405B": {"api_model": "Hermes-3-Llama-3.1-405B", "context_window": 131_072, "role": "long_horizon_planner"},
    "DeepHermes-3-Mistral-24B-Preview": {"api_model": "DeepHermes-3-Mistral-24B-Preview", "context_window": 32_768, "role": "lightweight_thinking"},
}

_THINKING_BUDGET_MAP: Dict[str, int] = {
    "minimal": 0,
    "low": 1024,
    "medium": 4096,
    "high": 12288,
}


@dataclass
class LLMResponse:
    """Structured response envelope returned by `call_adk_llm_structured()`."""

    text: str = ""
    model: str = ""
    backend: str = "none"
    usage: Dict[str, Any] = field(default_factory=dict)
    latency_ms: float = 0.0
    error: str = ""
    thinking_level: str = "medium"
    thought_signature: str = ""
    cached_prefix_hash: str = ""
    cached_content_name: str = ""
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool((self.text or self.tool_calls) and not self.error)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["ok"] = self.ok
        return d


# ---------------------------------------------------------------------------
# Persistent Google Agent Model Profile & Explicit Context Cache Store
# ---------------------------------------------------------------------------

class PersistentGoogleAgentClient:
    """Manages persistent Google agent sessions, explicit `cachedContent` handles,
    `thinkingConfig`, `thoughtSignature` round-trips, and native `functionDeclarations`.
    """

    def __init__(self, state_path: Optional[str | Path] = None) -> None:
        self.api_key = (
            os.environ.get("GOOGLE_PERSISTENT_AGENT_API_KEY")
            or os.environ.get("GEMINI_API_KEY")
            or os.environ.get("GOOGLE_API_KEY")
            or ""
        ).strip()
        self.base_url = os.environ.get(
            "GOOGLE_PERSISTENT_AGENT_BASE_URL",
            "https://generativelanguage.googleapis.com/v1beta",
        ).rstrip("/")
        self.state_path = Path(
            state_path
            or os.environ.get("ORION_PERSISTENT_AGENT_STATE", "")
            or (Path.cwd() / "data" / "adk" / "persistent_google_agents.json")
        )
        self._state: Dict[str, Any] = self._load_state()

    def _load_state(self) -> Dict[str, Any]:
        try:
            if self.state_path.exists():
                data = json.loads(self.state_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
        return {"profiles": {}, "cached_contents": {}, "thought_signatures": {}}

    def _save_state(self) -> None:
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            self.state_path.write_text(json.dumps(self._state, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def register_persistent_agent(
        self,
        agent_id: str,
        model: str = "gemini-4-neon",
        system_instruction: str = "",
        thinking_level: str = "medium",
    ) -> Dict[str, Any]:
        """Persist a Google Agent profile (model, system prefix hash, thinking level)."""
        prefix_hash = hashlib.sha256(system_instruction.encode("utf-8")).hexdigest()[:16] if system_instruction else ""
        profile = {
            "agent_id": agent_id,
            "model": model,
            "thinking_level": thinking_level.lower(),
            "system_prefix_hash": prefix_hash,
            "updated_at": time.time(),
        }
        self._state.setdefault("profiles", {})[agent_id] = profile
        self._save_state()
        return profile

    def get_or_create_explicit_cache(
        self,
        model: str,
        system_instruction: str,
        ttl_seconds: int = 3600,
    ) -> Tuple[str, str]:
        """Return `(cached_content_name, prefix_hash)` for Google's 90% cached-token discount."""
        if not system_instruction:
            return "", ""
        prefix_hash = hashlib.sha256(f"{model}:{system_instruction}".encode("utf-8")).hexdigest()[:16]
        caches = self._state.setdefault("cached_contents", {})
        existing = caches.get(prefix_hash)
        now = time.time()
        if isinstance(existing, dict) and existing.get("name") and float(existing.get("expires_at", 0)) > now + 30:
            return str(existing["name"]), prefix_hash

        # Explicit Vertex/Gemini context caching requires >= ~4k chars to be cost-effective
        if not self.api_key or len(system_instruction) < 2048:
            return "", prefix_hash

        url = f"{self.base_url}/cachedContents?key={self.api_key}"
        payload = {
            "model": f"models/{model}",
            "systemInstruction": {"parts": [{"text": system_instruction}]},
            "ttl": f"{max(300, int(ttl_seconds))}s",
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": self.api_key},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=20.0) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            name = str(data.get("name") or "")
            if name:
                caches[prefix_hash] = {"name": name, "model": model, "expires_at": now + ttl_seconds}
                self._save_state()
                return name, prefix_hash
        except Exception:
            pass
        return "", prefix_hash

    def build_generate_payload(
        self,
        prompt: str,
        *,
        model: str = "gemini-4-neon",
        system_instruction: str = "",
        thinking_level: str = "medium",
        cached_content: str = "",
        function_declarations: Optional[List[Dict[str, Any]]] = None,
        thought_signature: str = "",
    ) -> Dict[str, Any]:
        """Build official Gemini v1beta payload with thinkingConfig, cachedContent & functionDeclarations."""
        level = (thinking_level or "high").lower()
        budget = _THINKING_BUDGET_MAP.get(level, 4096)
        parts: List[Dict[str, Any]] = [{"text": prompt}]
        if thought_signature:
            parts[0]["thoughtSignature"] = thought_signature

        payload: Dict[str, Any] = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "thinkingConfig": {
                    "thinkingBudget": budget,
                    "includeThoughts": False,
                }
            },
        }
        if cached_content:
            payload["cachedContent"] = cached_content
        elif system_instruction:
            payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}

        if function_declarations:
            payload["tools"] = [{"functionDeclarations": function_declarations}]
        return payload

    def generate(
        self,
        prompt: str,
        *,
        model: str = "gemini-4-neon",
        system_instruction: str = "",
        thinking_level: str = "medium",
        function_declarations: Optional[List[Dict[str, Any]]] = None,
        agent_id: str = "default",
        timeout: float = 60.0,
    ) -> LLMResponse:
        """Execute a live Persistent Google Agent call over Gemini REST API v1beta."""
        t0 = time.perf_counter()
        if not self.api_key:
            return LLMResponse(
                model=model,
                backend="google_persistent_agent",
                error="GEMINI_API_KEY / GOOGLE_PERSISTENT_AGENT_API_KEY not set",
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                thinking_level=thinking_level,
            )

        cached_name, prefix_hash = self.get_or_create_explicit_cache(model, system_instruction)
        prev_sig = str(self._state.get("thought_signatures", {}).get(agent_id, ""))
        payload = self.build_generate_payload(
            prompt,
            model=model,
            system_instruction=system_instruction,
            thinking_level=thinking_level,
            cached_content=cached_name,
            function_declarations=function_declarations,
            thought_signature=prev_sig,
        )
        url = f"{self.base_url}/models/{model}:generateContent?key={self.api_key}"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": self.api_key},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            cands = data.get("candidates") or []
            parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
            text_chunks: List[str] = []
            tool_calls: List[Dict[str, Any]] = []
            new_sig = ""
            for part in parts:
                if isinstance(part, dict):
                    if part.get("text"):
                        text_chunks.append(str(part["text"]))
                    if part.get("functionCall"):
                        tool_calls.append(dict(part["functionCall"]))
                    if part.get("thoughtSignature"):
                        new_sig = str(part["thoughtSignature"])
            if new_sig:
                self._state.setdefault("thought_signatures", {})[agent_id] = new_sig
                self._save_state()
            um = data.get("usageMetadata") or {}
            usage = {
                "input_tokens": int(um.get("promptTokenCount") or 0),
                "cached_tokens": int(um.get("cachedContentTokenCount") or 0),
                "output_tokens": int(um.get("candidatesTokenCount") or 0),
                "thought_tokens": int(um.get("thoughtsTokenCount") or 0),
            }
            return LLMResponse(
                text="\n".join(text_chunks).strip(),
                model=model,
                backend="google_persistent_agent",
                usage=usage,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                error="",
                thinking_level=thinking_level,
                thought_signature=new_sig,
                cached_prefix_hash=prefix_hash,
                cached_content_name=cached_name,
                tool_calls=tool_calls,
            )
        except Exception as exc:
            return LLMResponse(
                model=model,
                backend="google_persistent_agent",
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                error=str(exc),
                thinking_level=thinking_level,
                cached_prefix_hash=prefix_hash,
                cached_content_name=cached_name,
            )


# ---------------------------------------------------------------------------
# Nous Portal Client (OpenAI-Compatible Inference API for Hermes / DeepHermes)
# ---------------------------------------------------------------------------

class NousPortalClient:
    """Stdlib OpenAI-compatible client for Nous Research Portal models."""

    def __init__(self) -> None:
        self.api_key = (
            os.environ.get("NOUS_PORTAL_API_KEY")
            or os.environ.get("NOUS_API_KEY")
            or ""
        ).strip()
        self.base_url = os.environ.get(
            "NOUS_PORTAL_BASE_URL",
            "https://inference-api.nousresearch.com/v1",
        ).rstrip("/")

    def build_chat_payload(
        self,
        prompt: str,
        *,
        model: str = "Hermes-4-70B",
        system_instruction: str = "",
        function_declarations: Optional[List[Dict[str, Any]]] = None,
        max_tokens: int = 2048,
        temperature: float = 0.2,
    ) -> Dict[str, Any]:
        messages: List[Dict[str, str]] = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})
        messages.append({"role": "user", "content": prompt})
        payload: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if function_declarations:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": fn.get("name", ""),
                        "description": fn.get("description", ""),
                        "parameters": fn.get("parameters", {"type": "object", "properties": {}}),
                    },
                }
                for fn in function_declarations
            ]
            payload["parallel_tool_calls"] = True
        return payload

    def generate(
        self,
        prompt: str,
        *,
        model: str = "Hermes-4-70B",
        system_instruction: str = "",
        function_declarations: Optional[List[Dict[str, Any]]] = None,
        timeout: float = 60.0,
    ) -> LLMResponse:
        t0 = time.perf_counter()
        if not self.api_key:
            return LLMResponse(
                model=model,
                backend="nous_portal",
                error="NOUS_PORTAL_API_KEY / NOUS_API_KEY not set",
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            )
        payload = self.build_chat_payload(
            prompt,
            model=model,
            system_instruction=system_instruction,
            function_declarations=function_declarations,
        )
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            choices = data.get("choices") or []
            msg = (choices[0].get("message") or {}) if choices else {}
            txt = str(msg.get("content") or "").strip()
            raw_tc = msg.get("tool_calls") or []
            tool_calls: List[Dict[str, Any]] = []
            for tc in raw_tc:
                fn = tc.get("function") or {}
                args_raw = fn.get("arguments", "{}")
                try:
                    args_obj = json.loads(args_raw) if isinstance(args_raw, str) else dict(args_raw)
                except Exception:
                    args_obj = {"raw": args_raw}
                tool_calls.append({"name": fn.get("name", ""), "args": args_obj, "id": tc.get("id", "")})
            u = data.get("usage") or {}
            usage = {
                "input_tokens": int(u.get("prompt_tokens") or 0),
                "cached_tokens": int((u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0),
                "output_tokens": int(u.get("completion_tokens") or 0),
            }
            return LLMResponse(
                text=txt,
                model=model,
                backend="nous_portal",
                usage=usage,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                error="",
                tool_calls=tool_calls,
            )
        except Exception as exc:
            return LLMResponse(
                model=model,
                backend="nous_portal",
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                error=str(exc),
            )


# ---------------------------------------------------------------------------
# Parallel Function Call Dispatcher (Google Task-Agent Multi-Tool Fan-Out)
# ---------------------------------------------------------------------------



class LocalOpenAICompatClient:
    """Zero-latency local GPU LLM client (Ollama 127.0.0.1:11434 or LM Studio 127.0.0.1:1234)."""

    def __init__(self) -> None:
        self.base_url = os.environ.get("ORION_LOCAL_LLM_URL", "http://127.0.0.1:11434/v1").rstrip("/")
        self.default_model = os.environ.get("ORION_LOCAL_LLM_MODEL", "qwen2.5:7b").strip()

    def list_models(self, timeout: float = 1.2) -> List[str]:
        try:
            req = urllib.request.Request(f"{self.base_url}/models", method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            return [str(m.get("id")) for m in (data.get("data") or []) if isinstance(m, dict) and m.get("id")]
        except Exception:
            return []

    def generate(
        self,
        prompt: str,
        *,
        model: Optional[str] = None,
        system_instruction: str = "",
        function_declarations: Optional[List[Dict[str, Any]]] = None,
        timeout: float = 45.0,
    ) -> LLMResponse:
        t0 = time.perf_counter()
        target_model = (model or self.default_model).replace("local:", "").replace("ollama:", "")
        messages: List[Dict[str, str]] = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})
        messages.append({"role": "user", "content": prompt})
        payload: Dict[str, Any] = {"model": target_model, "messages": messages, "temperature": 0.2}
        if function_declarations:
            payload["tools"] = [
                {"type": "function", "function": {"name": f.get("name", ""), "description": f.get("description", ""), "parameters": f.get("parameters", {"type": "object", "properties": {}})}}
                for f in function_declarations
            ]
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": self.api_key},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            msg = ((data.get("choices") or [{}])[0].get("message") or {})
            txt = str(msg.get("content") or "").strip()
            u = data.get("usage") or {}
            return LLMResponse(
                text=txt,
                model=target_model,
                backend="local_llm",
                usage={"input_tokens": int(u.get("prompt_tokens") or 0), "output_tokens": int(u.get("completion_tokens") or 0)},
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                error="",
            )
        except Exception as exc:
            return LLMResponse(model=target_model, backend="local_llm", latency_ms=round((time.perf_counter() - t0) * 1000.0, 2), error=str(exc))


def execute_tool_calls_parallel(
    tool_calls: List[Dict[str, Any]],
    tool_registry: Dict[str, Callable[..., Any]],
    max_workers: int = 6,
) -> List[Dict[str, Any]]:
    """Execute multiple independent tool calls concurrently while preserving deterministic order."""
    if not tool_calls:
        return []

    def _run_one(idx: int, tc: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        name = str(tc.get("name") or "")
        args = tc.get("args") if isinstance(tc.get("args"), dict) else {}
        t0 = time.perf_counter()
        fn = tool_registry.get(name)
        if fn is None:
            return idx, {"name": name, "ok": False, "error": f"Unknown tool: {name}", "latency_ms": 0.0}
        try:
            res = fn(**args)
            return idx, {
                "name": name,
                "ok": True,
                "result": res,
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            }
        except Exception as exc:
            return idx, {
                "name": name,
                "ok": False,
                "error": str(exc),
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            }

    results: List[Optional[Dict[str, Any]]] = [None] * len(tool_calls)
    workers = max(1, min(int(max_workers), len(tool_calls)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = [pool.submit(_run_one, i, tc) for i, tc in enumerate(tool_calls)]
        for fut in as_completed(futs):
            idx, out = fut.result()
            results[idx] = out
    return [r for r in results if r is not None]


# ---------------------------------------------------------------------------
# Model Fallback Resolution & Runtime Readiness
# ---------------------------------------------------------------------------

def resolve_model_fallback_chain(model: str, tier: Optional[str] = None) -> List[str]:
    """Build ordered, deduplicated model chain: primary -> tier fallback -> Google backup -> Nous Portal fallback."""
    chain: List[str] = []

    def _push(m: Optional[str]) -> None:
        if m and m not in chain:
            chain.append(m)

    _push(model)
    resolved_tier = tier
    if not resolved_tier:
        for t_name, cfg in MODEL_ROUTING.items():
            if cfg.get("model") == model:
                resolved_tier = t_name
                break
    if resolved_tier and resolved_tier in MODEL_ROUTING:
        _push(MODEL_ROUTING[resolved_tier].get("fallback"))
    else:
        _push(MODEL_ROUTING["generalist"].get("fallback"))

    # Quota-conserving Google backup (`gemini-4-argon`) + Nous Portal resilience fallback
    _push(MODEL_ROUTING["backup"]["model"])
    # Live OAuth quota-resilient Gemini 2.5 fallbacks when gemini-4-* hits 429
    for _fb in ("gemini-2.5-pro", "gemini-2.5-flash", "gemini-2.5-flash-lite"):
        _push(_fb)
    if os.environ.get("NOUS_PORTAL_API_KEY") or os.environ.get("NOUS_API_KEY"):
        _push("Hermes-4-70B")
    return chain


def adk_brain_status() -> Dict[str, Any]:
    """Return real runtime readiness across Persistent Google Agent, Nous Portal, Orion CLI & Gemini CLI."""
    live_enabled = os.environ.get("ORION_ADK_LIVE_LLM", "1") != "0"
    google_client = PersistentGoogleAgentClient()
    nous_client = NousPortalClient()
    local_client = LocalOpenAICompatClient()
    local_models = local_client.list_models()
    local_llm_info = {"available": bool(local_models), "base_url": local_client.base_url, "models": local_models}

    google_persistent_info = {
        "available": bool(google_client.api_key),
        "authenticated": bool(google_client.api_key),
        "models": list(GOOGLE_PERSISTENT_AGENT_MODELS.keys()),
        "cached_prefixes": len(google_client._state.get("cached_contents", {})),
    }
    nous_portal_info = {
        "available": bool(nous_client.api_key),
        "authenticated": bool(nous_client.api_key),
        "base_url": nous_client.base_url,
        "models": list(NOUS_PORTAL_MODELS.keys()),
    }

    orion_info: Dict[str, Any] = {"available": False, "authenticated": False}
    gemini_info: Dict[str, Any] = {"available": False, "authenticated": False}
    available_models: List[str] = list(GOOGLE_PERSISTENT_AGENT_MODELS.keys())
    if nous_portal_info["authenticated"]:
        available_models.extend(NOUS_PORTAL_MODELS.keys())

    try:
        import orion_cli_engine as orion_cli  # type: ignore

        st = orion_cli.orion_cli_status(live=False)
        orion_info = {
            "available": bool(orion_cli.find_orion_cli_binary()),
            "authenticated": bool(st.get("authenticated") or st.get("status") in ("ok", "ready")),
            "status": st.get("status", "unknown"),
            "models_count": int(st.get("models_count") or 0),
        }
        cli_models = st.get("models") if isinstance(st.get("models"), list) else orion_cli.list_orion_cli_models(force_refresh=False, allow_spawn=False)
        for m in cli_models or []:
            mid = m.get("id") if isinstance(m, dict) else (m if isinstance(m, str) else "")
            if mid and mid not in available_models:
                available_models.append(mid)
    except Exception as exc:
        orion_info["error"] = str(exc)

    try:
        import gemini_cli_brain as gcli  # type: ignore

        gst = gcli.gemini_cli_status()
        gemini_info = {
            "available": bool(gst.get("installed")),
            "authenticated": bool(
                gst.get("authenticated")
                or gst.get("oauth_authenticated")
                or gst.get("ready")
                or gst.get("verified")
            ),
            "account": gst.get("account") or gst.get("account_email") or "",
        }
    except Exception as exc:
        gemini_info["error"] = str(exc)

    if google_persistent_info["authenticated"]:
        active_backend = "google_persistent_agent"
    elif nous_portal_info["authenticated"]:
        active_backend = "nous_portal"
    elif orion_info.get("available") and orion_info.get("authenticated"):
        active_backend = "orion_cli"
    elif gemini_info.get("available") and gemini_info.get("authenticated"):
        active_backend = "gemini_cli"
    else:
        active_backend = "none"

    return {
        "live_enabled": live_enabled,
        "active_backend": active_backend,
        "available_models": available_models,
        "google_persistent_agent": google_persistent_info,
        "local_llm": local_llm_info,
        "nous_portal": nous_portal_info,
        "orion_cli": orion_info,
        "gemini_cli": gemini_info,
    }


def _call_with_supported_kwargs(fn: Any, prompt: str, kwargs: Dict[str, Any]) -> Any:
    try:
        sig = inspect.signature(fn)
        params = sig.parameters
        has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        filtered = kwargs if has_varkw else {k: v for k, v in kwargs.items() if k in params}
    except Exception:
        filtered = kwargs
    return fn(prompt, **filtered)


def _call_anthropic_messages(
    prompt: str,
    model: str,
    system_instruction: str = "",
    timeout: float = 45.0,
) -> tuple[str | None, dict[str, int], str | None]:
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        return None, {}, "ANTHROPIC_API_KEY not set"
    payload: Dict[str, Any] = {
        "model": model,
        "max_tokens": 2048,
        "messages": [{"role": "user", "content": prompt}],
    }
    if system_instruction:
        payload["system"] = system_instruction
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        blocks = data.get("content") or []
        txt = "".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text").strip()
        u = data.get("usage") or {}
        usage = {"input_tokens": int(u.get("input_tokens") or 0), "output_tokens": int(u.get("output_tokens") or 0)}
        return (txt or None), usage, None
    except Exception as exc:
        return None, {}, str(exc)


def call_adk_llm_structured(
    prompt: str,
    model: str = "gemini-4-neon",
    system_instruction: str = "",
    *,
    workspace: Optional[str | Path] = None,
    effort: str = "Medium",
    thinking_level: Optional[str] = None,
    function_declarations: Optional[List[Dict[str, Any]]] = None,
    agent_id: str = "default",
    timeout: float = 90.0,
    live: Optional[bool] = None,
    tier: Optional[str] = None,
    max_retries: int = 1,
    backoff_sec: float = 0.4,
    allow_gemini_cli: bool = True,
) -> LLMResponse:
    """Invoke Persistent Google Agent, Nous Portal, Anthropic, Orion CLI, or Gemini CLI with OTel telemetry."""
    t0 = time.perf_counter()
    resolved_thinking = (thinking_level or effort or "medium").lower()
    use_live = live if live is not None else (os.environ.get("ORION_ADK_LIVE_LLM", "1") != "0")
    telemetry = get_telemetry_exporter()

    with telemetry.span("llm.call_adk_llm_structured", attributes={"llm.model": model, "llm.thinking_level": resolved_thinking}) as sp:
        # Block background daemon threads from calling Gemini unless explicitly opted in
        _allow_bg_gemini = os.environ.get("ORION_ALLOW_BACKGROUND_GEMINI", "0").strip() == "1"
        _tname = ""
        try:
            import threading as _th
            _tname = (_th.current_thread().name or "").lower()
        except Exception:
            _tname = ""
        _is_bg_daemon = any(k in _tname for k in ("scheduler", "researcher", "visual-feed", "auto-update", "heartbeat"))
        if not _allow_bg_gemini and _is_bg_daemon and (model.startswith("gemini-") or not model):
            sp.attributes["llm.provider"] = "blocked_background_gemini"
            return LLMResponse(
                text="",
                model=model,
                backend="blocked_background_gemini",
                usage={},
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                error="Background Gemini calls are disabled by default (open app to use Gemini).",
                thinking_level=resolved_thinking,
            )

        if not use_live:
            sp.attributes["llm.provider"] = "offline"
            return LLMResponse(
                text="",
                model=model,
                backend="offline",
                usage={},
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                error="Live LLM calls disabled (offline mode).",
                thinking_level=resolved_thinking,
            )

        full_prompt = f"{system_instruction}\n\n{prompt}".strip() if system_instruction else prompt
        ws_path = Path(workspace).resolve() if workspace else None
        model_chain = resolve_model_fallback_chain(model, tier=tier)
        retries = max(0, min(int(max_retries), 3))
        errors: List[str] = []

        # 0a. Local-First GPU Inference (Ollama / LM Studio) when ORION_LOCAL_FIRST=1 or local:/ollama: model
        local_client = LocalOpenAICompatClient()
        if os.environ.get("ORION_LOCAL_FIRST", "0") == "1" or model.startswith(("local:", "ollama:")):
            l_models = local_client.list_models(timeout=0.6)
            if l_models:
                pick_m = model if model.startswith(("local:", "ollama:")) else l_models[0]
                l_resp = local_client.generate(prompt=prompt, model=pick_m, system_instruction=system_instruction, function_declarations=function_declarations, timeout=timeout)
                if l_resp.ok:
                    sp.attributes.update({"llm.provider": "local_llm", "llm.model": l_resp.model})
                    return l_resp
                errors.append(f"local_llm[{pick_m}]: {l_resp.error}")

        # 0. Explicit Nous Portal request or Hermes/DeepHermes model
        nous_client = NousPortalClient()
        if nous_client.api_key and any(m in NOUS_PORTAL_MODELS or "hermes" in m.lower() for m in model_chain):
            for cand_model in [m for m in model_chain if m in NOUS_PORTAL_MODELS or "hermes" in m.lower()]:
                n_resp = nous_client.generate(
                    prompt=prompt,
                    model=cand_model,
                    system_instruction=system_instruction,
                    function_declarations=function_declarations,
                    timeout=timeout,
                )
                if n_resp.ok:
                    sp.attributes.update({
                        "llm.provider": "nous_portal",
                        "llm.model": cand_model,
                        "llm.input_tokens": n_resp.usage.get("input_tokens", 0),
                        "llm.cached_tokens": n_resp.usage.get("cached_tokens", 0),
                        "llm.output_tokens": n_resp.usage.get("output_tokens", 0),
                    })
                    return n_resp
                errors.append(f"nous_portal[{cand_model}]: {n_resp.error}")

        # 1. Primary Google Persistent Agent Models (Explicit Context Caching + thinkingConfig + functionDeclarations)
        google_client = PersistentGoogleAgentClient(
            state_path=(ws_path / "data" / "adk" / "persistent_google_agents.json") if ws_path else None
        )
        if google_client.api_key:
            for cand_model in [m for m in model_chain if m.startswith("gemini-")]:
                g_resp = google_client.generate(
                    prompt=prompt,
                    model=cand_model,
                    system_instruction=system_instruction,
                    thinking_level=resolved_thinking,
                    function_declarations=function_declarations,
                    agent_id=agent_id,
                    timeout=timeout,
                )
                if g_resp.ok:
                    sp.attributes.update({
                        "llm.provider": "google_persistent_agent",
                        "llm.model": cand_model,
                        "llm.input_tokens": g_resp.usage.get("input_tokens", 0),
                        "llm.cached_tokens": g_resp.usage.get("cached_tokens", 0),
                        "llm.output_tokens": g_resp.usage.get("output_tokens", 0),
                    })
                    return g_resp
                errors.append(f"google_persistent_agent[{cand_model}]: {g_resp.error}")

        # 2. Direct Anthropic Messages API for claude-* models
        if any(m.startswith("claude-") for m in model_chain) and os.environ.get("ANTHROPIC_API_KEY", "").strip():
            for cand_model in [m for m in model_chain if m.startswith("claude-")]:
                a_txt, a_usage, a_err = _call_anthropic_messages(
                    prompt=prompt, model=cand_model, system_instruction=system_instruction, timeout=timeout
                )
                if a_txt:
                    sp.attributes.update({"llm.provider": "anthropic_api", "llm.model": cand_model})
                    return LLMResponse(
                        text=a_txt, model=cand_model, backend="anthropic_api",
                        usage=a_usage, latency_ms=round((time.perf_counter() - t0) * 1000.0, 2), error="",
                        thinking_level=resolved_thinking,
                    )
                if a_err:
                    errors.append(f"anthropic_api[{cand_model}]: {a_err}")

        # Stop cascading across Gemini backends if quota/429 was already hit
        if any(("429" in e or "quota" in e.lower() or "resource_exhausted" in e.lower()) for e in errors):
            sp.status = "ERROR"
            sp.error = "; ".join(errors[-2:])
            return LLMResponse(
                text="",
                model=model_chain[0] if model_chain else model,
                backend="quota_guard",
                usage={},
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                error=sp.error,
                thinking_level=resolved_thinking,
            )

        # 2b. Explicit `gemini-cli/...` model requested -> route directly to Gemini CLI first
        if allow_gemini_cli and str(model or "").startswith("gemini-cli/"):
            try:
                import gemini_cli_brain as gcli  # type: ignore

                if gcli.find_gemini_cli():
                    stripped_m = str(model).split("gemini-cli/", 1)[1]
                    call_kwargs = {
                        "model": stripped_m,
                        "effort": effort,
                        "system_instruction": system_instruction,
                        "workspace": ws_path,
                        "timeout": timeout,
                    }
                    try:
                        sig = inspect.signature(gcli.complete_with_gemini_cli)
                        prompt_to_send = prompt if "system_instruction" in sig.parameters else full_prompt
                    except Exception:
                        prompt_to_send = full_prompt
                    ok, text, err = _call_with_supported_kwargs(
                        gcli.complete_with_gemini_cli, prompt_to_send, call_kwargs
                    )
                    if ok and text and str(text).strip():
                        sp.attributes.update({"llm.provider": "gemini_cli", "llm.model": model})
                        return LLMResponse(
                            text=str(text).strip(),
                            model=model,
                            backend="gemini_cli",
                            usage={},
                            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                            error="",
                            thinking_level=resolved_thinking,
                        )
                    errors.append(f"gemini_cli[{stripped_m}]: {err or 'empty response'}")
            except Exception as exc:
                errors.append(f"gemini_cli direct: {exc}")

        # 3. Orion CLI Engine (Antigravity / agy persistent OAuth / Windows Credential Manager)
        try:
            import orion_cli_engine as orion_cli  # type: ignore

            _orion_authed = orion_cli.has_cli_oauth_token() or bool(orion_cli.orion_cli_status(live=False).get("authenticated"))
            if orion_cli.find_orion_cli_binary() and _orion_authed:
                for cand_model in model_chain:
                    for attempt in range(retries + 1):
                        try:
                            call_kwargs: Dict[str, Any] = {
                                "model": cand_model,
                                "effort": effort,
                                "system_instruction": system_instruction,
                                "workspace": ws_path,
                                "timeout": timeout,
                            }
                            try:
                                sig = inspect.signature(orion_cli.orion_cli_complete)
                                prompt_to_send = prompt if "system_instruction" in sig.parameters else full_prompt
                            except Exception:
                                prompt_to_send = full_prompt
                            ok, text, usage = _call_with_supported_kwargs(
                                orion_cli.orion_cli_complete, prompt_to_send, call_kwargs
                            )
                            if ok and text and str(text).strip():
                                usage_dict = usage if isinstance(usage, dict) else ({"raw": usage} if usage else {})
                                sp.attributes.update({"llm.provider": "orion_cli", "llm.model": cand_model})
                                return LLMResponse(
                                    text=str(text).strip(),
                                    model=cand_model,
                                    backend="orion_cli",
                                    usage=usage_dict,
                                    latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                                    error="",
                                    thinking_level=resolved_thinking,
                                )
                            errors.append(f"orion_cli[{cand_model}#{attempt + 1}]: empty or non-ok response")
                        except Exception as exc:
                            errors.append(f"orion_cli[{cand_model}#{attempt + 1}]: {exc}")
                        if attempt < retries and backoff_sec > 0:
                            time.sleep(min(backoff_sec * (2 ** attempt), 4.0))
        except Exception as exc:
            errors.append(f"orion_cli import/check: {exc}")

        # 4. Official Google Gemini CLI Brain (when allowed)
        if allow_gemini_cli:
            try:
                import gemini_cli_brain as gcli  # type: ignore

                if gcli.find_gemini_cli():
                    for cand_model in model_chain:
                        for attempt in range(retries + 1):
                            try:
                                call_kwargs = {
                                    "model": cand_model,
                                    "effort": effort,
                                    "system_instruction": system_instruction,
                                    "workspace": ws_path,
                                    "timeout": timeout,
                                }
                                try:
                                    sig = inspect.signature(gcli.complete_with_gemini_cli)
                                    prompt_to_send = prompt if "system_instruction" in sig.parameters else full_prompt
                                except Exception:
                                    prompt_to_send = full_prompt
                                ok, text, err = _call_with_supported_kwargs(
                                    gcli.complete_with_gemini_cli, prompt_to_send, call_kwargs
                                )
                                if ok and text and str(text).strip():
                                    sp.attributes.update({"llm.provider": "gemini_cli", "llm.model": cand_model})
                                    return LLMResponse(
                                        text=str(text).strip(),
                                        model=cand_model,
                                        backend="gemini_cli",
                                        usage={},
                                        latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                                        error="",
                                        thinking_level=resolved_thinking,
                                    )
                                errors.append(f"gemini_cli[{cand_model}#{attempt + 1}]: {err or 'empty response'}")
                                if err and ("429" in str(err) or "exhausted" in str(err).lower() or "quota" in str(err).lower()):
                                    break
                            except Exception as exc:
                                errors.append(f"gemini_cli[{cand_model}#{attempt + 1}]: {exc}")
                                if err and ("429" in str(err) or "exhausted" in str(err).lower() or "quota" in str(err).lower()):
                                    break
                            if attempt < retries and backoff_sec > 0:
                                time.sleep(min(backoff_sec * (2 ** attempt), 4.0))
            except Exception as exc:
                errors.append(f"gemini_cli import/check: {exc}")

        sp.status = "ERROR"
        sp.error = "; ".join(errors[-4:]) if errors else "No authenticated LLM backend available."
        return LLMResponse(
            text="",
            model=model_chain[-1] if model_chain else model,
            backend="none",
            usage={},
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            error=sp.error,
            thinking_level=resolved_thinking,
        )


def call_adk_llm(
    prompt: str,
    model: str = "gemini-4-neon",
    system_instruction: str = "",
    *,
    workspace: Optional[str | Path] = None,
    effort: str = "Medium",
    thinking_level: Optional[str] = None,
    timeout: float = 90.0,
    live: Optional[bool] = None,
    tier: Optional[str] = None,
    max_retries: int = 1,
) -> Optional[str]:
    """Invoke the configured LLM bridge; returns Optional[str] for backward compatibility."""
    resp = call_adk_llm_structured(
        prompt=prompt,
        model=model,
        system_instruction=system_instruction,
        workspace=workspace,
        effort=effort,
        thinking_level=thinking_level,
        timeout=timeout,
        live=live,
        tier=tier,
        max_retries=max_retries,
    )
    return resp.text if resp.ok else None
