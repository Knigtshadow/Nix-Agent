"""Anthropic Messages <-> OpenAI Chat Completions bridge.

The local Nous/Hermes proxy (127.0.0.1:8645) speaks OpenAI chat completions.
This bridge exposes the Anthropic Messages API shape on 127.0.0.1:8646 so the
Claude Agent SDK / Claude Code CLI can use it as their model endpoint.
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agent"))
import gemini_model_auth  # noqa: E402  (model-only Google sign-in)

LOG_PATH = os.environ.get("BRIDGE_LOG", r"C:/Users/amr22/bridge.log")


def log(msg: str) -> None:
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(msg + "\n")
    except Exception:
        pass

UPSTREAM = os.environ.get("BRIDGE_UPSTREAM", "http://127.0.0.1:8645").rstrip("/")
PORT = int(os.environ.get("BRIDGE_PORT", "8646"))
OPENAI_KEY = os.environ.get("BRIDGE_OPENAI_KEY", "")
LOCAL_PREFIX = "local:"  # a model that llama.cpp runs on this computer

import time as _time

_FREE_MODEL_CACHE: dict = {"model": "upstage/solar-mini-4-5:free", "at": 0.0}
_FREE_MODEL_TTL = 300.0


def _discover_free_model(force: bool = False) -> str:
    """Dynamically pick the current live :free model from the Nous Proxy (with 5m cache)."""
    now_ts = _time.time()
    if not force and now_ts - _FREE_MODEL_CACHE["at"] < _FREE_MODEL_TTL and _FREE_MODEL_CACHE["model"]:
        return _FREE_MODEL_CACHE["model"]
    fallback = _FREE_MODEL_CACHE["model"] or "upstage/solar-mini-4-5:free"
    try:
        req = Request(f"{UPSTREAM}/v1/models", method="GET")
        with urlopen(req, timeout=2.0) as r:
            data = json.loads(r.read().decode("utf-8", errors="replace")).get("data") or []
        for item in data:
            if not isinstance(item, dict):
                continue
            mid = str(item.get("id") or "").strip()
            if not mid or ":batch" in mid.lower():
                continue
            pr = item.get("pricing") or {}
            is_free = (
                ":free" in mid.lower()
                or (
                    str(pr.get("prompt", "")).strip() in ("0", "0.0", "0.0000000000")
                    and str(pr.get("completion", "")).strip() in ("0", "0.0", "0.0000000000")
                )
            )
            if is_free:
                _FREE_MODEL_CACHE["model"] = mid
                _FREE_MODEL_CACHE["at"] = now_ts
                return mid
    except Exception:
        pass
    _FREE_MODEL_CACHE["at"] = now_ts
    return fallback


MODEL_ALIASES = {
    "sonnet": "",
    "opus": "",
    "haiku": "",
    "default": "",
    "sonnet-4": "",
    "sonnet-4-5": "",
    "opus-4": "",
    "claude-sonnet-4-5": "",
    "claude-opus-4": "",
}


def _map_model(name: str, force_refresh: bool = False) -> str:
    n = (name or "").strip()
    key = n.lower()
    if not n or key in MODEL_ALIASES or key.startswith("claude-"):
        return _discover_free_model(force=force_refresh)
    return n


def _text_content(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for b in content:
            if isinstance(b, dict) and b.get("type") == "text":
                parts.append(b.get("text", ""))
        return "".join(parts)
    return ""


def _image_part(block: dict) -> dict | None:
    source = block.get("source") or {}
    if source.get("type") == "base64" and source.get("data"):
        url = f"data:{source.get('media_type') or 'image/png'};base64,{source['data']}"
    else:
        url = source.get("url")
    return {"type": "image_url", "image_url": {"url": url}} if url else None


def _without_images(messages: list[dict]) -> list[dict] | None:
    """The same conversation with a note in place of each picture; None when there were none."""
    out, found = [], False
    for m in messages:
        content = m.get("content")
        if isinstance(content, list):
            text = "\n".join(p.get("text", "") for p in content if p.get("type") == "text")
            if any(p.get("type") == "image_url" for p in content):
                found = True
                text += "\n[A picture was left out: this model cannot see images. Use the measured data instead, and say so.]"
            m = {**m, "content": text}
        out.append(m)
    return out if found else None


def _to_openai_messages(messages) -> list[dict]:
    out: list[dict] = []
    for m in messages or []:
        role = m.get("role", "user")
        content = m.get("content")
        if role == "system":
            out.append({"role": "system", "content": _text_content(content)})
            continue
        if isinstance(content, str):
            out.append({"role": role, "content": content})
            continue
        if isinstance(content, list):
            text_parts = []
            tool_calls = []
            tool_results = []
            images = []
            for b in content:
                if not isinstance(b, dict):
                    continue
                t = b.get("type")
                if t == "text":
                    text_parts.append(b.get("text", ""))
                elif t == "image":
                    images.append(_image_part(b))
                elif t == "tool_use":
                    tool_calls.append({
                        "id": b.get("id") or f"call_{uuid.uuid4().hex[:8]}",
                        "type": "function",
                        "function": {
                            "name": b.get("name", ""),
                            "arguments": json.dumps(b.get("input") or {}, ensure_ascii=False),
                        },
                    })
                elif t == "tool_result":
                    if isinstance(b.get("content"), list):
                        images += [_image_part(x) for x in b["content"]
                                   if isinstance(x, dict) and x.get("type") == "image"]
                    tool_results.append({
                        "role": "tool",
                        "tool_call_id": b.get("tool_use_id") or "",
                        "content": _text_content(b.get("content")) if not isinstance(b.get("content"), str) else b.get("content"),
                    })
            if tool_calls:
                msg = {"role": "assistant", "content": "".join(text_parts) or None, "tool_calls": tool_calls}
                out.append(msg)
            else:
                # OpenAI requires tool results immediately after the tool_calls turn;
                # any text sent alongside them (reminders, notes) goes afterwards.
                out.extend(tool_results)
                images = [p for p in images if p]
                if images:
                    # a tool message cannot carry pictures, so they follow as a user message
                    text = "".join(text_parts) or "Pictures returned by the tool call above."
                    out.append({"role": "user", "content": [{"type": "text", "text": text}, *images]})
                elif text_parts:
                    out.append({"role": role, "content": "".join(text_parts)})
    # Merge consecutive tool messages is unnecessary for OpenAI; keep order.
    return out


def _request_messages(req: dict) -> list[dict]:
    """Anthropic puts the system prompt beside the messages; OpenAI wants it first."""
    system = _text_content(req.get("system")) if req.get("system") else ""
    head = [{"role": "system", "content": system}] if system else []
    return head + _to_openai_messages(req.get("messages"))


def _clean_schema(node):
    """Providers reject tuple-style "items" (a list), which some MCP tools declare."""
    if isinstance(node, list):
        return [_clean_schema(part) for part in node]
    if not isinstance(node, dict):
        return node
    out = {key: _clean_schema(value) for key, value in node.items()}
    items = out.get("items")
    if isinstance(items, list):
        kinds = [part for number, part in enumerate(items) if part not in items[:number]]
        out["items"] = kinds[0] if len(kinds) == 1 else ({"anyOf": kinds} if kinds else {})
        out.pop("additionalItems", None)
    return out


# Claude Code's own helper-tool text is 7-9k characters of advice written for large models.
AGENT_TOOL_BRIEF = (
    "Run a helper agent on one self-contained task and get its final report back. Set subagent_type "
    "to one of the agent types listed in the system reminder, and put everything the helper needs "
    "(goal, file paths, what done looks like) in prompt: it sees none of this conversation. "
    "The user cannot see its report, so summarise it. Check its changes before reporting them as done."
)


def _to_openai_tools(tools) -> list[dict] | None:
    if not tools:
        return None
    out = []
    for t in tools:
        if not isinstance(t, dict):
            continue
        if t.get("type") == "function":
            fn = t.get("function") or {}
            out.append({"type": "function", "function": {
                "name": fn.get("name") or t.get("name", ""),
                "description": fn.get("description") or t.get("description", ""),
                "parameters": fn.get("parameters") or t.get("input_schema") or {"type": "object", "properties": {}},
            }})
        else:
            out.append({"type": "function", "function": {
                "name": t.get("name", ""),
                "description": t.get("description", ""),
                "parameters": t.get("input_schema") or {"type": "object", "properties": {}},
            }})
    for tool in out:
        fn = tool["function"]
        if fn["name"] in ("Agent", "Task") and len(fn["description"]) > len(AGENT_TOOL_BRIEF):
            fn["description"] = AGENT_TOOL_BRIEF
        tool["function"]["parameters"] = _clean_schema(tool["function"]["parameters"])
    return out or None


def _anthropic_response(req: dict, openai_json: dict) -> dict:
    choice = (openai_json.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    content = []
    text = msg.get("content")
    if isinstance(text, str) and text:
        content.append({"type": "text", "text": text})
    elif isinstance(text, list):
        for b in text:
            if isinstance(b, dict) and b.get("type") == "text":
                content.append({"type": "text", "text": b.get("text", "")})
    for tc in msg.get("tool_calls") or []:
        tc.setdefault("id", f"call_{uuid.uuid4().hex[:8]}")
        remember_signature(tc["id"], tc.get("extra_content"))
        fn = tc.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except Exception:
            args = {}
        content.append({"type": "tool_use", "id": tc.get("id") or f"call_{uuid.uuid4().hex[:8]}", "name": fn.get("name", ""), "input": args})
    finish = choice.get("finish_reason")
    stop = "end_turn"
    if finish == "tool_calls":
        stop = "tool_use"
    elif finish == "length":
        stop = "max_tokens"
    usage = openai_json.get("usage") or {}
    return {
        "id": f"msg_{uuid.uuid4().hex[:16]}",
        "type": "message",
        "role": "assistant",
        "model": req.get("model") or openai_json.get("model", ""),
        "content": content,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {
            "input_tokens": usage.get("prompt_tokens") or usage.get("input_tokens") or 0,
            "output_tokens": usage.get("completion_tokens") or usage.get("output_tokens") or 0,
        },
    }


def _refresh_login() -> None:
    """Renew the Nous token after a 401; the proxy re-reads it from disk."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from plugins.nous_keepalive import refresh_credential

        log(f"AUTH REFRESH {refresh_credential()}")
    except Exception as exc:
        log(f"AUTH REFRESH ERR {exc}")


