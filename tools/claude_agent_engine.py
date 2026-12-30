"""Claude Agent SDK engine for Nix Agent 2 (Primary & Sole Background Agent).

Runs the official Claude Agent SDK (``claude-agent-sdk``) inside the Nix Agent
backend.  The SDK drives the Claude Code CLI, which provides the full agent
loop, built-in tool permissions, sessions, hooks, subagents and MCP support.

Enhancements:
- **CoALA Memory Bank**: In-process MCP tools (``memory_recall``, ``memory_store``,
  ``memory_invalidate``, ``memory_context``) backed by ``agent.memory_fts.UnifiedCoalaMemory``,
  plus automatic 3-layer cache-stable memory prefix injection before every turn.
- **Brain & Intelligence**: ``think_plan`` (persistent per-session plan & hypotheses),
  ``reflect_trace`` (episodic/procedural learning), and ``verify_change``
  (deterministic syntax & JSON validation).
- **Enhanced Tool Calling & Safety**: Workspace-scoped Nix tools with structured
  error recovery hints, secret-scrubbed CLI environment, real ISO audit timestamps,
  and specialized subagents (``researcher``, ``coder``, ``verifier``, ``architect``).

Built-in file/shell tools remain denied so every action goes through Nix policy.
"""

from __future__ import annotations

import asyncio
import datetime
import json
import os
import py_compile
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

# Populated by tools/server.py before each run.
_DEPS: dict[str, Any] = {}


def configure(deps: dict[str, Any]) -> None:
    _DEPS.clear()
    _DEPS.update(deps)


def _d(name: str) -> Any:
    return _DEPS[name]


_SESSIONS: dict[str, str] = {}
_PLANS: dict[str, dict[str, Any]] = {}


def _cli_path() -> str:
    return os.environ.get("NIX_CLAUDE_CLI", r"C:\Users\amr22\.local\bin\claude")


def _cli_model() -> str:
    return os.environ.get("NIX_CLAUDE_CLI_MODEL", "claude-sonnet-5")


def _settings_path() -> str:
    return os.path.join(os.path.expanduser("~"), ".claude", "nix-agent-settings.json")


def _get_memory():
    """Return the shared UnifiedCoalaMemory instance (best-effort)."""
    try:
        from agent.memory_fts import get_unified_memory

        return get_unified_memory()
    except Exception:
        return None


def _build_safe_env() -> dict[str, str]:
    """Build a secret-scrubbed env for Claude CLI while keeping required runtime vars."""
    try:
        from agent.adk_engine.guardrails import build_zero_credential_env

        env = build_zero_credential_env(dict(os.environ))
    except Exception:
        safe_keys = {
            "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP",
            "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA",
            "PROGRAMFILES", "PROGRAMFILES(X86)", "LANG", "LC_ALL", "TERM",
            "PYTHONPATH", "VIRTUAL_ENV", "CONDA_PREFIX", "NODE_PATH",
        }
        env = {k: v for k, v in os.environ.items() if k.upper() in safe_keys}

    env.update(
        {
            "ANTHROPIC_BASE_URL": os.environ.get("NIX_ANTHROPIC_BASE_URL", "http://127.0.0.1:8646"),
            "ANTHROPIC_API_KEY": "nix-agent",
            "ANTHROPIC_AUTH_TOKEN": "nix-agent",
            "ANTHROPIC_MODEL": _cli_model(),
            "ANTHROPIC_DEFAULT_SONNET_MODEL": _cli_model(),
            "ANTHROPIC_DEFAULT_OPUS_MODEL": _cli_model(),
            "ANTHROPIC_DEFAULT_HAIKU_MODEL": _cli_model(),
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "CLAUDE_CODE_ATTRIBUTION_HEADER": "0",
            "MCP_TOOL_TIMEOUT": "3600000",  # final renders take a while
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
        }
    )
    return env


def _ensure_settings() -> str | None:
    """Write a Claude Code settings file that points at the local bridge."""
    path = _settings_path()
    if os.path.exists(path):
        return path
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        payload = {
            "env": {
                "ANTHROPIC_BASE_URL": os.environ.get("NIX_ANTHROPIC_BASE_URL", "http://127.0.0.1:8646"),
                "ANTHROPIC_API_KEY": "nix-agent",
                "ANTHROPIC_AUTH_TOKEN": "nix-agent",
                "ANTHROPIC_MODEL": _cli_model(),
                "ANTHROPIC_DEFAULT_SONNET_MODEL": _cli_model(),
                "ANTHROPIC_DEFAULT_OPUS_MODEL": _cli_model(),
                "ANTHROPIC_DEFAULT_HAIKU_MODEL": _cli_model(),
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
                "CLAUDE_CODE_ATTRIBUTION_HEADER": "0",
            }
        }
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)
        return path
    except Exception:
        return None


def _resolve_workspace_path(rel_or_abs: str) -> Path:
    ws = Path(str(_DEPS.get("workspace") or ".")).resolve()
    raw = Path(str(rel_or_abs or ".")).expanduser()
    resolved = raw.resolve() if raw.is_absolute() else (ws / raw).resolve()
    try:
        resolved.relative_to(ws)
    except ValueError as exc:
        raise PermissionError(f"Path escapes workspace boundary: {rel_or_abs}") from exc
    return resolved


def _json_result(payload: Any) -> dict[str, Any]:
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, indent=2)
    return {"content": [{"type": "text", "text": text}]}


