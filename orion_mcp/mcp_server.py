"""Stdio MCP server entry point for orion-mcp."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from ._sdk import import_mcp_sdk
from .broker import OrionBroker

log = logging.getLogger(__name__)


def make_server(broker: OrionBroker):
    _mcp, mcp_types, server_mod, _stdio_mod = import_mcp_sdk()

    async def _list_tools(_ctx, _params):
        return broker.list_tools()

    async def _call_tool(_ctx, params):
        return await broker.call_tool(params.name, params.arguments)

    async def _ping(_ctx, _params):
        return mcp_types.EmptyResult()

    return server_mod.Server(
        name="orion-mcp",
        version="1.0.0",
        description="Orion MCP server & OpenAI-compatible gateway.",
        on_list_tools=_list_tools,
        on_call_tool=_call_tool,
        on_ping=_ping,
    )


def run_stdio(cfg: dict[str, Any]) -> None:
    _mcp, _mcp_types, _server_mod, stdio_module = import_mcp_sdk()
    broker = OrionBroker(cfg)
    server = make_server(broker)

    async def _run() -> None:
        async with stdio_module.stdio_server() as (read_stream, write_stream):
            init_options = server.create_initialization_options()
            await server.run(read_stream, write_stream, init_options)

    asyncio.run(_run())