_signatures: dict[str, dict] = {}  # tool call id -> Gemini's thought signature


def remember_signature(call_id: str, extra: dict | None) -> None:
    if call_id and extra:
        _signatures[call_id] = extra
        while len(_signatures) > 1000:
            _signatures.pop(next(iter(_signatures)))


def attach_signatures(messages: list[dict]) -> None:
    """Gemini refuses a tool turn whose first call lost its thought signature."""
    for message in messages:
        for number, call in enumerate(message.get("tool_calls") or []):
            extra = _signatures.get(call.get("id"))
            if not extra and number == 0:  # made by another model, or before a restart
                extra = {"google": {"thought_signature": "skip_thought_signature_validator"}}
            if extra:
                call["extra_content"] = extra


def slot_for(slots: dict, call: dict) -> int:
    """Which streamed tool call a delta belongs to; Gemini may leave out the index."""
    if call.get("index") is not None:
        return call["index"]
    for number, slot in slots.items():
        if call.get("id") and slot["id"] == call["id"]:
            return number
    if not slots:
        return 0
    starts_new = bool(call.get("id") or (call.get("function") or {}).get("name"))
    return max(slots) + 1 if starts_new else max(slots)


def local_url() -> str:
    """Where Orion keeps llama-server. Loopback only: a local model's text stays on this computer."""
    port = os.environ.get("ORION_LLAMA_PORT", "")
    if not port:
        from llamacpp_engine import DEFAULT_PORT
        port = str(DEFAULT_PORT)
    return f"http://127.0.0.1:{int(port)}"


