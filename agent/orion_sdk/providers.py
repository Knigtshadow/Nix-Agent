"""Model providers for the agent loop. A provider turns (system, neutral messages, tool schemas) into a ModelTurn.

Neutral message shapes (provider-independent, JSON-serialisable so sessions can be saved/resumed):
  {"role":"user","text":str}
  {"role":"assistant","text":str,"tool_calls":[{"id","name","args"}],"raw":<provider-specific or None>}
  {"role":"tool","results":[{"id","name","output":str,"is_error":bool}]}
"""
from __future__ import annotations
import itertools, json, os, sys, threading
from dataclasses import dataclass, field
from typing import Any, Callable

from orion_core.llm import _post, LLMError


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict


@dataclass
class ModelTurn:
    text: str = ""
    tool_calls: list = field(default_factory=list)
    raw: Any = None
    usage: dict = field(default_factory=dict)


class Provider:
    def generate(self, system: str, messages: list[dict], tools: list[dict], **kw) -> ModelTurn:
        raise NotImplementedError


_ids = itertools.count(1)


class GeminiProvider(Provider):
    """Gemini generateContent with native function calling. Raw model parts are echoed back unchanged
    (this preserves thought signatures that newer Gemini models require for multi-step tool use)."""

    def __init__(self, api_key: str, model: str = "gemini-3.6-flash", base_url: str = "https://generativelanguage.googleapis.com/v1beta",
                 timeout: float = 120, temperature: float = 0.4, max_tokens: int = 8192):
        self.key, self.model, self.base, self.timeout = api_key, model, base_url.rstrip("/"), timeout
        self.temperature, self.max_tokens = temperature, max_tokens

    @staticmethod
    def to_contents(messages: list[dict]) -> list[dict]:
        out: list[dict] = []

        def add(role, parts):
            if out and out[-1]["role"] == role:
                out[-1]["parts"].extend(parts)          # Gemini wants alternating roles: merge neighbours
            else:
                out.append({"role": role, "parts": list(parts)})
        for m in messages:
            if m["role"] == "user":
                add("user", [{"text": m["text"]}])
            elif m["role"] == "assistant":
                if m.get("raw"):
                    add("model", m["raw"])
                else:
                    parts = ([{"text": m["text"]}] if m.get("text") else []) + [{"functionCall": {"name": c["name"], "args": c["args"]}} for c in m.get("tool_calls", [])]
                    add("model", parts or [{"text": "(no output)"}])
            elif m["role"] == "tool":
                add("user", [{"functionResponse": {"name": r["name"], "response": {"error" if r["is_error"] else "result": r["output"]}}} for r in m["results"]])
        return out

    def generate(self, system, messages, tools, **kw) -> ModelTurn:
        body = {"contents": self.to_contents(messages),
                "generationConfig": {"temperature": kw.get("temperature", self.temperature), "maxOutputTokens": self.max_tokens}}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if tools:
            body["tools"] = [{"functionDeclarations": [{"name": t["name"], "description": t["description"], "parameters": t["parameters"]} for t in tools]}]
        out = _post(f"{self.base}/models/{self.model}:generateContent", {"x-goog-api-key": self.key}, body, self.timeout)
        try:
            cand = out["candidates"][0]
            parts = cand.get("content", {}).get("parts", [])
        except (KeyError, IndexError):
            raise LLMError(f"empty/blocked response: {str(out)[:300]}")
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        calls = [ToolCall(f"call_{next(_ids)}", p["functionCall"]["name"], dict(p["functionCall"].get("args") or {})) for p in parts if "functionCall" in p]
        u = out.get("usageMetadata", {})
        return ModelTurn(text, calls, raw=parts, usage={"input": u.get("promptTokenCount", 0), "output": u.get("candidatesTokenCount", 0)})


