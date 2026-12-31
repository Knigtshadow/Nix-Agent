"""Persistent MCP stdio session pool on a dedicated background asyncio loop thread.

Eliminates ``asyncio.run()`` crashes inside running event loops and per-call
cold-start overhead by maintaining warm per-server sessions with:
  - Dedicated daemon thread running a single persistent ``asyncio`` event loop.
  - Decoupled handshake timeout (default 12s) vs. per-call tool timeout (e.g. 300s).
  - Idle-TTL reaping of unused sessions without interrupting in-flight requests.
  - Automatic one-shot reconnect when a pooled stdio transport breaks (broken pipe / EOF).
  - Native ``mcp`` SDK ``ClientSession`` support with a real stdlib JSON-RPC 2.0
    stdio fallback when the optional ``mcp`` package is not installed.
"""
from __future__ import annotations

import asyncio
import atexit
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
import json
import os
import signal
import subprocess
import threading
import time
from types import SimpleNamespace
from typing import Any, Awaitable, Callable, Iterable

DEFAULT_HANDSHAKE_TIMEOUT = float(os.environ.get("ORION_MCP_HANDSHAKE_TIMEOUT", "12"))
DEFAULT_TOOL_TIMEOUT = float(os.environ.get("ORION_MCP_TIMEOUT", "60"))
DEFAULT_IDLE_TTL = float(os.environ.get("ORION_MCP_IDLE_TTL", "300"))


@dataclass(frozen=True)
class ServerSpec:
    """Resolved launch specification for a single stdio MCP server."""

    name: str
    command: str
    args: tuple[str, ...]
    env: tuple[tuple[str, str], ...]
    cwd: str
    handshake_timeout: float = DEFAULT_HANDSHAKE_TIMEOUT

    @property
    def fingerprint(self) -> tuple[Any, ...]:
        return (self.command, self.args, self.env, self.cwd)

    def env_dict(self) -> dict[str, str]:
        try:
            from agent.adk_engine.guardrails import build_zero_credential_env

            merged = build_zero_credential_env(dict(os.environ))
        except Exception:
            safe_keys = {
                "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP",
                "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA",
                "PROGRAMFILES", "PROGRAMFILES(X86)", "LANG", "LC_ALL", "TERM",
                "PYTHONPATH", "VIRTUAL_ENV", "CONDA_PREFIX", "NODE_PATH",
            }
            merged = {k: v for k, v in os.environ.items() if k.upper() in safe_keys}
        merged.update(dict(self.env))
        merged.setdefault("PYTHONUTF8", "1")
        merged.setdefault("PYTHONIOENCODING", "utf-8")
        return merged


def _is_transport_error(exc: BaseException) -> bool:
    """Return True if *exc* indicates a broken/closed MCP stdio transport."""
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError, asyncio.CancelledError)):
        return False
    if isinstance(
        exc,
        (
            BrokenPipeError,
            EOFError,
            ConnectionError,
            ProcessLookupError,
        ),
    ):
        return True
    cls_name = type(exc).__name__.lower()
    if any(tok in cls_name for tok in ("closedresource", "brokenresource", "endofstream")):
        return True
    msg = str(exc).lower()
    transport_markers = (
        "broken pipe",
        "connection closed",
        "closed stream",
        "stream closed",
        "eof",
        "transport closed",
        "process exited",
        "not running",
        "pipe is being closed",
        "the pipe has been ended",
    )
    return any(marker in msg for marker in transport_markers)


