"""MCP tool broker for Nix Agent MCP."""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from ._sdk import import_mcp_sdk
from .client import NixClient, NixClientError

_mcp = mcp_types = _server_mod = _stdio_mod = None
log = logging.getLogger(__name__)


def _ensure_mcp_types():
    global _mcp, mcp_types, _server_mod, _stdio_mod
    if mcp_types is None:
        _mcp, mcp_types, _server_mod, _stdio_mod = import_mcp_sdk()
    return mcp_types

PREFIX = "nix"


def _tool_result(text: str, *, is_error: bool = False):
    types = _ensure_mcp_types()
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=text)],
        is_error=is_error,
    )


class NixBroker:
    """Exposes Nix Agent auth, model discovery, sync, and inference as MCP tools."""

    def __init__(self, cfg: dict[str, Any]):
        self.cfg = cfg
        self.client = NixClient(cfg)

    def list_tools(self):
        types = _ensure_mcp_types()
        tools = [
            types.Tool(
                name=f"{PREFIX}_auth_status",
                title="Nix Agent account & auth status",
                description=(
                    "Check whether Nix Agent is signed in to your account, "
                    "show account email, plan tier, credits, granted scopes, and masked session status."
                ),
                inputSchema={"type": "object", "properties": {}, "additionalProperties": False},
            ),
            types.Tool(
                name=f"{PREFIX}_sign_in",
                title="Sign in to Nix Agent account",
                description=(
                    "Initiate Google/Nix Agent browser sign-in to connect your account "
                    "and refresh all available models."
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "force": {
                            "type": "boolean",
                            "description": "Force a fresh browser sign-in even if already signed in.",
                        },
                        "mode": {
                            "type": "string",
                            "enum": ["auto", "language_server", "oauth"],
                            "description": "Sign-in transport (default 'auto').",
                        },
                    },
                    "additionalProperties": False,
                },
            ),
            types.Tool(
                name=f"{PREFIX}_list_models",
                title="List available Nix Agent models",
                description=(
                    "List all models available on the signed-in Nix Agent account "
                    "(Gemini 4 Neon/Hydrogen/Argon, Claude Opus/Sonnet 5.5, GPT-OSS 120B, etc.) "
                    "with context limits and remaining quota."
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "provider": {
                            "type": "string",
                            "description": "Optional provider filter: google, anthropic, openai.",
                        },
                        "include_internal": {
                            "type": "boolean",
                            "description": "Include internal tab-autocomplete/image models.",
                        },
                        "only_with_quota": {
                            "type": "boolean",
                            "description": "Only include models with remaining quota > 0.",
                        },
                        "refresh": {
                            "type": "boolean",
                            "description": "Force-refresh models from Nix Agent.",
                        },
                    },
                    "additionalProperties": False,
                },
            ),
            types.Tool(
                name=f"{PREFIX}_call",
                title="Run inference with a Nix Agent model",
                description=(
                    "Send a prompt (with optional system instruction) to any available "
                    "model on your signed-in Nix Agent account and return the response."
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "prompt": {"type": "string", "description": "User prompt to send."},
                        "model": {
                            "type": "string",
                            "description": "Model ID, alias, or display name (e.g. 'claude-sonnet-5-5-high', 'gemini-4-neon-high').",
                        },
                        "system": {"type": "string", "description": "Optional system instruction."},
                    },
                    "required": ["prompt"],
                    "additionalProperties": False,
                },
            ),
            types.Tool(
                name=f"{PREFIX}_health",
                title="Nix MCP health check",
                description="Probe the Nix Agent connection, signed-in account, latency, and available model count.",
                inputSchema={"type": "object", "properties": {}, "additionalProperties": False},
            ),
            types.Tool(
                name=f"{PREFIX}_sync_models",
                title="Export / sync available models",
                description=(
                    "Format the signed-in Nix Agent account's available models as JSON "
                    "for custom_models.json, OpenCode opencode.json, or OpenAI proxy clients."
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "format": {
                            "type": "string",
                            "enum": ["openai", "custom_models", "opencode"],
                            "description": "Output schema format (default 'openai').",
                        },
                        "proxy_url": {
                            "type": "string",
                            "description": "Base URL for custom_models/opencode entries (default 'http://127.0.0.1:8765/v1').",
                        },
                    },
                    "additionalProperties": False,
                },
            ),
        ]
        return types.ListToolsResult(tools=tools)

    async def call_tool(self, name: str, arguments: dict[str, Any] | None):
        args = arguments or {}
        try:
            if name == f"{PREFIX}_auth_status":
                data = await asyncio.to_thread(self.client.auth_status)
                return _tool_result(json.dumps(data, indent=2))
            if name == f"{PREFIX}_sign_in":
                data = await asyncio.to_thread(
                    self.client.sign_in,
                    force=bool(args.get("force", False)),
                    mode=str(args.get("mode") or "auto"),
                )
                return _tool_result(json.dumps(data, indent=2))
            if name == f"{PREFIX}_list_models":
                models = await asyncio.to_thread(
                    self.client.get_available_models,
                    force_refresh=bool(args.get("refresh", False)),
                    include_internal=bool(args.get("include_internal", False)),
                    only_with_quota=bool(args.get("only_with_quota", False)),
                )
                prov = (args.get("provider") or "").strip().lower()
                if prov:
                    models = [m for m in models if m.provider.lower() == prov]
                payload = {"count": len(models), "models": [m.to_dict() for m in models]}
                return _tool_result(json.dumps(payload, indent=2))
            if name == f"{PREFIX}_call":
                prompt = str(args.get("prompt") or "").strip()
                if not prompt:
                    return _tool_result("Missing required argument: prompt", is_error=True)
                messages: list[dict[str, Any]] = []
                if args.get("system"):
                    messages.append({"role": "system", "content": str(args["system"])})
                messages.append({"role": "user", "content": prompt})
                resp = await asyncio.to_thread(
                    self.client.chat_completions,
                    messages=messages,
                    model=args.get("model"),
                )
                text = (resp.get("choices") or [{}])[0].get("message", {}).get("content") or ""
                used_model = resp.get("model") or args.get("model") or ""
                usage = resp.get("usage") or {}
                return _tool_result(
                    f"[nix · {used_model}] {text}\n\n"
                    f"(prompt_tokens={usage.get('prompt_tokens')}, completion_tokens={usage.get('completion_tokens')})"
                )
            if name == f"{PREFIX}_health":
                data = await asyncio.to_thread(self.client.health)
                return _tool_result(json.dumps(data, indent=2))
            if name == f"{PREFIX}_sync_models":
                fmt = str(args.get("format") or "openai").lower()
                proxy_url = str(args.get("proxy_url") or self._default_proxy_url()).rstrip("/")
                models = await asyncio.to_thread(self.client.get_available_models, force_refresh=True)
                exported = export_models_payload(models, fmt=fmt, proxy_url=proxy_url)
                return _tool_result(json.dumps(exported, indent=2))
            return _tool_result(f"Unknown tool: {name}", is_error=True)
        except NixClientError as exc:
            return _tool_result(f"Nix Agent error: {exc}", is_error=True)
        except Exception as exc:  # noqa: BLE001
            log.exception("Tool %s failed", name)
            return _tool_result(f"Tool execution failed: {exc}", is_error=True)

    def _default_proxy_url(self) -> str:
        p = self.cfg.get("proxy", {})
        return f"http://{p.get('host', '127.0.0.1')}:{p.get('port', 8765)}/v1"