def _format_tool_error(name: str, exc: Exception) -> str:
    msg = str(exc)
    hint = ""
    low = msg.lower()
    if "not found" in low or "no such file" in low:
        hint = "Hint: verify the path with glob_files or list_dir first."
    elif "old_text" in low or "match" in low:
        hint = "Hint: re-read the file with read_file to copy exact whitespace/context."
    elif "permission" in low or "escape" in low:
        hint = "Hint: keep paths inside the active workspace or request approval."
    elif "timeout" in low:
        hint = "Hint: narrow the command scope or run long tasks with background=true."
    return f"tool error ({name}): {msg}" + (f"\n{hint}" if hint else "")


def _tool(name: str, description: str, schema: dict, cid: str):
    from claude_agent_sdk import tool

    @tool(name, description, schema)
    async def _run(args: dict):
        clean = {k: v for k, v in (args or {}).items() if v is not None and v != ""}
        try:
            result = _d("execute_tool")(name, clean, cid)
        except Exception as exc:  # noqa: BLE001
            result = _format_tool_error(name, exc)
        return {"content": [{"type": "text", "text": str(result)}]}

    return _run


def _local_tool(name: str, description: str, schema: dict, handler):
    from claude_agent_sdk import tool

    @tool(name, description, schema)
    async def _run(args: dict):
        try:
            # off the event loop: renders and helper calls can take minutes
            out = await asyncio.to_thread(handler, args or {})
            return _json_result(out)
        except Exception as exc:  # noqa: BLE001
            return {"content": [{"type": "text", "text": _format_tool_error(name, exc)}]}

    return _run