def _gemini_media(self, prompt: str, data: bytes, mime: str, system: str = "") -> str:
    """One-shot multimodal call: the media travels inline (base64) next to the prompt."""
    import base64
    body = {"contents": [{"role": "user", "parts": [{"inlineData": {"mimeType": mime, "data": base64.b64encode(data).decode()}}, {"text": prompt}]}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": self.max_tokens}}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    out = _post(f"{self.base}/models/{self.model}:generateContent", {"x-goog-api-key": self.key}, body, max(self.timeout, 180))
    try:
        return "".join(p.get("text", "") for p in out["candidates"][0]["content"]["parts"] if not p.get("thought"))
    except (KeyError, IndexError):
        raise LLMError(f"empty/blocked response: {str(out)[:300]}")


GeminiProvider.generate_media = _gemini_media


class FallbackProvider(Provider):
    """Try providers in order; a provider that raises is skipped for the rest of this call (the loop reports the final error)."""

    def __init__(self, providers: list):
        self.providers = providers

    def generate(self, system, messages, tools, **kw):
        err = None
        for p in self.providers:
            try:
                return p.generate(system, messages, tools, **kw)
            except Exception as e:
                err = e
        raise err or RuntimeError("no providers")


class ScriptedProvider(Provider):
    """Deterministic provider for tests/demos: replays a script. Items are ModelTurn, dict(text/tool_calls) or callables."""

    def __init__(self, script: list):
        self.script, self.calls = list(script), []

    def generate(self, system, messages, tools, **kw) -> ModelTurn:
        self.calls.append({"system": system, "messages": json.loads(json.dumps(messages)), "tools": [t["name"] for t in tools]})
        if not self.script:
            return ModelTurn("(script exhausted)")
        item = self.script.pop(0)
        if callable(item):
            item = item(system, messages, tools)
        if isinstance(item, ModelTurn):
            return item
        calls = [ToolCall(c.get("id") or f"call_{next(_ids)}", c["name"], c.get("args", {})) for c in item.get("tool_calls", [])]
        return ModelTurn(item.get("text", ""), calls, usage=item.get("usage", {}))


class OrionEngineSDKProvider(Provider):
    """Tool-calling Provider backed by Orion MCP Engine."""

    def __init__(self, model: str = "gemini-4-neon-high", timeout: float = 90.0):
        self.model = model
        self.timeout = float(timeout)
        self._client = None

    def _get_client(self):
        if self._client is None:
            meta_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
            if meta_root not in sys.path:
                sys.path.insert(0, meta_root)
            from orion_mcp.client import OrionMCPClient  # type: ignore
            from orion_mcp.config import load_config  # type: ignore
            self._client = OrionMCPClient(load_config())
        return self._client

    def generate(self, system: str, messages: list[dict], tools: list[dict], **kw) -> ModelTurn:
        oa_msgs: list[dict] = []
        if system:
            oa_msgs.append({"role": "system", "content": system})
        for m in messages:
            role = m.get("role")
            if role == "user":
                oa_msgs.append({"role": "user", "content": m.get("text", "")})
            elif role == "assistant":
                tcs = [
                    {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": json.dumps(c.get("args") or {})}}
                    for c in (m.get("tool_calls") or [])
                ]
                msg_obj: dict = {"role": "assistant", "content": m.get("text") or ""}
                if tcs:
                    msg_obj["tool_calls"] = tcs
                oa_msgs.append(msg_obj)
            elif role == "tool":
                for r in (m.get("results") or []):
                    oa_msgs.append({"role": "tool", "name": r["name"], "tool_call_id": r["id"], "content": str(r.get("output", ""))})
        box: dict = {}

        def _call():
            try:
                resp = self._get_client().chat_completions(messages=oa_msgs, tools=tools or None, model=self.model)
                box["resp"] = resp
            except Exception as exc:
                box["err"] = f"{type(exc).__name__}: {exc}"[:400]

        th = threading.Thread(target=_call, daemon=True)
        th.start()
        th.join(self.timeout)
        if th.is_alive():
            raise LLMError(f"OrionEngineSDKProvider timed out after {self.timeout}s")
        if "err" in box:
            raise LLMError(box["err"])
        resp = box["resp"]
        msg = ((resp.get("choices") or [{}])[0].get("message") or {})
        calls = []
        for tc in (msg.get("tool_calls") or []):
            fn = tc.get("function") or {}
            raw_args = fn.get("arguments")
            if isinstance(raw_args, str):
                try:
                    parsed = json.loads(raw_args) if raw_args.strip() else {}
                except json.JSONDecodeError:
                    parsed = {}
            elif isinstance(raw_args, dict):
                parsed = raw_args
            else:
                parsed = {}
            calls.append(ToolCall(tc.get("id") or f"call_{next(_ids)}", fn.get("name", ""), parsed))
        u = resp.get("usage") or {}
        return ModelTurn(
            text=msg.get("content") or "",
            tool_calls=calls,
            usage={"input": u.get("prompt_tokens", 0), "output": u.get("completion_tokens", 0)},
        )