class _StdioJsonRpcSession:
    """Real stdlib asyncio JSON-RPC 2.0 stdio MCP client (used when ``mcp`` SDK is absent)."""

    def __init__(self, proc: asyncio.subprocess.Process) -> None:
        self._proc = proc
        self._next_id = 1
        self._io_lock = asyncio.Lock()
        self._closed = False

    async def _request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if self._closed or self._proc.returncode is not None:
            raise EOFError("MCP server process exited")
        if self._proc.stdin is None or self._proc.stdout is None:
            raise BrokenPipeError("MCP stdio pipes unavailable")

        async with self._io_lock:
            rid = self._next_id
            self._next_id += 1
            payload = {"jsonrpc": "2.0", "id": rid, "method": method}
            if params is not None:
                payload["params"] = params
            raw = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
            try:
                self._proc.stdin.write(raw)
                await self._proc.stdin.drain()
            except (BrokenPipeError, ConnectionResetError, OSError) as exc:
                raise BrokenPipeError(f"Broken pipe writing to MCP server: {exc}") from exc

            while True:
                line = await self._proc.stdout.readline()
                if not line:
                    raise EOFError("EOF reading response from MCP server")
                text = line.decode("utf-8", errors="replace").strip()
                if not text:
                    continue
                try:
                    msg = json.loads(text)
                except json.JSONDecodeError:
                    continue
                if not isinstance(msg, dict):
                    continue
                if msg.get("id") != rid:
                    # Skip unsolicited notifications or unrelated messages
                    continue
                if "error" in msg and msg["error"] is not None:
                    err = msg["error"]
                    err_msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
                    raise RuntimeError(f"MCP JSON-RPC error: {err_msg}")
                result = msg.get("result")
                return result if isinstance(result, dict) else {}

    async def _notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        if self._closed or self._proc.returncode is not None or self._proc.stdin is None:
            return
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        raw = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        try:
            self._proc.stdin.write(raw)
            await self._proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    async def initialize(self) -> dict[str, Any]:
        res = await self._request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "orion", "version": "2.0.0"},
            },
        )
        await self._notify("notifications/initialized")
        return res

    async def list_tools(self) -> SimpleNamespace:
        res = await self._request("tools/list", {})
        tools = [
            SimpleNamespace(
                name=t.get("name", ""),
                description=t.get("description", "") or "",
                inputSchema=t.get("inputSchema") or {},
            )
            for t in (res.get("tools") or [])
            if isinstance(t, dict)
        ]
        return SimpleNamespace(tools=tools)

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> SimpleNamespace:
        res = await self._request(
            "tools/call",
            {"name": name, "arguments": arguments or {}},
        )
        blocks = []
        for item in (res.get("content") or []):
            if isinstance(item, dict):
                blocks.append(SimpleNamespace(**item))
            else:
                blocks.append(SimpleNamespace(type="text", text=str(item)))
        return SimpleNamespace(
            content=blocks,
            isError=bool(res.get("isError", False)),
        )

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self._proc.stdin is not None:
                self._proc.stdin.close()
        except Exception:
            pass
        if self._proc.returncode is None:
            try:
                self._proc.terminate()
                await asyncio.wait_for(self._proc.wait(), timeout=2.0)
            except Exception:
                try:
                    if os.name != "nt":
                        os.killpg(os.getpgid(self._proc.pid), signal.SIGKILL)
                    else:
                        import subprocess as _sp

                        _sp.run(
                            ["taskkill", "/F", "/T", "/PID", str(self._proc.pid)],
                            capture_output=True,
                            timeout=5,
                            creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0),
                        )
                except Exception:
                    try:
                        self._proc.kill()
                    except Exception:
                        pass
                try:
                    await asyncio.wait_for(self._proc.wait(), timeout=2.0)
                except Exception:
                    pass


@asynccontextmanager
async def _open_stdlib_session(spec: ServerSpec):
    kwargs: dict[str, Any] = {
        "stdin": asyncio.subprocess.PIPE,
        "stdout": asyncio.subprocess.PIPE,
        "stderr": asyncio.subprocess.DEVNULL,
        "cwd": spec.cwd,
        "env": spec.env_dict(),
        "limit": 4 * 1024 * 1024,  # 4 MiB line limit prevents LimitOverrunError on large JSON-RPC results
    }
    if os.name == "nt":
        kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
    else:
        kwargs["start_new_session"] = True
    proc = await asyncio.create_subprocess_exec(spec.command, *spec.args, **kwargs)
    session = _StdioJsonRpcSession(proc)
    try:
        yield session
    finally:
        await session.close()