def _build_memory_and_brain_tools(cid: str) -> list:
    """Build CoALA Memory Bank, Brain/Planning, and Verification MCP tools."""

    def _memory_recall(args: dict) -> dict[str, Any]:
        mem = _get_memory()
        if mem is None:
            return {"ok": False, "error": "UnifiedCoalaMemory unavailable"}
        query = str(args.get("query") or "").strip()
        tier = str(args.get("tier") or "").strip().lower() or None
        namespace = str(args.get("namespace") or "").strip() or None
        limit = max(1, min(int(args.get("limit") or 8), 25))
        min_conf = float(args.get("min_confidence") if args.get("min_confidence") is not None else 0.0)
        hits = mem.search(query, tier=tier, namespace=namespace, limit=limit, min_confidence=min_conf)
        return {"ok": True, "count": len(hits), "results": hits}

    def _memory_store(args: dict) -> dict[str, Any]:
        mem = _get_memory()
        if mem is None:
            return {"ok": False, "error": "UnifiedCoalaMemory unavailable"}
        tier = str(args.get("tier") or "semantic").strip().lower()
        if tier not in ("episodic", "semantic", "procedural"):
            return {"ok": False, "error": f"Invalid tier '{tier}'. Use episodic, semantic, or procedural."}
        key = str(args.get("key") or "").strip()
        content = str(args.get("content") or "").strip()
        if not key or not content:
            return {"ok": False, "error": "Both 'key' and 'content' are required."}
        namespace = str(args.get("namespace") or "global").strip() or "global"
        confidence = max(0.0, min(1.0, float(args.get("confidence") if args.get("confidence") is not None else 0.85)))
        tags = args.get("tags") if isinstance(args.get("tags"), list) else []
        rec = mem.upsert(
            tier=tier,
            key=key,
            content=content,
            namespace=namespace,
            confidence=confidence,
            tags=tags,
            provenance=f"claude_agent_sdk:{cid[:8]}",
        )
        return {"ok": True, "stored": rec}

    def _memory_invalidate(args: dict) -> dict[str, Any]:
        mem = _get_memory()
        if mem is None:
            return {"ok": False, "error": "UnifiedCoalaMemory unavailable"}
        key = str(args.get("key") or "").strip()
        tier = str(args.get("tier") or "").strip().lower() or None
        namespace = str(args.get("namespace") or "").strip() or None
        if not key:
            return {"ok": False, "error": "'key' is required."}
        count = mem.invalidate(key=key, tier=tier, namespace=namespace)
        return {"ok": True, "invalidated": count, "key": key}

    def _memory_context(args: dict) -> dict[str, Any]:
        mem = _get_memory()
        if mem is None:
            return {"ok": False, "error": "UnifiedCoalaMemory unavailable"}
        active_paths = args.get("active_paths") if isinstance(args.get("active_paths"), list) else []
        query = str(args.get("query") or "").strip()
        namespace = str(args.get("namespace") or "global").strip() or "global"
        max_chars = max(400, min(int(args.get("max_chars") or 3600), 12000))
        ws = _DEPS.get("workspace")
        block = mem.compile_cache_stable_blocks(
            workspace=ws,
            active_paths=[str(p) for p in active_paths],
            session_id=cid,
            query=query,
            namespace=namespace,
            max_chars=max_chars,
        )
        # Lightweight best-effort summary of copied Aether brain/skills/config.
        aether: dict[str, Any] = {}
        try:
            repo_root = Path(__file__).resolve().parent.parent
            brain_dir = repo_root / "agent" / "aether_brain"
            if brain_dir.is_dir():
                aether["brain_modules"] = sorted(
                    p.stem for p in brain_dir.glob("*.py") if p.name != "__init__.py"
                )
            skills_dir = repo_root / "agent" / "aether_knowledge" / "skills"
            if skills_dir.is_dir():
                aether["skills"] = sorted(
                    p.name for p in skills_dir.iterdir() if p.name != "__init__.py" and p.name != "__pycache__"
                )
            models_cfg = repo_root / "data" / "aether_models_config.json"
            if models_cfg.is_file():
                aether["models_config"] = "data/aether_models_config.json"
            mem_db = repo_root / "data" / "aether_memory.db"
            if mem_db.is_file():
                aether["memory_db"] = "data/aether_memory.db"
        except Exception:
            aether = {}
        result: dict[str, Any] = {"ok": True, **block}
        if aether:
            result["aether"] = aether
        return result

    def _think_plan(args: dict) -> dict[str, Any]:
        goal = str(args.get("goal") or "").strip()
        steps = args.get("steps") if isinstance(args.get("steps"), list) else []
        risks = args.get("risks") if isinstance(args.get("risks"), list) else []
        status = str(args.get("status") or "active").strip()
        plan = {
            "goal": goal,
            "steps": [str(s) for s in steps],
            "risks": [str(r) for r in risks],
            "status": status,
            "updated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        }
        _PLANS[cid] = plan
        emit = _DEPS.get("emit")
        if callable(emit):
            emit("phase", {"phase": "planning", "plan": plan})
        return {"ok": True, "plan": plan}

    def _reflect_trace(args: dict) -> dict[str, Any]:
        mem = _get_memory()
        summary = str(args.get("summary") or "").strip()
        outcome = str(args.get("outcome") or "success").strip().lower()
        lesson = str(args.get("lesson") or "").strip()
        if not summary:
            return {"ok": False, "error": "'summary' is required."}
        stored = []
        if mem is not None:
            key = f"trace:{datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
            stored.append(
                mem.upsert(
                    tier="episodic",
                    key=key,
                    content=f"[{outcome}] {summary}" + (f" | Lesson: {lesson}" if lesson else ""),
                    namespace=str(args.get("namespace") or "global"),
                    confidence=0.9 if outcome == "success" else 0.75,
                    tags=["trace", outcome],
                    provenance=f"claude_agent_sdk:{cid[:8]}",
                )
            )
            if lesson:
                stored.append(
                    mem.upsert(
                        tier="procedural",
                        key=f"lesson:{uuid.uuid4().hex[:10]}",
                        content=lesson,
                        namespace=str(args.get("namespace") or "global"),
                        confidence=0.85,
                        tags=["lesson", "playbook"],
                        provenance=f"claude_agent_sdk:{cid[:8]}",
                    )
                )
        return {"ok": True, "recorded": len(stored), "outcome": outcome}

    def _verify_change(args: dict) -> dict[str, Any]:
        target = str(args.get("path") or "").strip()
        if not target:
            return {"ok": False, "error": "'path' is required."}
        p = _resolve_workspace_path(target)
        if not p.exists() or not p.is_file():
            return {"ok": False, "error": f"File not found: {target}"}
        suffix = p.suffix.lower()
        if suffix == ".py":
            try:
                py_compile.compile(str(p), doraise=True)
                return {"ok": True, "check": "py_compile", "path": str(p)}
            except py_compile.PyCompileError as exc:
                return {"ok": False, "check": "py_compile", "path": str(p), "error": str(exc)}
        if suffix == ".json":
            try:
                json.loads(p.read_text(encoding="utf-8"))
                return {"ok": True, "check": "json.loads", "path": str(p)}
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "check": "json.loads", "path": str(p), "error": str(exc)}
        if suffix in (".js", ".mjs", ".cjs"):
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.run(
                ["node", "--check", str(p)],
                capture_output=True,
                text=True,
                timeout=15,
                creationflags=flags,
            )
            return {
                "ok": proc.returncode == 0,
                "check": "node --check",
                "path": str(p),
                "error": (proc.stderr or proc.stdout).strip()[:1000] if proc.returncode else "",
            }
        return {"ok": True, "check": "exists", "path": str(p), "bytes": p.stat().st_size}

    return [
        _local_tool(
            "memory_recall",
            "Search the unified CoALA Memory Bank (FTS5 + AND/OR hybrid + confidence + recency decay) across episodic, semantic, and procedural tiers.",
            {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Natural-language search query."},
                    "tier": {"type": "string", "enum": ["episodic", "semantic", "procedural"]},
                    "namespace": {"type": "string"},
                    "limit": {"type": "integer"},
                    "min_confidence": {"type": "number"},
                },
                "required": ["query"],
            },
            _memory_recall,
        ),
        _local_tool(
            "memory_store",
            "Persist a durable fact (semantic), execution trace (episodic), or verified playbook/recipe (procedural) into the CoALA Memory Bank.",
            {
                "type": "object",
                "properties": {
                    "tier": {"type": "string", "enum": ["episodic", "semantic", "procedural"]},
                    "key": {"type": "string", "description": "Short unique memory key (e.g. 'arch/port_policy')."},
                    "content": {"type": "string", "description": "Concise, durable memory content."},
                    "namespace": {"type": "string"},
                    "confidence": {"type": "number"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["key", "content"],
            },
            _memory_store,
        ),
        _local_tool(
            "memory_invalidate",
            "Invalidate/supersede an obsolete memory key so it no longer pollutes active recall.",
            {
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "tier": {"type": "string", "enum": ["episodic", "semantic", "procedural"]},
                    "namespace": {"type": "string"},
                },
                "required": ["key"],
            },
            _memory_invalidate,
        ),
        _local_tool(
            "memory_context",
            "Compile the 3-layer cache-stable memory prefix (static invariants + path-scoped .nix/rules/*.md + dynamic recalls) for the given active file paths.",
            {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "active_paths": {"type": "array", "items": {"type": "string"}},
                    "namespace": {"type": "string"},
                    "max_chars": {"type": "integer"},
                },
                "required": [],
            },
            _memory_context,
        ),
        _local_tool(
            "think_plan",
            "Record a structured execution plan (goal, ordered steps, risks) for the current task and stream it to the UI.",
            {
                "type": "object",
                "properties": {
                    "goal": {"type": "string"},
                    "steps": {"type": "array", "items": {"type": "string"}},
                    "risks": {"type": "array", "items": {"type": "string"}},
                    "status": {"type": "string", "enum": ["active", "verifying", "completed", "blocked"]},
                },
                "required": ["goal", "steps"],
            },
            _think_plan,
        ),
        _local_tool(
            "reflect_trace",
            "Save an episodic outcome reflection and optional reusable procedural lesson into the Memory Bank after completing or failing a task.",
            {
                "type": "object",
                "properties": {
                    "summary": {"type": "string"},
                    "outcome": {"type": "string", "enum": ["success", "partial", "failure"]},
                    "lesson": {"type": "string"},
                    "namespace": {"type": "string"},
                },
                "required": ["summary"],
            },
            _reflect_trace,
        ),
        _local_tool(
            "verify_change",
            "Run deterministic syntax/format verification on a workspace file (py_compile for .py, node --check for .js, json.loads for .json).",
            {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
            _verify_change,
        ),
    ]


