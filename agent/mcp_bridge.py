"""MCP client bridge for Orion.

Loads the project's ``mcp_config.json`` and lets the app list and call tools on
registered MCP servers (Antigravity via ``orion_mcp``, plus local deterministic
workers) using a persistent background ``MCPConnectionPool``. Also syncs the
configured servers into ``~/.gemini/config/mcp_config.json`` without modifying
the project's own ``mcp_config.json``.
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
from typing import Any

try:
    from .mcp_pool import (
        DEFAULT_HANDSHAKE_TIMEOUT,
        DEFAULT_TOOL_TIMEOUT,
        ServerSpec,
        get_mcp_pool,
    )
except ImportError:
    from mcp_pool import (
        DEFAULT_HANDSHAKE_TIMEOUT,
        DEFAULT_TOOL_TIMEOUT,
        ServerSpec,
        get_mcp_pool,
    )

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "mcp_config.json"
GEMINI_MCP_CONFIG = Path.home() / ".gemini" / "config" / "mcp_config.json"
PY = sys.executable

MCP_HANDSHAKE_TIMEOUT_SEC = DEFAULT_HANDSHAKE_TIMEOUT
MCP_TIMEOUT_SEC = DEFAULT_TOOL_TIMEOUT
MCP_LIST_CACHE_TTL_SEC = float(os.environ.get("ORION_MCP_LIST_CACHE_TTL", "15"))

_LIST_CACHE_LOCK = threading.Lock()
_LIST_CACHE_AT: float = 0.0
_LIST_CACHE_DATA: list[dict[str, Any]] | None = None


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    """Write *data* as formatted UTF-8 JSON atomically via ``os.replace()``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2, ensure_ascii=False)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _backup_malformed_config(path: Path) -> Path | None:
    """Copy a malformed config file to a timestamped ``.bak`` sibling before overwriting."""
    if not path.is_file():
        return None
    stamp = time.strftime("%Y%m%d_%H%M%S")
    backup = path.with_name(f"{path.name}.malformed.{stamp}.bak")
    counter = 1
    while backup.exists():
        backup = path.with_name(f"{path.name}.malformed.{stamp}.{counter}.bak")
        counter += 1
    try:
        shutil.copy2(path, backup)
        return backup
    except OSError:
        return None


def default_config() -> dict[str, Any]:
    return {
        "mcpServers": {
            "antigravity": {
                "command": "python",
                "args": ["-m", "orion_mcp", "run"],
                "env": {"PYTHONPATH": "."},
                "description": "Antigravity provider (Neon / Hydrogen / Carbon / Orchestrator)",
            },
            "orion_local_workers": {
                "command": "python",
                "args": ["tools/local_workers.py"],
                "env": {"PYTHONPATH": "tools"},
                "timeout": 300,
                "description": "Local deterministic MCP workers (asset indexer, ffprobe/ffmpeg media editor, QA verifier)",
            },
        }
    }


def load_config() -> dict[str, Any]:
    if CONFIG.is_file():
        try:
            data = json.loads(CONFIG.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("mcpServers"), dict):
                return data
        except Exception:
            pass
        _backup_malformed_config(CONFIG)

    cfg = default_config()
    try:
        _atomic_write_json(CONFIG, cfg)
    except OSError:
        pass
    return cfg


def invalidate_servers_cache() -> None:
    """Clear the cached ``list_servers()`` response."""
    global _LIST_CACHE_AT, _LIST_CACHE_DATA
    with _LIST_CACHE_LOCK:
        _LIST_CACHE_AT = 0.0
        _LIST_CACHE_DATA = None


def save_config(cfg: dict[str, Any]) -> None:
    _atomic_write_json(CONFIG, cfg)
    invalidate_servers_cache()
    get_mcp_pool().invalidate()


def _resolve_single_pythonpath_part(raw_part: str) -> str:
    raw = (raw_part or "").strip()
    if not raw or raw == ".":
        return str(ROOT)
    p = Path(raw)
    if p.is_absolute():
        if p.exists():
            return str(p)
        # Fallback when config carries a stale path from another machine
        if raw.lower().endswith(("\\tools", "/tools")):
            return str(ROOT / "tools")
        return str(ROOT)
    return str((ROOT / p).resolve())


