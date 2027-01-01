"""Multi-provider LLM router with per-provider circuit breakers.

Providers: Google Gemini (REST) and any OpenAI-compatible local server.
If nothing is available the router raises LLMUnavailable and agents fall back to
their deterministic offline paths, so the whole system stays functional.
"""
from __future__ import annotations
import json, os, re, sys, threading, time, urllib.error, urllib.request


class LLMUnavailable(Exception):
    """No provider can serve the request (no key, breaker open, ...)."""


class LLMError(Exception):
    """Provider reachable but the call failed."""


class CircuitBreaker:
    def __init__(self, threshold: int = 3, cooldown: float = 30.0):
        self.threshold, self.cooldown = threshold, cooldown
        self.failures, self.opened_at = 0, 0.0
        self._lock = threading.Lock()

    def allow(self) -> bool:
        with self._lock:
            if self.failures < self.threshold:
                return True
            if time.time() - self.opened_at >= self.cooldown:
                self.failures = self.threshold - 1      # half-open: one probe
                return True
            return False

    def ok(self):
        with self._lock:
            self.failures = 0

    def fail(self):
        with self._lock:
            self.failures += 1
            if self.failures >= self.threshold:
                self.opened_at = time.time()


_LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _post(url: str, headers: dict, body: dict, timeout: float, attempts: int = 3) -> dict:
    data = json.dumps(body).encode()
    last: Exception | None = None
    use_direct = url.startswith(("http://127.0.0.1", "http://localhost", "https://127.0.0.1", "https://localhost"))
    opener = _LOCAL_OPENER.open if use_direct else urllib.request.urlopen
    for i in range(attempts):
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **headers})
        try:
            with opener(req, timeout=timeout) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:500]
            last = LLMError(f"HTTP {e.code}: {detail}")
            if e.code not in (408, 429, 500, 502, 503, 504):
                raise last
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last = LLMError(f"network: {e}")
        time.sleep(min(2 ** i, 8))
    raise last or LLMError("unknown")


class GeminiAdapter:
    name = "gemini"

    def __init__(self, cfg: dict):
        self.key = cfg.get("gemini_api_key", "")
        self.models = cfg["gemini_models"]
        self.timeout = cfg["request_timeout_sec"]

    def available(self) -> bool:
        return bool(self.key)

    def generate(self, system: str, prompt: str, *, tier="fast", json_mode=False,
                 temperature=0.7, max_tokens=8192) -> str:
        model = self.models.get(tier, self.models["fast"])
        body = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
        }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if json_mode:
            body["generationConfig"]["responseMimeType"] = "application/json"
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        out = _post(url, {"x-goog-api-key": self.key}, body, self.timeout)
        try:
            parts = out["candidates"][0]["content"]["parts"]
            return "".join(p.get("text", "") for p in parts)
        except (KeyError, IndexError):
            raise LLMError(f"empty/blocked response: {str(out)[:300]}")


class LocalOpenAIAdapter:
    name = "local_openai"

    def __init__(self, cfg: dict):
        c = cfg.get("local_openai", {})
        self.base, self.model, self.key = c.get("base_url", "").rstrip("/"), c.get("model", ""), c.get("api_key", "")
        self.timeout = cfg["request_timeout_sec"]

    def available(self) -> bool:
        return bool(self.base and self.model and os.environ.get("ORION_OFFLINE") != "1")

    def generate(self, system, prompt, *, tier="fast", json_mode=False, temperature=0.7, max_tokens=8192) -> str:
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        body = {"model": self.model, "messages": msgs, "temperature": temperature, "max_tokens": max_tokens}
        hdr = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        out = _post(self.base + "/chat/completions", hdr, body, self.timeout)
        try:
            return out["choices"][0]["message"]["content"]
        except (KeyError, IndexError):
            raise LLMError(f"bad response: {str(out)[:300]}")