# Small models default to bash syntax; on Windows the command runs in cmd.exe.
_SHELL_NOTE = (
    "The shell is Windows cmd.exe: chain with && (never ;), and there is no head, tail, grep, ls or pwd. "
    "Use read_file, search and list_dir instead. If a command fails twice, change approach."
    if os.name == "nt" else "The shell is POSIX sh. If a command fails twice, change approach."
)


def _build_tools(cid: str) -> list:
    workspace_tools = [
        _tool(
            "list_dir",
            "List files and folders in a workspace directory.",
            {"type": "object", "properties": {"path": {"type": "string", "description": "Directory path, default '.'"}}, "required": []},
            cid,
        ),
        _tool(
            "glob_files",
            "Find files matching a glob pattern such as '**/*.py'.",
            {"type": "object", "properties": {"pattern": {"type": "string"}, "path": {"type": "string"}}, "required": ["pattern"]},
            cid,
        ),
        _tool(
            "read_file",
            "Read a UTF-8 text file from the workspace (supports start/end line range).",
            {"type": "object", "properties": {"path": {"type": "string"}, "start": {"type": "integer"}, "end": {"type": "integer"}}, "required": ["path"]},
            cid,
        ),
        _tool(
            "search",
            "Regex/substring search across workspace text files. Returns path:line:text.",
            {"type": "object", "properties": {"pattern": {"type": "string"}, "path": {"type": "string"}}, "required": ["pattern"]},
            cid,
        ),
        _tool(
            "edit_file",
            "Apply a surgical search-and-replace edit to an existing workspace file.",
            {"type": "object", "properties": {"path": {"type": "string"}, "old_text": {"type": "string"}, "new_text": {"type": "string"}, "replace_all": {"type": "boolean"}}, "required": ["path", "old_text", "new_text"]},
            cid,
        ),
        _tool(
            "write_file",
            "Create or completely overwrite a workspace file.",
            {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]},
            cid,
        ),
        _tool(
            "run_command",
            "Run a shell command in the workspace or an authorized directory. Use background=true for long-running processes. " + _SHELL_NOTE,
            {"type": "object", "properties": {"command": {"type": "string"}, "cwd": {"type": "string"}, "timeout": {"type": "integer"}, "background": {"type": "boolean"}, "label": {"type": "string"}}, "required": ["command"]},
            cid,
        ),
    ]
    return workspace_tools + _build_memory_and_brain_tools(cid) + _build_studio_tools() + _build_helper_tools(cid)


def _build_helper_tools(cid: str) -> list:
    """Antigravity and Gemini do reading, research and drafts on their own quotas."""
    tools_dir = str(Path(__file__).resolve().parent)
    if tools_dir not in sys.path:
        sys.path.append(tools_dir)
    import helpers

    schema = {"type": "object", "properties": {"prompt": {"type": "string"}}, "required": ["prompt"]}
    return [
        _local_tool(
            "ask_antigravity",
            "Delegate research, reading the workspace, review or a first draft to the Antigravity agent "
            "(read-only). Give all needed context in the prompt. Check its answer before relying on it.",
            schema,
            lambda a: helpers.ask_antigravity(str(a.get("prompt") or ""), cid, str(_DEPS.get("workspace") or "") or None),
        ),
        _local_tool(
            "ask_gemini",
            "Run a read-only Gemini app Task (Neon model) attached to the workspace folder: research, review, "
            "ideas or copywriting. It takes over the Gemini window for a few minutes. "
            "Check its answer before relying on it.",
            schema,
            lambda a: helpers.ask_gemini(str(a.get("prompt") or ""), cid, str(_DEPS.get("workspace") or "") or None),
        ),
    ]


# ---------------------------------------------------------------- motion and reel studios
_tools_dir = str(Path(__file__).resolve().parent)
if _tools_dir not in sys.path:
    sys.path.append(_tools_dir)
import studios  # noqa: E402