def _resolve_pythonpath(val: str) -> str:
    """Resolve one or more ``os.pathsep``-delimited PYTHONPATH entries against ``ROOT``."""
    raw = (val or "").strip()
    if not raw:
        return str(ROOT)
    parts = [seg for seg in raw.split(os.pathsep) if seg.strip()]
    if not parts:
        return str(ROOT)
    resolved: list[str] = []
    seen: set[str] = set()
    for part in parts:
        item = _resolve_single_pythonpath_part(part)
        if item not in seen:
            seen.add(item)
            resolved.append(item)
    return os.pathsep.join(resolved)


def _resolve_entry_for_runtime(entry: dict[str, Any]) -> tuple[str, list[str], dict[str, str]]:
    cmd = str(entry.get("command") or PY)
    if cmd in ("python", "python3", "py"):
        cmd = PY
    args = [str(a) for a in (entry.get("args") or [])]
    env_overrides: dict[str, str] = {}
    for k, v in (entry.get("env") or {}).items():
        ks = str(k)
        vs = str(v)
        if ks.upper() == "PYTHONPATH":
            vs = _resolve_pythonpath(vs)
        env_overrides[ks] = vs
    return cmd, args, env_overrides


def _build_server_spec(name: str, entry: dict[str, Any]) -> ServerSpec:
    cmd, args, env_overrides = _resolve_entry_for_runtime(entry)
    hs_timeout = float(entry.get("handshake_timeout") or MCP_HANDSHAKE_TIMEOUT_SEC)
    return ServerSpec(
        name=name,
        command=cmd,
        args=tuple(args),
        env=tuple(sorted(env_overrides.items())),
        cwd=str(ROOT),
        handshake_timeout=hs_timeout,
    )


def _resolve_tool_timeout(entry: dict[str, Any], tool: str, explicit_timeout: float | None) -> float:
    if explicit_timeout is not None:
        return max(1.0, float(explicit_timeout))
    tool_timeouts = entry.get("tool_timeouts")
    if isinstance(tool_timeouts, dict) and tool in tool_timeouts:
        try:
            return max(1.0, float(tool_timeouts[tool]))
        except (TypeError, ValueError):
            pass
    if "timeout" in entry and entry["timeout"] is not None:
        try:
            return max(1.0, float(entry["timeout"]))
        except (TypeError, ValueError):
            pass
    return max(1.0, float(MCP_TIMEOUT_SEC))


def _serialize_content_block(block: Any) -> dict[str, Any]:
    """Convert an MCP content block (SDK model, SimpleNamespace, or dict) to a JSON-safe dict."""
    if isinstance(block, dict):
        return dict(block)
    if hasattr(block, "model_dump"):
        try:
            dumped = block.model_dump(exclude_none=True)
            if isinstance(dumped, dict):
                return dumped
        except Exception:
            pass
    out: dict[str, Any] = {}
    for attr in ("type", "text", "data", "mimeType", "uri", "name", "annotations"):
        val = getattr(block, attr, None)
        if val is not None:
            out[attr] = val
    resource = getattr(block, "resource", None)
    if resource is not None:
        out["resource"] = _serialize_content_block(resource)
    if not out:
        out = {"type": "unknown", "text": str(block)}
    return out