def _one_system(messages: list[dict]) -> list[dict]:
    """Many local chat templates accept one system message, at the start, and nothing else."""
    head = [m for i, m in enumerate(messages) if m.get("role") == "system" and i == 0]
    return head + [{**m, "role": "user"} if m.get("role") == "system" else m for m in messages[len(head):]]


def route(payload: dict) -> tuple[str, dict, dict]:
    """(url, headers, body) for one completion: Google for Gemini API models, llama.cpp for local
    ones, else the local proxy."""
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if str(payload.get("model", "")).startswith(gemini_model_auth.PREFIX):
        name, effort = gemini_model_auth.split_model(payload["model"])
        body = {**payload, "model": name}
        if effort:
            body["reasoning_effort"] = effort
        attach_signatures(body["messages"])
        headers.update(gemini_model_auth.auth_headers())
        return f"{gemini_model_auth.BASE}/chat/completions", headers, body
    if str(payload.get("model", "")).startswith(LOCAL_PREFIX):
        return f"{local_url()}/v1/chat/completions", headers, {**payload, "messages": _one_system(payload["messages"])}
    if OPENAI_KEY:
        headers["Authorization"] = f"Bearer {OPENAI_KEY}"
    return f"{UPSTREAM}/v1/chat/completions", headers, payload