_AE_APPROVED: set[str] = set()  # conversations where the user allowed After Effects changes
_AE_READ_ONLY = ("get-", "see-", "list-", "audit-", "check-", "ping", "search-")


def _inside_workspace(value: str) -> Path:
    ws = Path(str(_DEPS.get("workspace") or ".")).resolve()
    path = (ws / str(value)).resolve()
    if not path.is_relative_to(ws):
        raise ValueError(f"{value} is outside the workspace")
    return path


def _build_studio_tools() -> list:
    tools_dir = str(Path(__file__).resolve().parent)
    if tools_dir not in sys.path:
        sys.path.append(tools_dir)
    from motion_studio import runner

    def film(args: dict) -> dict:
        spec = _inside_workspace(args.get("spec_path") or "film.json")
        out = _inside_workspace(args.get("out_dir") or str(spec.parent / "out"))
        return runner.render_film(spec, out, str(args.get("mode") or "check"), env=_build_safe_env())

    def script(args: dict) -> dict:
        path = _inside_workspace(args.get("script_path") or "")
        return runner.run_script(path, args.get("args"), env=_build_safe_env())

    return [
        _local_tool(
            "blender_film",
            "Build and render a movie from a JSON shot list with headless Blender. Always run mode=check first, "
            "fix every warning, then preview, then final.",
            {"type": "object", "properties": {"spec_path": {"type": "string"}, "out_dir": {"type": "string"},
                                             "mode": {"type": "string", "enum": ["check", "preview", "final"]}},
             "required": ["spec_path", "mode"]},
            film,
        ),
        _local_tool(
            "blender_script",
            "Run a custom Blender Python (bpy) script from the workspace in headless Blender; returns the log tail.",
            {"type": "object", "properties": {"script_path": {"type": "string"},
                                             "args": {"type": "array", "items": {"type": "string"}}},
             "required": ["script_path"]},
            script,
        ),
    ]


_BUILTIN_DENY = {
    "Read", "Write", "Edit", "Bash", "Glob", "Grep", "WebSearch", "WebFetch",
    "NotebookEdit", "KillShell",
}


def _build_agents() -> dict:
    from claude_agent_sdk import AgentDefinition

    read_tools = [
        "mcp__nix__read_file",
        "mcp__nix__glob_files",
        "mcp__nix__search",
        "mcp__nix__list_dir",
        "mcp__nix__memory_recall",
        "mcp__nix__memory_context",
    ]
    verify_tools = read_tools + ["mcp__nix__verify_change", "mcp__nix__reflect_trace"]
    architect_tools = read_tools + ["mcp__nix__think_plan", "mcp__nix__memory_store", "Task"]
    coder_tools = [
        "mcp__nix__read_file",
        "mcp__nix__glob_files",
        "mcp__nix__search",
        "mcp__nix__list_dir",
        "mcp__nix__edit_file",
        "mcp__nix__write_file",
        "mcp__nix__run_command",
        "mcp__nix__verify_change",
        "mcp__nix__memory_recall",
        "mcp__nix__memory_store",
        "mcp__nix__reflect_trace",
        "Task",
    ]
    return {
        "motion_director": AgentDefinition(
            description="Specialist for motion graphics, Blender 3D scenes and animated films.",
            prompt=studios.read("motion_studio") or "You are a motion graphics and Blender specialist.",
            tools=coder_tools + ["mcp__nix__blender_film", "mcp__nix__blender_script"],
            mcpServers=["nix"],
            model=_cli_model(),
            permissionMode="default",
        ),
        "reel_director": AgentDefinition(
            description="Specialist for vertical social reels built in After Effects.",
            prompt=studios.read("reel_studio") or "You are an After Effects reel specialist.",
            tools=None,  # needs the After Effects server's tools as well as the Nix ones
            mcpServers=["nix", "after-effects"] if studios.after_effects_server() else ["nix"],
            model=_cli_model(),
            permissionMode="default",
        ),
        "researcher": AgentDefinition(
            description="Read-only research & memory recall subagent.",
            prompt=(
                "You are a read-only research subagent. Start by checking mcp__nix__memory_recall "
                "for prior context, then verify directly with mcp__nix__read_file, glob_files, and search. "
                "Do not modify files or run commands. Return a concise, evidence-based summary."
            ),
            tools=read_tools + ["Task"],
            mcpServers=["nix"],
            model=_cli_model(),
            permissionMode="plan",
        ),
        "architect": AgentDefinition(
            description="Planning, system design, and memory-bank synthesis subagent.",
            prompt=(
                "You are the architecture subagent. Use mcp__nix__memory_context and read-only tools "
                "to map dependencies and risks, then call mcp__nix__think_plan with a crisp step-by-step plan. "
                "Store durable architectural decisions with mcp__nix__memory_store."
            ),
            tools=architect_tools,
            mcpServers=["nix"],
            model=_cli_model(),
            permissionMode="plan",
        ),
        "coder": AgentDefinition(
            description="Surgical implementation subagent with automatic syntax verification.",
            prompt=(
                "You are an implementation subagent. Read target files first, apply minimal surgical edits "
                "with mcp__nix__edit_file/write_file, then ALWAYS run mcp__nix__verify_change on every edited file. "
                "Record key lessons with mcp__nix__reflect_trace when solving non-trivial bugs."
            ),
            tools=coder_tools,
            mcpServers=["nix"],
            model=_cli_model(),
            permissionMode="default",
        ),
        "verifier": AgentDefinition(
            description="Read-only QA and syntax verification subagent.",
            prompt=(
                "You are a QA verification subagent. Inspect changed files with read_file/search and "
                "run mcp__nix__verify_change. Report concrete defects or confirm verification passed, "
                "then call mcp__nix__reflect_trace to record the outcome."
            ),
            tools=verify_tools,
            mcpServers=["nix"],
            model=_cli_model(),
            permissionMode="plan",
        ),
    }


