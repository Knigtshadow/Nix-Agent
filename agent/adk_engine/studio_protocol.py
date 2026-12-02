"""Shared JSON-RPC 2.0 / SSE Protocol Spec for Nix Agent 2 & Nix Studio."""

from __future__ import annotations

import json
from typing import Any, Dict

from .base import AgentEvent


def format_sse_event(event: AgentEvent) -> bytes:
    """Serialize an AgentEvent as a Server-Sent Event frame."""
    payload = json.dumps(event.to_dict(), default=str)
    return f"event: {event.kind}\ndata: {payload}\n\n".encode("utf-8")


def build_jsonrpc_response(req_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def build_jsonrpc_error(req_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


STUDIO_PROTOCOL_SPEC: Dict[str, Any] = {
    "protocol": "nix-adk-jsonrpc-sse/1.0",
    "clients": ["nix-agent-2", "nix-studio"],
    "endpoints": {
        "status": "GET /api/adk/status",
        "auto_select": "POST /api/adk/auto-select",
        "run": "POST /api/adk/run",
        "stream": "POST /api/adk/stream",
        "checkpoints": "GET /api/adk/checkpoints",
        "checkpoint_detail": "GET /api/adk/checkpoints/<task_id>",
        "skills_list": "GET /api/adk/skills",
        "skills_save": "POST /api/adk/skills/save",
    },
    "event_kinds": ["plan", "step", "thought", "tool", "artifact", "diff", "verify", "done", "error"],
}