def _open_upstream(payload: dict, sleep=None):
    """POST the completion once; retry only when the attempt produced nothing."""
    sleep = sleep or _time.sleep
    for attempt in range(4):
        url, headers, body = route(payload)
        req_up = Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
        try:
            return urlopen(req_up, timeout=int(os.environ.get("BRIDGE_TIMEOUT", "300")))
        except HTTPError as e:
            plain = _without_images(payload["messages"]) if e.code in (400, 404, 415, 422, 500) else None
            if plain is not None:
                log(f"UP HTTP {e.code} with pictures, retry without them")
                payload = {**payload, "messages": plain}
                continue
            if attempt == 3 or e.code not in (401, 404, 429, 500, 502, 503, 504):
                raise
            if str(payload.get("model", "")).startswith(LOCAL_PREFIX) and e.code != 503:
                raise  # 503 means it is still loading; anything else will not change, and never swap the model
            log(f"UP HTTP {e.code}, retry {attempt + 1}")
            if url.startswith(gemini_model_auth.BASE):
                if e.code == 401 and gemini_model_auth.source() == "oauth":
                    gemini_model_auth.access_token(force=True)
                elif e.code in (401, 404):
                    raise  # never swap a Gemini request onto another model
                else:
                    sleep(2 ** attempt)
            elif e.code == 401:
                _refresh_login()
            elif e.code == 404:  # the free model was withdrawn: pick the current one
                payload["model"] = _discover_free_model(force=True)
            else:
                sleep(2 ** attempt)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _send_json(self, code, payload):
        raw = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        path = self.path.split("?")[0].rstrip("/")
        if path == "/v1/models" or path.startswith("/v1/models/"):
            model = path.split("/")[-1] or "claude-sonnet-5"
            self._send_json(200, {"id": model, "object": "model", "created": 1767225600, "owned_by": "anthropic", "runs_local_models": True})
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self):
        path = self.path.split("?")[0].rstrip("/")
        if path == "/v1/messages/count_tokens":
            n = int(self.headers.get("Content-Length", 0) or 0)
            try:
                req = json.loads(self.rfile.read(n) or b"{}")
            except Exception:
                req = {}
            text = " ".join(_text_content(m.get("content")) for m in req.get("messages", []) if isinstance(m, dict))
            self._send_json(200, {"input_tokens": max(1, len(text) // 4)})
            return
        if path == "/v1/models":
            self._send_json(200, {"object": "list", "data": []})
            return
        if path != "/v1/messages":
            self._send_json(404, {"error": "not found"})
            return
        n = int(self.headers.get("Content-Length", 0) or 0)
        try:
            req = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            self._send_json(400, {"error": "invalid json"})
            return

        oa_messages = _request_messages(req)
        oa_tools = _to_openai_tools(req.get("tools"))
        payload = {
            "model": _map_model(req.get("model") or ""),
            "max_tokens": int(req.get("max_tokens") or 1024),
            "messages": oa_messages,
            "stream": bool(req.get("stream")),
        }
        if oa_tools:
            payload["tools"] = oa_tools
            payload["tool_choice"] = "auto"

        try:
            upstream_resp = _open_upstream(payload)
        except HTTPError as e:
            detail = e.read()[:2000]
            log(f"UP HTTP {e.code} {detail!r}")
            self._send_json(502, {"error": detail.decode("utf-8", errors="ignore")})
            return
        except Exception as exc:
            log(f"UP ERR {exc}")
            self._send_json(502, {"error": f"upstream: {exc}"})
            return

        if not payload["stream"]:
            try:
                with upstream_resp as r:
                    data = json.loads(r.read())
            except Exception:
                self._send_json(502, {"error": "upstream returned invalid JSON"})
                return
            self._send_json(200, _anthropic_response(req, data))
            return

        # Streaming: translate OpenAI SSE chunks to Anthropic events.
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()

        model = payload["model"]
        blocks: list[dict] = []
        text_started = False
        tool_pending: dict[int, dict] = {}
        tool_started: set[int] = set()
        output_tokens = 0
        input_tokens = 0
        stop = "end_turn"

        def event(name, payload):
            self.wfile.write(f"event: {name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n".encode())
            self.wfile.flush()

        def start_text():
            nonlocal text_started
            if text_started:
                return
            text_started = True
            idx = len(blocks)
            blocks.append({"type": "text", "text": "", "index": idx})
            event("content_block_start", {"type": "content_block_start", "index": idx, "content_block": {"type": "text", "text": ""}})

        def text_index() -> int:
            return next(b["index"] for b in blocks if b["type"] == "text")

        thought = -1  # the open block of reasoning text

        def think(text: str) -> None:
            nonlocal thought
            if thought < 0:
                if blocks:
                    return  # reasoning after the answer began has no place in this format
                thought = 0
                blocks.append({"type": "thinking", "index": 0})
                event("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": "", "signature": ""}})
            event("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": text}})

        def flush_tool(idx: int) -> None:
            if idx in tool_started:
                return
            pending = tool_pending.get(idx)
            if not pending or not pending.get("name"):
                return
            tool_started.add(idx)
            block_idx = len(blocks)
            blocks.append({"type": "tool_use", "id": pending["id"], "name": pending["name"], "args": pending["args"], "index": block_idx, "emitted": ""})
            event("content_block_start", {"type": "content_block_start", "index": block_idx, "content_block": {"type": "tool_use", "id": pending["id"], "name": pending["name"], "input": {}}})
            if pending["args"]:
                event("content_block_delta", {"type": "content_block_delta", "index": block_idx, "delta": {"type": "input_json_delta", "partial_json": pending["args"]}})
                blocks[-1]["emitted"] = pending["args"]

        event("message_start", {
            "type": "message_start",
            "message": {
                "id": f"msg_{uuid.uuid4().hex[:16]}",
                "type": "message",
                "role": "assistant",
                "model": model,
                "content": [],
                "stop_reason": None,
                "stop_sequence": None,
                "usage": {"input_tokens": 0, "output_tokens": 0},
            },
        })

        try:
            with upstream_resp as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="ignore").strip()
                    if not line.startswith("data:"):
                        continue
                    chunk = line[5:].strip()
                    if chunk == "[DONE]":
                        break
                    try:
                        data = json.loads(chunk)
                    except Exception:
                        continue
                    if data.get("usage"):
                        input_tokens = data["usage"].get("prompt_tokens") or data["usage"].get("input_tokens") or input_tokens
                        output_tokens = data["usage"].get("completion_tokens") or data["usage"].get("output_tokens") or output_tokens
                    for choice in data.get("choices") or []:
                        delta = choice.get("delta") or {}
                        if model.startswith(LOCAL_PREFIX) and delta.get("reasoning_content"):
                            think(delta["reasoning_content"])
                        content = delta.get("content")
                        if content:
                            start_text()
                            event("content_block_delta", {"type": "content_block_delta", "index": text_index(), "delta": {"type": "text_delta", "text": content}})
                        for tc in delta.get("tool_calls") or []:
                            tidx = slot_for(tool_pending, tc)
                            pending = tool_pending.setdefault(tidx, {"id": tc.get("id") or f"call_{uuid.uuid4().hex[:8]}", "name": "", "args": ""})
                            if tc.get("id"):
                                pending["id"] = tc["id"]
                            fn = tc.get("function") or {}
                            if fn.get("name"):
                                pending["name"] = fn["name"]
                            if fn.get("arguments"):
                                pending["args"] += fn["arguments"]
                            remember_signature(pending["id"], tc.get("extra_content"))
                            flush_tool(tidx)
                            if tidx in tool_started:
                                block = next((b for b in blocks if b["type"] == "tool_use" and b["id"] == pending["id"]), None)
                                if block is not None:
                                    emitted = block.get("emitted", "")
                                    if pending["args"] != emitted:
                                        block["emitted"] = pending["args"]
                                        event("content_block_delta", {"type": "content_block_delta", "index": block["index"], "delta": {"type": "input_json_delta", "partial_json": pending["args"][len(emitted):]}})
                        if choice.get("finish_reason"):
                            stop = "tool_use" if choice.get("finish_reason") == "tool_calls" else ("max_tokens" if choice.get("finish_reason") == "length" else "end_turn")
        except Exception as exc:
            log(f"STREAM ERR {exc}")
            event("error", {"type": "error", "error": {"type": "stream_error", "message": str(exc)}})
            event("message_stop", {"type": "message_stop"})
            return

        # Flush any tool slot whose name arrived only at the end.
        for tidx in sorted(tool_pending):
            flush_tool(tidx)

        # Close every opened block in order.
        for idx in range(len(blocks)):
            event("content_block_stop", {"type": "content_block_stop", "index": idx})
        event("message_delta", {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens}})
        event("message_stop", {"type": "message_stop"})
if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()