def _permission_decision(tool_name: str, tool_input: dict, read_only: bool, perm_mode: str, auto_approve: bool, preset: str):
    check = _d("permission_check")
    return check(perm_mode, auto_approve, preset, tool_name, tool_input, read_only)


async def _can_use_tool(tool_name: str, tool_input: dict, context):
    read_only = bool(_DEPS.get("read_only"))
    perm_mode = str(_DEPS.get("perm_mode") or "default")
    auto_approve = bool(_DEPS.get("auto_approve"))
    preset = str(_DEPS.get("preset") or "default")
    cid = str(_DEPS.get("cid") or "")

    # Subagent/delegation stays available; file/shell built-ins are denied so
    # every action goes through the Nix MCP tools and policy.
    if tool_name in ("Task", "Agent", "SendMessage"):
        from claude_agent_sdk import PermissionResultAllow

        return PermissionResultAllow()

    if tool_name.startswith("mcp__after-effects__"):
        return await _after_effects_permission(tool_name, tool_input, context)

    if tool_name in _BUILTIN_DENY:
        from claude_agent_sdk import PermissionResultDeny

        return PermissionResultDeny(
            message=f"Built-in tool '{tool_name}' is disabled in Nix Agent 2. Use the equivalent mcp__nix__ tool instead.",
            interrupt=True,
        )

    if not tool_name.startswith("mcp__nix__"):
        from claude_agent_sdk import PermissionResultAllow

        return PermissionResultAllow()

    base = tool_name.split("__")[-1]
    # Memory read, planning, reflection, and syntax verification are non-destructive brain primitives.
    if base in ("memory_recall", "memory_context", "think_plan", "verify_change"):
        from claude_agent_sdk import PermissionResultAllow

        return PermissionResultAllow()
    if base in ("memory_store", "memory_invalidate", "reflect_trace"):
        from claude_agent_sdk import PermissionResultAllow

        return PermissionResultAllow()

    decision, reason = _permission_decision(base, tool_input or {}, read_only, perm_mode, auto_approve, preset)
    if decision == "deny":
        from claude_agent_sdk import PermissionResultDeny

        return PermissionResultDeny(message=reason or "tool call blocked by policy", interrupt=True)

    if decision == "ask":
        from claude_agent_sdk import PermissionResultAllow, PermissionResultDeny

        emit = _DEPS.get("emit")
        aid = str(getattr(context, "tool_use_id", None) or f"mcp_{uuid.uuid4().hex[:12]}")
        if emit:
            emit(
                "approval",
                {
                    "id": aid,
                    "name": base,
                    "args": tool_input or {},
                    "summary": reason or str((tool_input or {}).get("path") or (tool_input or {}).get("command") or ""),
                },
            )
            emit("phase", {"phase": "pausing", "tool": "approval"})
        approved = await asyncio.to_thread(_d("wait_approval"), cid, aid)
        if not approved:
            return PermissionResultDeny(message="user declined this action", interrupt=True)
        return PermissionResultAllow()

    from claude_agent_sdk import PermissionResultAllow

    return PermissionResultAllow()


async def _after_effects_permission(tool_name: str, tool_input: dict, context):
    """Reading is free; the first change in a conversation asks (per the permission mode)."""
    from claude_agent_sdk import PermissionResultAllow, PermissionResultDeny

    cid = str(_DEPS.get("cid") or "")
    name = tool_name.split("__")[-1]
    if name.startswith(_AE_READ_ONLY):
        return PermissionResultAllow()
    if _DEPS.get("read_only"):
        return PermissionResultDeny(message="read-only mode: After Effects was not changed")
    if cid in _AE_APPROVED:
        return PermissionResultAllow()
    decision, reason = _permission_decision(
        "after_effects", tool_input or {}, False, str(_DEPS.get("perm_mode") or "default"),
        bool(_DEPS.get("auto_approve")), str(_DEPS.get("preset") or "default"))
    if decision == "deny":
        return PermissionResultDeny(message=reason or "blocked by policy")
    if decision == "ask":
        emit = _DEPS.get("emit")
        aid = str(getattr(context, "tool_use_id", None) or f"ae_{uuid.uuid4().hex[:12]}")
        if emit:
            emit("approval", {"id": aid, "name": f"After Effects changes ({name}, then the rest of this chat)",
                              "args": tool_input or {}, "summary": name})
            emit("phase", {"phase": "pausing", "tool": "approval"})
        if not await asyncio.to_thread(_d("wait_approval"), cid, aid):
            return PermissionResultDeny(message="user declined After Effects changes", interrupt=True)
    _AE_APPROVED.add(cid)
    return PermissionResultAllow()


