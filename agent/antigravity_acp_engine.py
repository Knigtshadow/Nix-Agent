"""Antigravity over the Agent Client Protocol (`agy acp`), so the user can approve each action.

The print engine (`antigravity_exact_engine`) cannot ask: in headless mode it just refuses.
This one speaks JSON-RPC over stdio and yields the same events, plus `approval`.
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterator

SESSIONS_FILE = Path(__file__).resolve().parent.parent / "data" / "acp_sessions.json"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_IDLE_LIMIT = 900  # seconds with nothing from the agent
_sessions_lock = threading.Lock()


def _load_sessions() -> dict[str, str]:
    try:
        return json.loads(SESSIONS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_session(chat_id: str, session_id: str) -> None:
    with _sessions_lock:
        data = _load_sessions()
        data[chat_id] = session_id
        SESSIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
        SESSIONS_FILE.write_text(json.dumps(data), encoding="utf-8")


def _kill(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, creationflags=_NO_WINDOW)
    else:
        proc.kill()


class _Cancelled(Exception):
    pass


class _Agent:
    """One `agy acp` process: requests out, notifications and requests in."""

    def __init__(self, command: list[str], cwd: str, cancelled: Callable[[], bool]):
        self.proc = subprocess.Popen(
            command, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace", bufsize=1, creationflags=_NO_WINDOW,
        )
        self.cancelled = cancelled
        self.lines: queue.Queue = queue.Queue()
        self.next_id = 0
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        for line in self.proc.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def send(self, message: dict) -> None:
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        self.proc.stdin.flush()

    def call(self, method: str, params: dict) -> Iterator[dict]:
        """Send a request; yield everything that arrives, ending with its response."""
        self.next_id += 1
        request_id = self.next_id
        self.send({"id": request_id, "method": method, "params": params})
        quiet_since = time.time()
        while True:
            if self.cancelled():
                raise _Cancelled()
            try:
                line = self.lines.get(timeout=0.3)
            except queue.Empty:
                if time.time() - quiet_since > _IDLE_LIMIT:
                    raise RuntimeError("the Antigravity agent stopped responding")
                continue
            if line is None:
                raise RuntimeError("the Antigravity agent closed unexpectedly")
            quiet_since = time.time()
            try:
                message = json.loads(line)
            except ValueError:
                continue
            yield message
            if "method" not in message and message.get("id") == request_id:
                if message.get("error"):
                    raise RuntimeError(str(message["error"].get("message") or message["error"]))
                return

    def result(self, method: str, params: dict) -> dict:
        """A request whose intermediate traffic does not matter."""
        message: dict = {}
        for message in self.call(method, params):
            pass
        return message.get("result") or {}


def _text(content: Any) -> str:
    if isinstance(content, dict):
        return str(content.get("text") or "")
    if isinstance(content, list):
        return "".join(_text(c.get("content", c)) for c in content if isinstance(c, dict))
    return ""


def stream_turn(
    chat_id: str,
    prompt: str,
    *,
    binary: str,
    model: str,
    cwd: str | Path,
    approve: Callable[[str], bool | None],
    is_cancelled: Callable[[], bool] = lambda: False,
    command: list[str] | None = None,
    sandbox: bool = False,
) -> Iterator[dict]:
    """Run one turn. `approve(call_id)` blocks until the user answers."""
    cwd = str(cwd)
    started = time.time()
    reply: list[str] = []
    tools: dict[str, dict] = {}
    rejected: set[str] = set()
    usage: dict = {}
    try:
        agent = _Agent(command or [binary, "acp", *(["--sandbox"] if sandbox else [])], cwd, is_cancelled)
    except OSError as exc:
        yield {"type": "error", "error": f"could not start Antigravity: {exc}"}
        return
    try:
        agent.result("initialize", {"protocolVersion": 1,
                                    "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}}})
        session_id = _load_sessions().get(chat_id, "")
        if session_id:
            try:  # replays the history as updates, which we already show
                agent.result("session/load", {"sessionId": session_id, "cwd": cwd, "mcpServers": []})
            except RuntimeError:
                session_id = ""
        if not session_id:
            session_id = agent.result("session/new", {"cwd": cwd, "mcpServers": []}).get("sessionId", "")
            if not session_id:
                raise RuntimeError("Antigravity did not open a session")
            _save_session(chat_id, session_id)
        agent.result("session/set_model", {"sessionId": session_id, "modelId": model})
        yield {"type": "init", "engine": "antigravity_acp", "chat_id": chat_id,
               "conversation_id": session_id, "model": model}

        request = {"sessionId": session_id, "prompt": [{"type": "text", "text": prompt}]}
        for message in agent.call("session/prompt", request):
            method = message.get("method")
            params = message.get("params") or {}
            if method == "session/request_permission":
                call = params.get("toolCall") or {}
                call_id = str(call.get("toolCallId") or message["id"])
                yield {"type": "approval", "id": call_id, "name": call.get("name") or call.get("kind") or "action",
                       "args": call.get("args") or call.get("rawInput") or {}, "summary": call.get("title") or ""}
                allowed = approve(call_id) is True
                if not allowed:
                    rejected.add(call_id)
                wanted = "allow_once" if allowed else "reject_once"
                option = next((o for o in params.get("options", []) if o.get("kind") == wanted), None)
                outcome = ({"outcome": "selected", "optionId": option["optionId"]} if option
                           else {"outcome": "cancelled"})
                agent.send({"id": message["id"], "result": {"outcome": outcome}})
            elif method and "id" in message:
                agent.send({"id": message["id"], "error": {"code": -32601, "message": "not supported"}})
            elif method == "session/update":
                update = params.get("update") or {}
                kind = update.get("sessionUpdate")
                if kind == "agent_message_chunk":
                    text = _text(update.get("content"))
                    reply.append(text)
                    yield {"type": "token", "text": text}
                elif kind == "agent_thought_chunk":
                    yield {"type": "thinking", "text": _text(update.get("content"))}
                elif kind in ("tool_call", "tool_call_update"):
                    call_id = str(update.get("toolCallId") or "")
                    tool = tools.setdefault(call_id, {"id": call_id, "name": "tool", "args": {}})
                    tool["name"] = update.get("name") or update.get("kind") or tool["name"]
                    tool["args"] = update.get("args") or update.get("rawInput") or tool["args"]
                    state = update.get("status")
                    event = {"type": "tool", **tool, "status": "running"}
                    if state in ("completed", "failed"):
                        output = _text(update.get("content")) or json.dumps(update.get("rawOutput") or "")
                        if call_id in rejected:
                            output = "Rejected by you."
                        event.update(status="done", ok=state == "completed", output=output[:6000])
                    yield event
                elif kind == "usage_update":
                    turn = ((update.get("_meta") or {}).get("antigravity") or {}).get("turnUsage") or {}
                    if turn:
                        usage = {"input_tokens": turn.get("inputTokens", 0), "output_tokens": turn.get("outputTokens", 0),
                                 "cached_tokens": turn.get("cachedReadTokens", 0)}
        yield {"type": "done", "ok": True, "conversation_id": session_id, "model": model,
               "response": "".join(reply), "usage": usage, "tools_run": len(tools),
               "duration_seconds": round(time.time() - started, 1)}
    except _Cancelled:
        yield {"type": "done", "ok": False, "model": model, "response": "".join(reply), "tools_run": len(tools),
               "duration_seconds": round(time.time() - started, 1)}
    except (RuntimeError, OSError) as exc:
        yield {"type": "error", "error": str(exc)}
    finally:
        _kill(agent.proc)