def export_models_payload(models: list[Any], *, fmt: str = "openai", proxy_url: str = "http://127.0.0.1:8765/v1") -> Any:
    if fmt == "custom_models":
        return [
            {
                "name": f"models/{m.id}",
                "provider": "openai",
                "externalModelName": m.id,
                "displayName": f"{m.display_name} (Nix Agent)",
                "apiUrl": proxy_url,
                "apiKey": "nix-mcp",
            }
            for m in models
            if not m.disabled
        ]
    if fmt == "opencode":
        return {
            "nix-agent": {
                "npm": "@ai-sdk/openai-compatible",
                "name": "Nix Agent Account",
                "options": {"baseURL": proxy_url, "apiKey": "nix-mcp"},
                "models": {
                    m.id: {
                        "name": m.display_name,
                        "limit": {
                            "context": m.max_tokens,
                            "input": m.max_tokens,
                            "output": m.max_output_tokens,
                        },
                    }
                    for m in models
                    if not m.disabled
                },
            }
        }
    return {
        "object": "list",
        "data": [
            {
                "id": m.id,
                "object": "model",
                "owned_by": f"nix:{m.provider}",
                "display_name": m.display_name,
                "max_tokens": m.max_tokens,
                "max_output_tokens": m.max_output_tokens,
                "quota_remaining": m.quota_remaining,
            }
            for m in models
        ],
    }