async def _audit_hook(input_data: dict, tool_use_id: str | None, context):
    try:
        path = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "nix_agent_claude_events.jsonl")
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(
                json.dumps(
                    {
                        "event": "post_tool_use",
                        "tool": (input_data or {}).get("tool_name"),
                        "tool_use_id": tool_use_id,
                        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
    except Exception:
        pass
    return {}


def _extract_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                if block.get("type") == "text":
                    parts.append(str(block.get("text", "")))
                elif block.get("type") == "tool_result":
                    c = block.get("content")
                    if isinstance(c, str):
                        parts.append(c)
                    elif isinstance(c, list):
                        for b in c:
                            if isinstance(b, dict) and b.get("type") == "text":
                                parts.append(str(b.get("text", "")))
            elif hasattr(block, "text"):
                parts.append(str(block.text))
        return "".join(parts)
    return ""


def _permission_mode(perm_mode: str, read_only: bool) -> str:
    if read_only or perm_mode == "plan":
        return "plan"
    if perm_mode == "turbo":
        return "bypassPermissions"
    if perm_mode == "auto":
        return "auto"
    return "default"


def _effort_value(effort: str) -> str:
    return {
        "Low": "low",
        "Medium": "medium",
        "High": "high",
        "Extra High": "xhigh",
    }.get(effort, "high")


def _build_prompt(message: str, slash_spec: dict | None, context_files: list[str] | None) -> str:
    parts = []
    if slash_spec and slash_spec.get("directive"):
        parts.append(str(slash_spec["directive"]))
    if slash_spec and slash_spec.get("body"):
        parts.append(str(slash_spec["body"]))
    parts.append(message)
    if context_files:
        ctx = [f"- {cf}" for cf in context_files if isinstance(cf, str) and cf.strip()]
        if ctx:
            parts.append("[Attached Context Files]\n" + "\n".join(ctx))
    return "\n\n".join(parts)


def _compile_memory_prefix(cid: str, message: str, context_files: list[str] | None) -> str:
    mem = _get_memory()
    if mem is None:
        return ""
    try:
        ws = _DEPS.get("workspace")
        block = mem.compile_cache_stable_blocks(
            workspace=ws,
            active_paths=[p for p in (context_files or []) if isinstance(p, str)],
            session_id=cid,
            query=message[:300],
            namespace="global",
            max_chars=3200,
        )
        return str(block.get("combined") or "").strip()
    except Exception:
        return ""


def _mcp_servers(nix_server, prompt: str) -> dict:
    servers = {"nix": nix_server}
    after_effects = studios.after_effects_server() if "reel_studio" in studios.wanted(prompt) else None
    if after_effects:
        servers["after-effects"] = after_effects
    return servers


async def _run_async(
    cid: str,
    prompt: str,
    emit,
    read_only: bool,
    effort: str,
    max_turns: int,
    session_id: str | None,
    system_prompt: str,
) -> None:
    from claude_agent_sdk import ClaudeAgentOptions, HookMatcher, create_sdk_mcp_server, query

    started = time.time()
    text_parts: list[str] = []
    tool_names: dict[str, str] = {}
    tool_inputs: dict[str, str] = {}
    tool_order: list[str] = []
    block_at_index: dict[int, str] = {}
    usage: dict = {}
    tool_count = 0
    final_text = ""

    options = ClaudeAgentOptions(
        model=_cli_model(),
        cli_path=_cli_path(),
        settings=_ensure_settings(),
        env=_build_safe_env(),
        permission_mode=_permission_mode(str(_DEPS.get("perm_mode") or "default"), read_only),
        system_prompt=system_prompt,
        mcp_servers=_mcp_servers(create_sdk_mcp_server("nix", "2.0.0", _build_tools(cid)), prompt),
        can_use_tool=_can_use_tool,
        hooks={"PostToolUse": [HookMatcher(matcher=".*", hooks=[_audit_hook])]},
        agents=_build_agents(),
        disallowed_tools=sorted(_BUILTIN_DENY),
        max_turns=max_turns,
        effort=_effort_value(effort),
        cwd=_d("workspace"),
        include_partial_messages=True,
        forward_subagent_text=True,
        resume=session_id,
    )

    async for msg in query(prompt=prompt, options=options):
        cancel = _DEPS.get("cancel")
        if callable(cancel) and cancel(cid):
            emit("stopped", {})
            return

        t = type(msg).__name__
        if t == "SystemMessage":
            data = getattr(msg, "data", {}) or {}
            if data.get("subtype") == "init":
                sid = data.get("session_id")
                if sid:
                    _SESSIONS[cid] = sid
                    emit("phase", {"phase": "thinking", "session_id": sid})
        elif t == "StreamEvent":
            ev = getattr(msg, "event", {}) or {}
            et = ev.get("type")
            if et == "content_block_start":
                block = ev.get("content_block") or {}
                idx = int(ev.get("index", 0) or 0)
                if block.get("type") == "tool_use":
                    tid = str(block.get("id") or f"tool_{uuid.uuid4().hex[:12]}")
                    tool_names[tid] = str(block.get("name") or "")
                    tool_inputs[tid] = ""
                    tool_order.append(tid)
                    block_at_index[idx] = tid
                    emit("tool", {"id": tid, "name": tool_names[tid], "args": {}, "status": "running"})
                else:
                    block_at_index[idx] = ""
            elif et == "content_block_delta":
                delta = ev.get("delta") or {}
                dtype = delta.get("type")
                idx = int(ev.get("index", 0) or 0)
                if dtype == "text_delta":
                    text = str(delta.get("text") or "")
                    text_parts.append(text)
                    emit("delta", {"text": text})
                elif dtype == "input_json_delta":
                    tid = block_at_index.get(idx)
                    if tid:
                        tool_inputs[tid] += str(delta.get("partial_json") or "")
            elif et == "content_block_stop":
                tid = block_at_index.get(int(ev.get("index", 0) or 0))
                if tid:
                    try:
                        parsed = json.loads(tool_inputs[tid]) if tool_inputs[tid].strip().startswith("{") else {}
                    except Exception:
                        parsed = {}
                    emit("tool", {"id": tid, "name": tool_names.get(tid, ""), "args": parsed, "status": "running"})
            elif et == "message_delta":
                u = ev.get("usage") or {}
                if u:
                    usage.update(u)
        elif t == "AssistantMessage":
            for block in getattr(msg, "content", []) or []:
                if type(block).__name__ == "ToolUseBlock":
                    tid = str(block.id)
                    if tid not in tool_names:
                        tool_names[tid] = str(block.name)
                        tool_inputs[tid] = json.dumps(block.input or {})
                        tool_order.append(tid)
                        emit("tool", {"id": tid, "name": block.name, "args": block.input or {}, "status": "running"})
        elif t == "UserMessage":
            content = getattr(msg, "content", [])
            if isinstance(content, list):
                for block in content:
                    if type(block).__name__ == "ToolResultBlock":
                        tid = str(getattr(block, "tool_use_id", None) or "")
                        output = _extract_text(getattr(block, "content", ""))
                        ok = not output.lstrip().startswith("tool error")
                        emit("tool_result", {"id": tid, "ok": ok, "output": output[: int(_d("tool_output_cap"))]})
                        tool_count += 1
        elif t == "ResultMessage":
            final_text = str(getattr(msg, "result", "") or "")
            if not text_parts and final_text:
                text_parts.append(final_text)
            u = getattr(msg, "usage", None) or {}
            if isinstance(u, dict):
                usage.update(u)
            is_err = bool(getattr(msg, "is_error", False))
            emit(
                "done",
                {
                    "elapsed": round(time.time() - started, 1),
                    "turns": int(getattr(msg, "num_turns", 0) or 0),
                    "tools": tool_count,
                    "prompt_tokens": int(usage.get("input_tokens") or usage.get("inputTokens") or 0),
                    "completion_tokens": int(usage.get("output_tokens") or usage.get("outputTokens") or 0),
                    "cost_usd": float(getattr(msg, "total_cost_usd", 0) or 0),
                    "engine": "claude_agent_sdk",
                    "ok": not is_err,
                },
            )
            if is_err:
                emit("error", {"message": final_text or "Claude Agent SDK failed"})
            add = _DEPS.get("add_message")
            if callable(add) and final_text:
                add(cid, "assistant", final_text[:12000])
            return


def run_claude_agent_sdk_agent(
    cid: str,
    message: str,
    model: str,
    preset: str,
    emit,
    read_only: bool = False,
    effort: str = "High",
    context_files: list[str] | None = None,
    slash_spec: dict | None = None,
    profile: str = "pro",
    auto_approve: bool = False,
    perm_mode: str = "default",
    deps: dict | None = None,
) -> None:
    """Run one turn with the Claude Agent SDK (sole background agent)."""
    deps = dict(deps or {})
    configure(
        {
            **deps,
            "emit": emit,
            "read_only": read_only,
            "perm_mode": perm_mode,
            "auto_approve": auto_approve,
            "preset": preset,
            "cid": cid,
        }
    )
    prompt = _build_prompt(message, slash_spec, context_files)
    session_id = _SESSIONS.get(cid)
    system_prompt = str(deps.get("system_prompt") or "")
    if not system_prompt and callable(deps.get("build_system_prompt")):
        system_prompt = str(deps["build_system_prompt"](None))

    memory_prefix = _compile_memory_prefix(cid, message, context_files)
    if memory_prefix:
        system_prompt += "\n\n[CoALA Memory Bank Context]\n" + memory_prefix

    system_prompt += (
        "\n\nYou are Nix Agent 2's sole background agent, running on the Claude Agent SDK. "
        "Built-in Read/Write/Edit/Bash tools are disabled by policy—use the mcp__nix__* tools:\n"
        "- Workspace: list_dir, glob_files, read_file, search, edit_file, write_file, run_command\n"
        "- Memory Bank: memory_recall, memory_store, memory_invalidate, memory_context\n"
        "- Brain & QA: think_plan (multi-step planning), verify_change (syntax/JSON check), reflect_trace (episodic learning)\n"
        "- Motion & 3D: blender_film, blender_script (headless Blender)\n"
        "- Helpers: ask_antigravity, ask_gemini (delegate research and first drafts to save your own tokens)\n"
        "- Subagents (via Task): researcher, architect, coder, verifier, motion_director\n"
        "Workflow: recall relevant memories before complex work, plan non-trivial edits with think_plan, "
        "verify every modified file with verify_change, and save durable insights with memory_store or reflect_trace.\n"
        + _SHELL_NOTE
    )
    brief = studios.brief(message)
    if brief:
        system_prompt += "\n\n[Studio specialist brief]\n" + brief

    try:
        asyncio.run(
            _run_async(
                cid,
                prompt,
                emit,
                read_only,
                effort,
                int(deps.get("max_turns") or 24),
                session_id,
                system_prompt,
            )
        )
    except Exception as exc:  # noqa: BLE001
        emit("error", {"message": f"Claude Agent SDK failed: {exc}"})
        emit(
            "done",
            {
                "elapsed": 0,
                "turns": 0,
                "tools": 0,
                "engine": "claude_agent_sdk",
                "ok": False,
            },
        )