@asynccontextmanager
async def _open_sdk_or_stdlib_session(spec: ServerSpec):
    """Open an MCP ``ClientSession`` via ``mcp`` SDK if installed, else stdlib JSON-RPC."""
    try:
        from mcp import ClientSession
        from mcp.client.stdio import StdioServerParameters, stdio_client
    except ImportError:
        async with _open_stdlib_session(spec) as session:
            yield session
        return

    params = StdioServerParameters(
        command=spec.command,
        args=list(spec.args),
        env=spec.env_dict(),
        cwd=spec.cwd,
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            yield session


@dataclass
class _PooledEntry:
    name: str
    fingerprint: tuple[Any, ...] | None = None
    stack: AsyncExitStack | None = None
    session: Any = None
    last_used: float = 0.0
    in_flight: int = 0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class MCPConnectionPool:
    """Thread-safe persistent MCP session pool backed by a dedicated asyncio thread."""

    def __init__(
        self,
        *,
        idle_ttl: float = DEFAULT_IDLE_TTL,
        handshake_timeout: float = DEFAULT_HANDSHAKE_TIMEOUT,
    ) -> None:
        self.idle_ttl = max(5.0, float(idle_ttl))
        self.handshake_timeout = max(1.0, float(handshake_timeout))
        self._init_lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._entries: dict[str, _PooledEntry] = {}
        self._reaper_task: asyncio.Task[Any] | None = None
        self._closing = False

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        with self._init_lock:
            if self._loop is not None and self._loop.is_running():
                return self._loop
            self._closing = False
            ready = threading.Event()
            loop_holder: list[asyncio.AbstractEventLoop] = []

            def _runner() -> None:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                loop_holder.append(loop)
                ready.set()
                try:
                    loop.run_forever()
                finally:
                    pending = asyncio.all_tasks(loop)
                    for task in pending:
                        task.cancel()
                    if pending:
                        loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                    loop.close()

            self._thread = threading.Thread(
                target=_runner,
                name="orion-mcp-pool-loop",
                daemon=True,
            )
            self._thread.start()
            ready.wait(timeout=5.0)
            self._loop = loop_holder[0]
            asyncio.run_coroutine_threadsafe(self._start_reaper(), self._loop)
            return self._loop

    async def _start_reaper(self) -> None:
        if self._reaper_task is None or self._reaper_task.done():
            self._reaper_task = asyncio.create_task(self._reaper_loop())

    async def _reaper_loop(self) -> None:
        interval = min(30.0, max(1.0, self.idle_ttl / 2.0))
        while not self._closing:
            await asyncio.sleep(interval)
            await self._reap_idle_entries()

    async def _reap_idle_entries(self) -> None:
        now = time.monotonic()
        for entry in list(self._entries.values()):
            if entry.session is None or entry.in_flight > 0:
                continue
            if (now - entry.last_used) >= self.idle_ttl:
                async with entry.lock:
                    if (
                        entry.session is not None
                        and entry.in_flight == 0
                        and (time.monotonic() - entry.last_used) >= self.idle_ttl
                    ):
                        await self._close_entry_locked(entry)

    async def _close_entry_locked(self, entry: _PooledEntry) -> None:
        stack = entry.stack
        entry.stack = None
        entry.session = None
        entry.fingerprint = None
        if stack is not None:
            try:
                await asyncio.wait_for(stack.aclose(), timeout=5.0)
            except Exception:
                pass

    async def _get_or_connect(
        self,
        entry: _PooledEntry,
        spec: ServerSpec,
        handshake_timeout: float,
    ) -> Any:
        async with entry.lock:
            if entry.session is not None and entry.fingerprint == spec.fingerprint:
                return entry.session
            if entry.session is not None:
                await self._close_entry_locked(entry)

            stack = AsyncExitStack()
            try:
                session = await stack.enter_async_context(_open_sdk_or_stdlib_session(spec))
                await asyncio.wait_for(session.initialize(), timeout=handshake_timeout)
            except BaseException:
                try:
                    await asyncio.wait_for(stack.aclose(), timeout=5.0)
                except Exception:
                    pass
                raise

            entry.stack = stack
            entry.session = session
            entry.fingerprint = spec.fingerprint
            entry.last_used = time.monotonic()
            return session

    async def _call_async(
        self,
        spec: ServerSpec,
        fn: Callable[[Any], Awaitable[Any]],
        *,
        timeout: float,
        handshake_timeout: float,
    ) -> Any:
        entry = self._entries.get(spec.name)
        if entry is None:
            entry = _PooledEntry(name=spec.name)
            self._entries[spec.name] = entry

        last_exc: BaseException | None = None
        for attempt in range(2):
            session = await self._get_or_connect(entry, spec, handshake_timeout)
            entry.in_flight += 1
            entry.last_used = time.monotonic()
            try:
                result = await asyncio.wait_for(fn(session), timeout=timeout)
                entry.last_used = time.monotonic()
                return result
            except BaseException as exc:
                last_exc = exc
                if attempt == 0 and _is_transport_error(exc):
                    async with entry.lock:
                        if entry.session is session:
                            await self._close_entry_locked(entry)
                    continue
                if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
                    # Evict potentially wedged session on timeout so next call gets a clean pipe
                    async with entry.lock:
                        if entry.session is session:
                            await self._close_entry_locked(entry)
                raise
            finally:
                entry.in_flight = max(0, entry.in_flight - 1)
                entry.last_used = time.monotonic()
        assert last_exc is not None
        raise last_exc

    def execute(
        self,
        spec: ServerSpec,
        fn: Callable[[Any], Awaitable[Any]],
        *,
        timeout: float = DEFAULT_TOOL_TIMEOUT,
        handshake_timeout: float | None = None,
    ) -> Any:
        """Run *fn(session)* on the pooled server session synchronously from any thread."""
        loop = self._ensure_loop()
        hs_timeout = self.handshake_timeout if handshake_timeout is None else max(1.0, float(handshake_timeout))
        call_timeout = max(1.0, float(timeout))
        fut = asyncio.run_coroutine_threadsafe(
            self._call_async(spec, fn, timeout=call_timeout, handshake_timeout=hs_timeout),
            loop,
        )
        # Outer wait allows handshake + one-shot reconnect + tool timeout headroom
        outer_timeout = (hs_timeout * 2.0) + call_timeout + 10.0
        return fut.result(timeout=outer_timeout)

    def gather(
        self,
        specs: Iterable[ServerSpec],
        fn_factory: Callable[[ServerSpec], Callable[[Any], Awaitable[Any]]],
        *,
        timeout: float = DEFAULT_TOOL_TIMEOUT,
        handshake_timeout: float | None = None,
    ) -> list[Any]:
        """Run *fn_factory(spec)* across multiple servers in parallel via ``asyncio.gather``."""
        spec_list = list(specs)
        if not spec_list:
            return []
        loop = self._ensure_loop()
        hs_timeout = self.handshake_timeout if handshake_timeout is None else max(1.0, float(handshake_timeout))
        call_timeout = max(1.0, float(timeout))

        async def _run_all() -> list[Any]:
            coros = [
                self._call_async(
                    spec,
                    fn_factory(spec),
                    timeout=call_timeout,
                    handshake_timeout=hs_timeout,
                )
                for spec in spec_list
            ]
            return list(await asyncio.gather(*coros, return_exceptions=True))

        fut = asyncio.run_coroutine_threadsafe(_run_all(), loop)
        outer_timeout = (hs_timeout * 2.0) + call_timeout + 15.0
        return fut.result(timeout=outer_timeout)

    def invalidate(self, name: str | None = None) -> None:
        """Close and evict a specific server session or all pooled sessions."""
        loop = self._loop
        if loop is None or not loop.is_running():
            return

        async def _evict() -> None:
            targets = [self._entries[name]] if (name and name in self._entries) else list(self._entries.values())
            for entry in targets:
                async with entry.lock:
                    await self._close_entry_locked(entry)

        fut = asyncio.run_coroutine_threadsafe(_evict(), loop)
        try:
            fut.result(timeout=10.0)
        except Exception:
            pass

    def close_all(self) -> None:
        """Shut down all pooled sessions and stop the background event loop."""
        with self._init_lock:
            self._closing = True
            loop = self._loop
            thread = self._thread
        if loop is None or not loop.is_running():
            return

        async def _shutdown() -> None:
            if self._reaper_task is not None and not self._reaper_task.done():
                self._reaper_task.cancel()
            for entry in list(self._entries.values()):
                async with entry.lock:
                    await self._close_entry_locked(entry)
            self._entries.clear()

        try:
            fut = asyncio.run_coroutine_threadsafe(_shutdown(), loop)
            fut.result(timeout=10.0)
        except Exception:
            pass
        try:
            loop.call_soon_threadsafe(loop.stop)
        except Exception:
            pass
        if thread is not None and thread.is_alive():
            thread.join(timeout=3.0)
        with self._init_lock:
            self._loop = None
            self._thread = None


_POOL_LOCK = threading.Lock()
_DEFAULT_POOL: MCPConnectionPool | None = None


def get_mcp_pool() -> MCPConnectionPool:
    """Return the process-wide singleton ``MCPConnectionPool``."""
    global _DEFAULT_POOL
    with _POOL_LOCK:
        if _DEFAULT_POOL is None:
            _DEFAULT_POOL = MCPConnectionPool()
            atexit.register(_DEFAULT_POOL.close_all)
        return _DEFAULT_POOL
