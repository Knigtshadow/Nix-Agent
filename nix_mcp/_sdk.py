"""Safe importer for the PyPI ``mcp`` SDK."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path


def import_mcp_sdk():
    existing = sys.modules.get("mcp")
    if existing is not None and hasattr(existing, "types") and hasattr(existing, "server"):
        return existing, existing.types, existing.server, importlib.import_module("mcp.server.stdio")

    saved = list(sys.path)
    filtered: list[str] = []
    for entry in saved:
        base = Path(entry or ".")
        local_mcp = base / "mcp"
        if local_mcp.is_dir() and not (local_mcp / "types.py").is_file() and not (local_mcp / "types").is_dir():
            continue
        filtered.append(entry)

    try:
        sys.modules.pop("mcp", None)
        sys.path[:] = filtered
        mcp_mod = importlib.import_module("mcp")
        types_mod = importlib.import_module("mcp.types")
        server_mod = importlib.import_module("mcp.server")
        stdio_mod = importlib.import_module("mcp.server.stdio")
        return mcp_mod, types_mod, server_mod, stdio_mod
    finally:
        sys.path[:] = saved