def list_servers(*, force_refresh: bool = False) -> list[dict[str, Any]]:
    """List configured MCP servers and their tools in parallel, with short TTL caching."""
    global _LIST_CACHE_AT, _LIST_CACHE_DATA
    now = time.monotonic()
    if not force_refresh and MCP_LIST_CACHE_TTL_SEC > 0:
        with _LIST_CACHE_LOCK:
            if _LIST_CACHE_DATA is not None and (now - _LIST_CACHE_AT) < MCP_LIST_CACHE_TTL_SEC:
                return [dict(item) for item in _LIST_CACHE_DATA]

    cfg = load_config()
    items = list(cfg["mcpServers"].items())
    specs = [_build_server_spec(name, entry) for name, entry in items]

    def _make_list_fn(_spec: ServerSpec):
        async def _tools(session: Any) -> list[dict[str, str]]:
            result = await session.list_tools()
            return [
                {"name": t.name, "description": getattr(t, "description", "") or ""}
                for t in (getattr(result, "tools", None) or [])
            ]
        return _tools

    pool = get_mcp_pool()
    results = pool.gather(
        specs,
        _make_list_fn,
        timeout=MCP_HANDSHAKE_TIMEOUT_SEC,
        handshake_timeout=MCP_HANDSHAKE_TIMEOUT_SEC,
    )

    out: list[dict[str, Any]] = []
    for (name, entry), res in zip(items, results):
        info: dict[str, Any] = {
            "id": name,
            "command": entry.get("command", ""),
            "args": entry.get("args", []),
            "description": entry.get("description", ""),
            "tools": [],
            "error": "",
        }
        if isinstance(res, (asyncio.TimeoutError, TimeoutError)):
            info["error"] = f"Timed out after {MCP_HANDSHAKE_TIMEOUT_SEC:.0f}s"
        elif isinstance(res, BaseException):
            info["error"] = str(res)
        else:
            info["tools"] = res
        out.append(info)

    with _LIST_CACHE_LOCK:
        _LIST_CACHE_AT = time.monotonic()
        _LIST_CACHE_DATA = [dict(item) for item in out]
    return out


def call_tool(
    server: str,
    tool: str,
    arguments: dict[str, Any] | None = None,
    *,
    timeout: float | None = None,
) -> dict[str, Any]:
    """Invoke *tool* on pooled MCP *server* with configurable timeout and error propagation."""
    entry = load_config()["mcpServers"].get(server)
    if not entry:
        return {"ok": False, "error": f"Unknown MCP server: {server}"}

    spec = _build_server_spec(server, entry)
    call_timeout = _resolve_tool_timeout(entry, tool, timeout)

    async def _call(session: Any) -> Any:
        return await session.call_tool(tool, arguments or {})

    try:
        result = get_mcp_pool().execute(
            spec,
            _call,
            timeout=call_timeout,
            handshake_timeout=spec.handshake_timeout,
        )
        raw_blocks = getattr(result, "content", None) or []
        blocks = [_serialize_content_block(b) for b in raw_blocks]
        texts = [str(b["text"]) for b in blocks if b.get("text") is not None]
        is_err = bool(getattr(result, "isError", False))
        content_str = "\n".join(texts)
        resp: dict[str, Any] = {
            "ok": not is_err,
            "content": content_str,
            "blocks": blocks,
            "isError": is_err,
        }
        if is_err:
            resp["error"] = content_str or f"MCP tool '{tool}' reported an error"
        return resp
    except (asyncio.TimeoutError, TimeoutError):
        return {"ok": False, "error": f"MCP tool '{tool}' timed out after {call_timeout:.0f}s"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def sync_servers(target_path: Path | None = None) -> dict[str, Any]:
    """Sync configured project MCP servers into ~/.gemini/config/mcp_config.json."""
    cfg = load_config()
    dest = target_path or GEMINI_MCP_CONFIG
    existing: dict[str, Any] = {}
    if dest.is_file():
        try:
            parsed = json.loads(dest.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                existing = parsed
        except Exception:
            existing = {}
    existing.setdefault("mcpServers", {})
    added: list[str] = []
    for name, entry in cfg["mcpServers"].items():
        cmd, args, env_overrides = _resolve_entry_for_runtime(entry)
        clean: dict[str, Any] = {"command": cmd, "args": args}
        if env_overrides:
            clean["env"] = env_overrides
        existing["mcpServers"][name] = clean
        added.append(name)
    _atomic_write_json(dest, existing)
    return {"ok": True, "added": added, "path": str(dest)}


# Backwards-compatible alias for legacy callers
sync_gemini_app = sync_servers