class OrionEngineAdapter:
    name = "orion_engine"

    def __init__(self, cfg: dict):
        self.enabled = bool(cfg.get("orion_engine_enabled"))
        self.models = cfg.get("orion_engine_models") or {"smart": "gemini-4-neon-high", "fast": "gemini-4-hydrogen-high"}
        self.timeout = float(cfg.get("request_timeout_sec") or 75)
        self._client = None

    def available(self) -> bool:
        return bool(self.enabled and os.environ.get("ORION_OFFLINE") != "1")

    def _get_client(self):
        if self._client is None:
            meta_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
            if meta_root not in sys.path:
                sys.path.insert(0, meta_root)
            from orion_mcp.client import OrionMCPClient  # type: ignore
            from orion_mcp.config import load_config  # type: ignore
            self._client = OrionMCPClient(load_config())
        return self._client

    def generate(self, system, prompt, *, tier="fast", json_mode=False, temperature=0.7, max_tokens=8192) -> str:
        model = self.models.get(tier, self.models.get("fast", "gemini-4-hydrogen-high"))
        user_txt = prompt + ("\nRespond with ONLY valid JSON." if json_mode else "")
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": user_txt}]
        box: dict = {}

        def _call():
            try:
                resp = self._get_client().chat_completions(messages=msgs, model=model, max_tokens=max_tokens, temperature=temperature)
                box["text"] = ((resp.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            except Exception as exc:
                box["err"] = f"{type(exc).__name__}: {exc}"[:400]

        th = threading.Thread(target=_call, daemon=True)
        th.start()
        th.join(self.timeout)
        if th.is_alive():
            raise LLMError(f"orion_engine timed out after {self.timeout}s")
        if "err" in box:
            raise LLMError(box["err"])
        if not box.get("text"):
            raise LLMError("orion_engine returned empty response")
        return box["text"]


def extract_json(text: str):
    """Parse JSON from model output, tolerating code fences and surrounding prose."""
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.S)
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    for open_c, close_c in (("{", "}"), ("[", "]")):
        s, e = t.find(open_c), t.rfind(close_c)
        if s != -1 and e > s:
            try:
                return json.loads(t[s:e + 1])
            except json.JSONDecodeError:
                continue
    raise ValueError("no JSON found in model output")


class LLMRouter:
    def __init__(self, cfg: dict, adapters: list | None = None):
        cb = cfg["circuit_breaker"]
        if adapters is None:
            table = {"gemini": GeminiAdapter, "local_openai": LocalOpenAIAdapter, "orion_engine": OrionEngineAdapter}
            adapters = [table[n](cfg) for n in cfg["routing_priority"] if n in table]
        self.adapters = adapters
        self.breakers = {a.name: CircuitBreaker(cb["threshold"], cb["cooldown_sec"]) for a in adapters}
        self.calls = {a.name: {"ok": 0, "fail": 0} for a in adapters}

    def available(self) -> bool:
        return any(a.available() and self.breakers[a.name].allow() for a in self.adapters)

    def status(self) -> list[dict]:
        return [{"provider": a.name, "configured": a.available(), "breaker_open": not self.breakers[a.name].allow(),
                 **self.calls[a.name]} for a in self.adapters]

    def generate(self, system: str, prompt: str, **kw) -> str:
        errors = []
        for a in self.adapters:
            br = self.breakers[a.name]
            if not a.available() or not br.allow():
                continue
            try:
                out = a.generate(system, prompt, **kw)
                br.ok(); self.calls[a.name]["ok"] += 1
                return out
            except LLMError as e:
                br.fail(); self.calls[a.name]["fail"] += 1
                errors.append(f"{a.name}: {e}")
        if errors:
            raise LLMError("; ".join(errors))
        raise LLMUnavailable("no LLM provider configured or all circuit breakers open")

    def json(self, system: str, prompt: str, **kw):
        raw = self.generate(system, prompt, json_mode=True, **kw)
        try:
            return extract_json(raw)
        except ValueError:
            fix = prompt + "\n\nYour previous reply was not valid JSON. Reply with ONLY valid JSON."
            return extract_json(self.generate(system, fix, json_mode=True, **kw))
