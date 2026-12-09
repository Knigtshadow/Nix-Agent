"""Antigravity Agent Orchestrator: Artifacts, Subagents, Questions, Tool Schemas & Dispatcher.

Provides:
- ``get_antigravity_agent()`` singleton managing per-conversation artifact dirs
  (``data/brain/<cid>/``), subagent registry & concurrent background threads,
  and blocking ``ask_question`` futures resolved via ``resolve_question()``.
- ``get_antigravity_tool_schemas()`` returning OpenAI/Gemini-compatible function
  calling tool definitions.
- ``execute_tool(name, args, ctx)`` unified dispatcher wired to ``browser_engine``,
  ``swarm_engine``, ``plugins_engine``, and ``mcp_bridge`` / ``mcp_pool``.
- ``build_antigravity_system_prompt(workspace, cid, skills=None, rules=None, plugins=None)``
  mirroring Antigravity's identity, tool discipline, artifacts, ``<agent-embed>``
  Generative UI rules, and Plan/Execute protocol.
"""
from __future__ import annotations

from concurrent.futures import Future
import inspect
import json
from pathlib import Path
import queue
import threading
import time
from typing import Any, Callable
from urllib.parse import quote
import uuid

try:
    from .browser_engine import get_browser_engine
except ImportError:
    from browser_engine import get_browser_engine

try:
    from .swarm_engine import get_swarm_engine
except ImportError:
    from swarm_engine import get_swarm_engine

try:
    from .plugins_engine import get_plugins_engine
except ImportError:
    from plugins_engine import get_plugins_engine

ROOT = Path(__file__).resolve().parent.parent
DATA_BRAIN_DIR = ROOT / "data" / "brain"

BUILTIN_SUBAGENTS: dict[str, dict[str, Any]] = {
    "self": {
        "name": "self",
        "description": "General-purpose coding and reasoning subagent with full workspace context.",
        "system_prompt": "You are a focused Antigravity subagent. Execute the delegated task concisely and return verified results.",
        "model": "",
    },
    "research": {
        "name": "research",
        "description": "Fast read-only research and multi-file search subagent returning compact findings.",
        "system_prompt": "You are a research subagent. Gather facts, inspect files, and return compact bulleted findings with file paths.",
        "model": "flash",
    },
    "browser": {
        "name": "browser",
        "description": "Headless browser verification and web inspection subagent.",
        "system_prompt": "You are a browser QA subagent. Navigate, inspect DOM/console state, capture screenshots, and report findings.",
        "model": "flash",
    },
}


def _sanitize_cid(cid: str) -> str:
    raw = str(cid or "default").strip()
    cleaned = "".join(ch if ch.isalnum() or ch in ("-", "_", ".") else "_" for ch in raw)
    return cleaned.strip("._") or "default"


def _emit_sse(ctx: dict[str, Any] | None, event_type: str, payload: dict[str, Any]) -> None:
    if not isinstance(ctx, dict):
        return
    emitter = ctx.get("emit")
    if callable(emitter):
        try:
            emitter(event_type, payload)
        except Exception:
            pass


def _invoke_mcp_resource(server: str, action: str, uri: str = "") -> dict[str, Any]:
    """Call ``list_resources`` or ``read_resource`` on an MCP server via ``mcp_bridge`` + ``mcp_pool``."""
    try:
        try:
            from . import mcp_bridge
            from .mcp_pool import get_mcp_pool
        except ImportError:
            import mcp_bridge
            from mcp_pool import get_mcp_pool
    except Exception as exc:
        return {"ok": False, "error": f"MCP pool unavailable: {exc}"}

    cfg = mcp_bridge.load_config()
    entry = cfg.get("mcpServers", {}).get(server)
    if not entry:
        return {"ok": False, "error": f"Unknown MCP server: {server}"}

    spec = mcp_bridge._build_server_spec(server, entry)

    async def _op(session: Any) -> Any:
        if action == "list":
            if hasattr(session, "list_resources"):
                return await session.list_resources()
            return await session._request("resources/list", {})
        if hasattr(session, "read_resource"):
            return await session.read_resource(uri)
        return await session._request("resources/read", {"uri": uri})

    try:
        result = get_mcp_pool().execute(spec, _op, timeout=30.0, handshake_timeout=spec.handshake_timeout)
        if action == "list":
            raw_res = getattr(result, "resources", None)
            if raw_res is None and isinstance(result, dict):
                raw_res = result.get("resources", [])
            items = []
            for r in raw_res or []:
                if isinstance(r, dict):
                    items.append(r)
                else:
                    items.append(
                        {
                            "uri": str(getattr(r, "uri", "")),
                            "name": str(getattr(r, "name", "")),
                            "description": str(getattr(r, "description", "") or ""),
                            "mimeType": str(getattr(r, "mimeType", "") or ""),
                        }
                    )
            return {"ok": True, "server": server, "resources": items}

        raw_contents = getattr(result, "contents", None)
        if raw_contents is None and isinstance(result, dict):
            raw_contents = result.get("contents", [])
        contents = []
        for c in raw_contents or []:
            if isinstance(c, dict):
                contents.append(c)
            else:
                contents.append(
                    {
                        "uri": str(getattr(c, "uri", uri)),
                        "mimeType": str(getattr(c, "mimeType", "") or ""),
                        "text": getattr(c, "text", None),
                    }
                )
        return {"ok": True, "server": server, "uri": uri, "contents": contents}
    except Exception as exc:
        return {"ok": False, "server": server, "error": str(exc)}


# ----------------------------------------------------------------------
# Tool Schemas (OpenAI / Gemini function-calling compatible)
# ----------------------------------------------------------------------
def get_antigravity_tool_schemas() -> list[dict[str, Any]]:
    """Return OpenAI/Gemini-compatible tool schemas for all Antigravity tools."""
    def _fn(name: str, description: str, properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": name,
                "description": description,
                "parameters": {
                    "type": "object",
                    "properties": properties,
                    "required": list(required or []),
                },
            },
        }

    return [
        _fn(
            "define_subagent",
            "Register a custom reusable subagent role for this conversation.",
            {
                "name": {"type": "string", "description": "Unique role name for the subagent."},
                "description": {"type": "string", "description": "What this subagent specializes in."},
                "system_prompt": {"type": "string", "description": "System instructions for the subagent."},
                "model": {"type": "string", "description": "Optional model override."},
            },
            ["name", "system_prompt"],
        ),
        _fn(
            "invoke_subagent",
            "Spawn a concurrent background subagent (self, research, browser, or a custom defined role).",
            {
                "role": {"type": "string", "description": "Subagent role: self, research, browser, or custom name."},
                "prompt": {"type": "string", "description": "Task prompt for the subagent."},
                "model": {"type": "string", "description": "Optional model override."},
                "wait": {"type": "boolean", "description": "If true, wait for completion before returning."},
            },
            ["role", "prompt"],
        ),
        _fn(
            "send_message",
            "Send a follow-up message to a running subagent by its subagent_id.",
            {
                "subagent_id": {"type": "string", "description": "Target subagent conversation ID."},
                "message": {"type": "string", "description": "Message text to deliver."},
            },
            ["subagent_id", "message"],
        ),
        _fn(
            "manage_subagents",
            "List or kill background subagents for the current conversation.",
            {
                "action": {"type": "string", "enum": ["list", "kill", "kill_all"]},
                "subagent_id": {"type": "string", "description": "Required when action is 'kill'."},
            },
            ["action"],
        ),
        _fn(
            "ask_question",
            "Ask the user one or more multiple-choice questions and wait for their selection.",
            {
                "questions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "question": {"type": "string"},
                            "options": {"type": "array", "items": {"type": "string"}},
                            "is_multi_select": {"type": "boolean"},
                        },
                        "required": ["question", "options"],
                    },
                },
                "timeout": {"type": "number", "description": "Seconds to wait before timing out (default 180)."},
            },
            ["questions"],
        ),
        _fn(
            "swarm",
            "Manage a multi-agent swarm: create, status, add worker(s), switch model, kill worker, or set title.",
            {
                "action": {"type": "string", "enum": ["create", "status", "add", "model", "kill", "title", "list"]},
                "swarm_id": {"type": "string"},
                "name": {"type": "string"},
                "brief": {"type": "string"},
                "model": {"type": "string"},
                "workspace": {"type": "string", "enum": ["inherit", "share", "branch"]},
                "n": {"type": "integer"},
                "tasks": {"type": "array", "items": {"type": "string"}},
                "fork": {"type": "string"},
                "title": {"type": "string"},
            },
            ["action"],
        ),
        _fn(
            "post_message",
            "Post a message to the swarm message board.",
            {
                "swarm_id": {"type": "string"},
                "text": {"type": "string"},
                "agent": {"type": "string"},
            },
            ["text"],
        ),
        _fn(
            "read_board",
            "Read messages from the swarm message board.",
            {
                "swarm_id": {"type": "string"},
                "since": {"type": "integer"},
                "seqs": {"type": "array", "items": {"type": "integer"}},
                "limit": {"type": "integer"},
            },
            [],
        ),
        _fn(
            "swarm_wait",
            "Wait until a new matching message is posted to the swarm message board.",
            {
                "swarm_id": {"type": "string"},
                "since": {"type": "integer"},
                "mentions_only": {"type": "boolean"},
                "timeout": {"type": "number"},
                "agent": {"type": "string"},
            },
            ["since"],
        ),
        _fn(
            "browser_navigate",
            "Navigate the headless browser to a URL.",
            {
                "url": {"type": "string"},
                "tab_id": {"type": "string"},
            },
            ["url"],
        ),
        _fn(
            "browser_click",
            "Click at (x, y) coordinates in the active browser tab.",
            {
                "x": {"type": "number"},
                "y": {"type": "number"},
                "button": {"type": "string", "enum": ["left", "right", "middle"]},
                "dblclick": {"type": "boolean"},
                "tab_id": {"type": "string"},
            },
            ["x", "y"],
        ),
        _fn(
            "browser_type",
            "Type text or press a key in the active browser tab.",
            {
                "text": {"type": "string"},
                "press": {"type": "string", "description": "Optional key to press (e.g. Enter, Tab)."},
                "tab_id": {"type": "string"},
            },
            [],
        ),
        _fn(
            "browser_scroll",
            "Scroll the active browser tab by (dx, dy) pixels.",
            {
                "dx": {"type": "number"},
                "dy": {"type": "number"},
                "tab_id": {"type": "string"},
            },
            ["dy"],
        ),
        _fn(
            "browser_screenshot",
            "Capture a PNG screenshot of the browser tab into the conversation artifact directory.",
            {
                "tab_id": {"type": "string"},
            },
            [],
        ),
        _fn(
            "browser_state",
            "Return current browser state (URL, title, tabs, viewport, console logs).",
            {
                "tab_id": {"type": "string"},
            },
            [],
        ),
        _fn(
            "call_mcp_tool",
            "Call a tool exposed by a configured MCP server.",
            {
                "server": {"type": "string"},
                "tool": {"type": "string"},
                "arguments": {"type": "object"},
                "timeout": {"type": "number"},
            },
            ["server", "tool"],
        ),
        _fn(
            "list_resources",
            "List available resources from a configured MCP server.",
            {
                "ServerName": {"type": "string"},
            },
            ["ServerName"],
        ),
        _fn(
            "read_resource",
            "Read a specific resource by URI from a configured MCP server.",
            {
                "ServerName": {"type": "string"},
                "Uri": {"type": "string"},
            },
            ["ServerName", "Uri"],
        ),
        _fn(
            "search_marketplace",
            "Search the Antigravity Marketplace catalog for plugins and skills.",
            {
                "query": {"type": "string"},
                "queries": {"type": "array", "items": {"type": "string"}},
                "kind": {"type": "string", "enum": ["plugin", "skill", "all"]},
                "limit": {"type": "integer"},
            },
            [],
        ),
        _fn(
            "list_plugin_accounts",
            "List connected authentication providers and plugin accounts.",
            {},
            [],
        ),
        _fn(
            "write_artifact",
            "Write a Markdown or Generative UI HTML artifact with ArtifactMetadata into data/brain/<cid>/.",
            {
                "filename": {"type": "string", "description": "Filename (e.g. plan.md, report.md, widget.html)."},
                "content": {"type": "string", "description": "Full Markdown or HTML content."},
                "ArtifactMetadata": {
                    "type": "object",
                    "properties": {
                        "Summary": {"type": "string"},
                        "UserFacing": {"type": "boolean"},
                        "RequestFeedback": {"type": "boolean"},
                        "ArtifactType": {"type": "string"},
                    },
                },
            },
            ["filename", "content"],
        ),
        _fn(
            "exit_plan_mode",
            "Signal completion of the planning phase and request user approval to execute.",
            {
                "summary": {"type": "string"},
                "artifact_path": {"type": "string"},
            },
            ["summary"],
        ),
        _fn(
            "compact_conversation",
            "Compact conversation context into a concise summary to preserve context window.",
            {
                "summary": {"type": "string"},
            },
            ["summary"],
        ),
    ]


# ----------------------------------------------------------------------
# System Prompt Builder
# ----------------------------------------------------------------------
def build_antigravity_system_prompt(
    workspace: str,
    cid: str,
    skills: list[dict[str, Any]] | None = None,
    rules: list[dict[str, Any]] | None = None,
    plugins: list[dict[str, Any]] | None = None,
) -> str:
    """Build the Antigravity system prompt with identity, artifacts, Generative UI, and Plan/Execute rules."""
    safe_cid = _sanitize_cid(cid)
    art_dir = (DATA_BRAIN_DIR / safe_cid).resolve()

    sections: list[str] = [
        "<identity>",
        "You are Antigravity, a powerful agentic AI assistant designed to collaborate with the user on software engineering, research, browser automation, and multi-agent execution.",
        f"Active Workspace: {workspace}",
        f"Conversation ID: {safe_cid}",
        f"Artifact Directory: {art_dir}",
        "</identity>",
        "",
        "<tool_discipline>",
        "- Inspect files and state before making edits; never guess file contents.",
        "- Batch independent read-only tool calls in parallel to reduce latency.",
        "- Use dedicated tools (browser_*, swarm, write_artifact, ask_question, call_mcp_tool) instead of fragile workarounds.",
        "- Verify changes with syntax checks, tests, or browser verification before reporting completion.",
        "- Keep responses concise, structured, and grounded in tool output.",
        "</tool_discipline>",
        "",
        "<artifacts>",
        f"Write structured plans, reports, and interactive widgets to `{art_dir}` using `write_artifact` with `ArtifactMetadata` (`Summary`, `UserFacing`, `RequestFeedback`).",
        "- Use Markdown (.md) for implementation plans, walkthroughs, and analysis reports.",
        "- Do not re-summarize an entire artifact in chat after creating it; link to it and highlight key decisions.",
        "</artifacts>",
        "",
        "<generative_ui>",
        "When presenting rich diagrams, charts, calculators, or interactive visual walkthroughs, render inline HTML widgets using `<agent-embed>`:",
        "- Emit a clean, self-contained HTML artifact via `write_artifact` (e.g. `widget.html`) or inline `<agent-embed>` block.",
        "- Always style widgets for a transparent dark surface (`color-scheme: dark; background: transparent;`) with high-contrast typography and zero white flash.",
        "</generative_ui>",
        "",
        "<plan_execute_protocol>",
        "1. **Plan Phase**: For complex or multi-file tasks, inspect the workspace, write a crisp implementation plan artifact with `RequestFeedback: true`, and call `exit_plan_mode` (or `ask_question` for key ambiguities).",
        "2. **Execute Phase**: Apply focused edits, delegate parallel slices via `invoke_subagent` or `swarm` when appropriate, and keep progress transparent.",
        "3. **Verify Phase**: Run compile/lint/tests or headless browser checks and report concise verified results.",
        "</plan_execute_protocol>",
    ]

    if rules:
        rule_lines = []
        for r in rules:
            if isinstance(r, dict) and not r.get("enabled", True):
                continue
            name = r.get("name", "rule") if isinstance(r, dict) else str(r)
            body = (r.get("content") or r.get("preview") or "") if isinstance(r, dict) else ""
            if body:
                rule_lines.append(f"### {name}\n{body[:1500]}")
        if rule_lines:
            sections.extend(["", "<workspace_rules>", "\n\n".join(rule_lines), "</workspace_rules>"])

    if skills:
        skill_lines = []
        for s in skills:
            if isinstance(s, dict):
                if not s.get("enabled", True):
                    continue
                skill_lines.append(f"- {s.get('name', s.get('id', ''))}: {s.get('description', '')}")
            else:
                skill_lines.append(f"- {s}")
        if skill_lines:
            sections.extend(["", "<available_skills>", "\n".join(skill_lines[:40]), "</available_skills>"])

    if plugins:
        plugin_lines = []
        for p in plugins:
            if isinstance(p, dict):
                if not p.get("enabled", True):
                    continue
                plugin_lines.append(f"- {p.get('name', p.get('id', ''))}: {p.get('description', '')}")
            else:
                plugin_lines.append(f"- {p}")
        if plugin_lines:
            sections.extend(["", "<active_plugins>", "\n".join(plugin_lines[:30]), "</active_plugins>"])

    return "\n".join(sections)


# ----------------------------------------------------------------------
# AntigravityAgent Singleton
# ----------------------------------------------------------------------
class AntigravityAgent:
    """Central runtime for artifacts, subagents, questions, and Antigravity tool dispatch."""

    def __init__(self, brain_dir: Path | None = None) -> None:
        self._brain_dir = Path(brain_dir or DATA_BRAIN_DIR)
        self._brain_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

        # cid -> role_name -> definition
        self._custom_roles: dict[str, dict[str, dict[str, Any]]] = {}
        # cid -> subagent_id -> runtime record
        self._subagents: dict[str, dict[str, dict[str, Any]]] = {}
        # (cid, qid) -> Future[Any]
        self._questions: dict[tuple[str, str], Future[Any]] = {}
        # cid -> active swarm_id
        self._active_swarms: dict[str, str] = {}

    # ------------------------------------------------------------------
    # Artifacts
    # ------------------------------------------------------------------
    def get_artifact_dir(self, cid: str = "default") -> Path:
        safe = _sanitize_cid(cid)
        d = self._brain_dir / safe
        d.mkdir(parents=True, exist_ok=True)
        return d

    def list_artifacts(self, cid: str = "default") -> list[dict[str, Any]]:
        art_dir = self.get_artifact_dir(cid)
        meta_path = art_dir / "_artifacts_meta.json"
        meta_map: dict[str, Any] = {}
        if meta_path.is_file():
            try:
                raw = json.loads(meta_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    meta_map = raw
            except Exception:
                meta_map = {}

        out: list[dict[str, Any]] = []
        for child in sorted(art_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            if not child.is_file() or child.name.startswith("_"):
                continue
            st = child.stat()
            path_str = str(child)
            entry_meta = meta_map.get(child.name, {})
            out.append(
                {
                    "name": child.name,
                    "path": path_str,
                    "url": f"/api/artifact/file?path={quote(path_str, safe='')}",
                    "size": st.st_size,
                    "mtime": st.st_mtime,
                    "ext": child.suffix.lower(),
                    "metadata": entry_meta,
                }
            )
        return out

    def write_artifact(
        self,
        cid: str,
        filename: str,
        content: str,
        metadata: dict[str, Any] | None = None,
        ctx: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        art_dir = self.get_artifact_dir(cid)
        clean_name = Path(str(filename or "artifact.md")).name
        if not clean_name or clean_name in (".", ".."):
            clean_name = f"artifact_{int(time.time())}.md"
        target = art_dir / clean_name
        target.write_text(str(content or ""), encoding="utf-8", newline="\n")

        meta_clean = dict(metadata or {})
        meta_clean.setdefault("Summary", f"Artifact {clean_name}")
        meta_clean.setdefault("UserFacing", True)
        meta_clean.setdefault("RequestFeedback", False)
        meta_clean["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")

        meta_path = art_dir / "_artifacts_meta.json"
        with self._lock:
            existing: dict[str, Any] = {}
            if meta_path.is_file():
                try:
                    existing = json.loads(meta_path.read_text(encoding="utf-8"))
                except Exception:
                    existing = {}
            existing[clean_name] = meta_clean
            meta_path.write_text(json.dumps(existing, indent=2, ensure_ascii=False), encoding="utf-8")

        path_str = str(target)
        res = {
            "ok": True,
            "cid": _sanitize_cid(cid),
            "name": clean_name,
            "path": path_str,
            "url": f"/api/artifact/file?path={quote(path_str, safe='')}",
            "metadata": meta_clean,
        }
        _emit_sse(ctx, "artifact", res)
        return res

    # ------------------------------------------------------------------
    # Subagent Registry & Execution
    # ------------------------------------------------------------------
    def define_subagent(
        self,
        cid: str,
        name: str,
        system_prompt: str,
        description: str = "",
        model: str = "",
    ) -> dict[str, Any]:
        safe_cid = _sanitize_cid(cid)
        role_name = str(name or "").strip().lower()
        if not role_name:
            return {"ok": False, "error": "Subagent name is required"}
        defn = {
            "name": role_name,
            "description": str(description or f"Custom subagent '{role_name}'"),
            "system_prompt": str(system_prompt or ""),
            "model": str(model or ""),
        }
        with self._lock:
            self._custom_roles.setdefault(safe_cid, {})[role_name] = defn
        return {"ok": True, "subagent": defn}

    def _resolve_role(self, cid: str, role: str) -> dict[str, Any]:
        safe_cid = _sanitize_cid(cid)
        r = str(role or "self").strip().lower()
        with self._lock:
            custom = self._custom_roles.get(safe_cid, {}).get(r)
        if custom is not None:
            return dict(custom)
        if r in BUILTIN_SUBAGENTS:
            return dict(BUILTIN_SUBAGENTS[r])
        return {
            "name": r,
            "description": f"Ad-hoc subagent '{r}'",
            "system_prompt": BUILTIN_SUBAGENTS["self"]["system_prompt"],
            "model": "",
        }

    def list_subagents(self, cid: str = "default") -> list[dict[str, Any]]:
        safe_cid = _sanitize_cid(cid)
        with self._lock:
            recs = list(self._subagents.get(safe_cid, {}).values())
        return [
            {
                "id": r["id"],
                "cid": r["cid"],
                "role": r["role"],
                "model": r["model"],
                "status": r["status"],
                "prompt": r["prompt"],
                "result": r["result"],
                "error": r["error"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            for r in recs
        ]

    def invoke_subagent(
        self,
        cid: str,
        role: str,
        prompt: str,
        model: str = "",
        wait: bool = False,
        ctx: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        safe_cid = _sanitize_cid(cid)
        role_def = self._resolve_role(safe_cid, role)
        sub_id = f"sub_{uuid.uuid4().hex[:10]}"
        inbox: queue.Queue[str] = queue.Queue()
        cancel_event = threading.Event()
        done_event = threading.Event()
        now = time.strftime("%Y-%m-%d %H:%M:%S")

        rec: dict[str, Any] = {
            "id": sub_id,
            "cid": safe_cid,
            "role": role_def["name"],
            "system_prompt": role_def["system_prompt"],
            "model": str(model or role_def.get("model") or ""),
            "status": "running",
            "prompt": str(prompt or ""),
            "result": "",
            "error": "",
            "inbox": inbox,
            "cancel_event": cancel_event,
            "done_event": done_event,
            "created_at": now,
            "updated_at": now,
            "thread": None,
        }

        with self._lock:
            self._subagents.setdefault(safe_cid, {})[sub_id] = rec

        runner: Callable[..., Any] | None = ctx.get("run_subagent") if isinstance(ctx, dict) else None

        def _run() -> None:
            _emit_sse(ctx, "subagent", {"id": sub_id, "cid": safe_cid, "role": rec["role"], "status": "running"})
            try:
                if callable(runner):
                    sig = inspect.signature(runner)
                    n_params = len(sig.parameters)
                    if n_params >= 4:
                        output = runner(rec, rec["prompt"], inbox, cancel_event)
                    elif n_params == 3:
                        output = runner(rec, rec["prompt"], inbox)
                    elif n_params == 2:
                        output = runner(rec, rec["prompt"])
                    else:
                        output = runner(rec)
                    rec["result"] = "" if output is None else str(output)
                else:
                    rec["result"] = (
                        f"[Subagent {rec['role']} ({sub_id})] Completed prompt without external LLM callback: "
                        f"{rec['prompt'][:240]}"
                    )
                if not cancel_event.is_set():
                    rec["status"] = "completed"
            except Exception as exc:
                rec["error"] = str(exc)
                rec["status"] = "failed"
            finally:
                rec["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                done_event.set()
                _emit_sse(
                    ctx,
                    "subagent",
                    {
                        "id": sub_id,
                        "cid": safe_cid,
                        "role": rec["role"],
                        "status": rec["status"],
                        "result": rec["result"][:500],
                        "error": rec["error"],
                    },
                )

        t = threading.Thread(target=_run, name=f"agy-subagent-{sub_id}", daemon=True)
        rec["thread"] = t
        t.start()

        if wait:
            done_event.wait(timeout=120.0)

        return {
            "ok": True,
            "subagent_id": sub_id,
            "role": rec["role"],
            "status": rec["status"],
            "result": rec["result"] if wait else "",
            "error": rec["error"] if wait else "",
        }

    def send_message(self, cid: str, subagent_id: str, message: str) -> dict[str, Any]:
        safe_cid = _sanitize_cid(cid)
        with self._lock:
            rec = self._subagents.get(safe_cid, {}).get(subagent_id)
        if rec is None:
            return {"ok": False, "error": f"Unknown subagent: {subagent_id}"}
        rec["inbox"].put(str(message or ""))
        rec["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        return {"ok": True, "subagent_id": subagent_id, "queued": True}

    def manage_subagents(
        self,
        cid: str,
        action: str,
        subagent_id: str | None = None,
    ) -> dict[str, Any]:
        safe_cid = _sanitize_cid(cid)
        act = str(action or "list").strip().lower()
        if act == "list":
            return {"ok": True, "subagents": self.list_subagents(safe_cid)}
        if act == "kill":
            if not subagent_id:
                return {"ok": False, "error": "subagent_id is required for kill"}
            with self._lock:
                rec = self._subagents.get(safe_cid, {}).get(subagent_id)
                if rec is None:
                    return {"ok": False, "error": f"Unknown subagent: {subagent_id}"}
                rec["cancel_event"].set()
                rec["status"] = "killed"
                rec["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            return {"ok": True, "subagent_id": subagent_id, "status": "killed"}
        if act == "kill_all":
            killed: list[str] = []
            with self._lock:
                for sid, rec in self._subagents.get(safe_cid, {}).items():
                    if rec["status"] == "running":
                        rec["cancel_event"].set()
                        rec["status"] = "killed"
                        rec["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                        killed.append(sid)
            return {"ok": True, "killed": killed}
        return {"ok": False, "error": f"Unsupported manage_subagents action: {action}"}

    # ------------------------------------------------------------------
    # Blocking ask_question / resolve_question
    # ------------------------------------------------------------------
    def ask_question(
        self,
        cid: str,
        questions: list[dict[str, Any]],
        timeout: float = 180.0,
        ctx: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        safe_cid = _sanitize_cid(cid)
        qid = f"q_{uuid.uuid4().hex[:10]}"
        fut: Future[Any] = Future()
        with self._lock:
            self._questions[(safe_cid, qid)] = fut

        payload = {
            "cid": safe_cid,
            "qid": qid,
            "questions": list(questions or []),
            "ts": time.time(),
        }
        _emit_sse(ctx, "question", payload)

        try:
            answer = fut.result(timeout=max(0.1, float(timeout)))
            return {"ok": True, "qid": qid, "answer": answer}
        except TimeoutError:
            return {"ok": False, "qid": qid, "timeout": True, "error": "Question timed out waiting for user response"}
        except Exception as exc:
            return {"ok": False, "qid": qid, "error": str(exc)}
        finally:
            with self._lock:
                self._questions.pop((safe_cid, qid), None)

    def resolve_question(self, cid: str, qid: str, answer: Any) -> dict[str, Any]:
        safe_cid = _sanitize_cid(cid)
        with self._lock:
            fut = self._questions.get((safe_cid, qid))
            if fut is None:
                # Fallback match by qid alone if caller passed raw cid
                for (c, q), f in list(self._questions.items()):
                    if q == qid:
                        fut = f
                        safe_cid = c
                        break
        if fut is None:
            return {"ok": False, "error": f"No pending question found: {qid}"}
        if not fut.done():
            fut.set_result(answer)
        return {"ok": True, "cid": safe_cid, "qid": qid}

    # ------------------------------------------------------------------
    # Unified Tool Dispatcher
    # ------------------------------------------------------------------
    def _resolve_swarm_id(self, args: dict[str, Any], ctx: dict[str, Any]) -> str:
        sid = str(args.get("swarm_id") or ctx.get("swarm_id") or "").strip()
        if sid:
            return sid
        safe_cid = _sanitize_cid(ctx.get("cid", "default"))
        with self._lock:
            existing = self._active_swarms.get(safe_cid)
        if existing:
            return existing
        sw = get_swarm_engine().create_swarm(
            title=str(args.get("title") or "Swarm"),
            cid=safe_cid,
            workspace=ctx.get("workspace"),
        )
        with self._lock:
            self._active_swarms[safe_cid] = sw["id"]
        return sw["id"]

    def execute_tool(
        self,
        name: str,
        args: dict[str, Any] | None = None,
        ctx: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        tool_name = str(name or "").strip()
        a = dict(args or {})
        c = dict(ctx or {})
        cid = _sanitize_cid(c.get("cid", "default"))

        # --- Subagents ---
        if tool_name == "define_subagent":
            return self.define_subagent(
                cid=cid,
                name=str(a.get("name") or ""),
                system_prompt=str(a.get("system_prompt") or ""),
                description=str(a.get("description") or ""),
                model=str(a.get("model") or ""),
            )
        if tool_name == "invoke_subagent":
            return self.invoke_subagent(
                cid=cid,
                role=str(a.get("role") or "self"),
                prompt=str(a.get("prompt") or ""),
                model=str(a.get("model") or ""),
                wait=bool(a.get("wait", False)),
                ctx=c,
            )
        if tool_name == "send_message":
            return self.send_message(
                cid=cid,
                subagent_id=str(a.get("subagent_id") or ""),
                message=str(a.get("message") or ""),
            )
        if tool_name == "manage_subagents":
            return self.manage_subagents(
                cid=cid,
                action=str(a.get("action") or "list"),
                subagent_id=a.get("subagent_id"),
            )

        # --- Interactive Question ---
        if tool_name == "ask_question":
            return self.ask_question(
                cid=cid,
                questions=list(a.get("questions") or []),
                timeout=float(a.get("timeout", 180.0)),
                ctx=c,
            )

        # --- Swarm ---
        if tool_name == "swarm":
            eng = get_swarm_engine()
            act = str(a.get("action") or "status").strip().lower()
            if act == "list":
                return {"ok": True, "swarms": eng.list_swarms()}
            if act == "create":
                sw = eng.create_swarm(
                    title=str(a.get("title") or "Swarm"),
                    cid=cid,
                    workspace=c.get("workspace"),
                )
                with self._lock:
                    self._active_swarms[cid] = sw["id"]
                return {"ok": True, **sw}
            sid = self._resolve_swarm_id(a, c)
            if act == "status":
                return {"ok": True, **eng.get_status(sid)}
            if act == "title":
                return eng.set_title(sid, str(a.get("title") or "Swarm"))
            if act == "add":
                return eng.add_worker(
                    swarm_id=sid,
                    name=str(a.get("name") or "worker"),
                    brief=str(a.get("brief") or ""),
                    model=str(a.get("model") or ""),
                    workspace=str(a.get("workspace") or "inherit"),
                    n=int(a.get("n") or 1),
                    tasks=a.get("tasks"),
                    fork=a.get("fork"),
                    runner=c.get("worker_runner"),
                )
            if act == "model":
                return eng.switch_model(sid, str(a.get("name") or "coordinator"), str(a.get("model") or ""))
            if act == "kill":
                return eng.kill_worker(sid, str(a.get("name") or ""))
            return {"ok": False, "error": f"Unsupported swarm action: {act}"}

        if tool_name == "post_message":
            sid = self._resolve_swarm_id(a, c)
            agent = str(a.get("agent") or c.get("agent_name") or "coordinator")
            msg = get_swarm_engine().post_message(sid, agent, str(a.get("text") or ""))
            return {"ok": True, "swarm_id": sid, "message": msg}

        if tool_name == "read_board":
            sid = self._resolve_swarm_id(a, c)
            res = get_swarm_engine().read_board(
                sid,
                since=a.get("since"),
                seqs=a.get("seqs"),
                limit=int(a.get("limit") or 20),
            )
            return {"ok": True, **res}

        if tool_name == "swarm_wait":
            sid = self._resolve_swarm_id(a, c)
            agent = str(a.get("agent") or c.get("agent_name") or "coordinator")
            res = get_swarm_engine().swarm_wait(
                sid,
                agent=agent,
                since=int(a.get("since") or 0),
                mentions_only=bool(a.get("mentions_only", True)),
                timeout=float(a.get("timeout", 30.0)),
            )
            return {"ok": True, **res}

        # --- Browser ---
        if tool_name == "browser_navigate":
            eng = get_browser_engine()
            eng.set_agent_active(True)
            res = eng.navigate(str(a.get("url") or "about:blank"), tab_id=a.get("tab_id"))
            _emit_sse(c, "browser", {"action": "navigate", **res})
            return res

        if tool_name == "browser_click":
            eng = get_browser_engine()
            eng.set_agent_active(True)
            act = "dblclick" if a.get("dblclick") else "click"
            res = eng.action(
                act,
                {"x": a.get("x", 0), "y": a.get("y", 0), "button": a.get("button", "left")},
                tab_id=a.get("tab_id"),
            )
            _emit_sse(c, "browser", res)
            return res

        if tool_name == "browser_type":
            eng = get_browser_engine()
            eng.set_agent_active(True)
            if a.get("press"):
                res = eng.action("press", {"key": a.get("press")}, tab_id=a.get("tab_id"))
            else:
                res = eng.action("type", {"text": a.get("text", "")}, tab_id=a.get("tab_id"))
            _emit_sse(c, "browser", res)
            return res

        if tool_name == "browser_scroll":
            eng = get_browser_engine()
            eng.set_agent_active(True)
            res = eng.action(
                "scroll",
                {"dx": a.get("dx", 0), "dy": a.get("dy", 0)},
                tab_id=a.get("tab_id"),
            )
            _emit_sse(c, "browser", res)
            return res

        if tool_name == "browser_screenshot":
            eng = get_browser_engine()
            res = eng.capture_to_artifact(cid=cid, tab_id=a.get("tab_id"))
            _emit_sse(c, "browser", {"action": "screenshot", **res})
            if res.get("ok"):
                _emit_sse(c, "artifact", res)
            return res

        if tool_name == "browser_state":
            res = get_browser_engine().get_state(tab_id=a.get("tab_id"))
            _emit_sse(c, "browser", {"action": "state", **res})
            return res

        # --- MCP & Plugins ---
        if tool_name == "call_mcp_tool":
            try:
                try:
                    from . import mcp_bridge
                except ImportError:
                    import mcp_bridge
                return mcp_bridge.call_tool(
                    server=str(a.get("server") or ""),
                    tool=str(a.get("tool") or ""),
                    arguments=a.get("arguments") or {},
                    timeout=a.get("timeout"),
                )
            except Exception as exc:
                return {"ok": False, "error": f"MCP call failed: {exc}"}

        if tool_name == "list_resources":
            return _invoke_mcp_resource(str(a.get("ServerName") or a.get("server") or ""), "list")

        if tool_name == "read_resource":
            return _invoke_mcp_resource(
                str(a.get("ServerName") or a.get("server") or ""),
                "read",
                str(a.get("Uri") or a.get("uri") or ""),
            )

        if tool_name == "search_marketplace":
            queries = a.get("queries")
            q = str(a.get("query") or "")
            if not q and isinstance(queries, list) and queries:
                q = str(queries[0])
            return get_plugins_engine().search_marketplace(
                query=q,
                kind=str(a.get("kind") or "all"),
                limit=int(a.get("limit") or 15),
            )

        if tool_name == "list_plugin_accounts":
            return {"ok": True, "accounts": get_plugins_engine().list_accounts()}

        # --- Artifacts & Modes ---
        if tool_name == "write_artifact":
            return self.write_artifact(
                cid=cid,
                filename=str(a.get("filename") or "artifact.md"),
                content=str(a.get("content") or ""),
                metadata=a.get("ArtifactMetadata") or a.get("metadata"),
                ctx=c,
            )

        if tool_name == "exit_plan_mode":
            payload = {
                "ok": True,
                "cid": cid,
                "mode": "awaiting_approval",
                "summary": str(a.get("summary") or ""),
                "artifact_path": str(a.get("artifact_path") or ""),
            }
            _emit_sse(c, "plan_mode_exit", payload)
            return payload

        if tool_name == "compact_conversation":
            payload = {
                "ok": True,
                "cid": cid,
                "summary": str(a.get("summary") or ""),
                "compacted_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            _emit_sse(c, "compact", payload)
            return payload

        return {"ok": False, "error": f"Unknown Antigravity tool: {tool_name}"}

    # Convenience passthroughs on the instance
    def get_tool_schemas(self) -> list[dict[str, Any]]:
        return get_antigravity_tool_schemas()

    def build_system_prompt(
        self,
        workspace: str,
        cid: str,
        skills: list[dict[str, Any]] | None = None,
        rules: list[dict[str, Any]] | None = None,
        plugins: list[dict[str, Any]] | None = None,
    ) -> str:
        return build_antigravity_system_prompt(workspace, cid, skills=skills, rules=rules, plugins=plugins)


_AGY_LOCK = threading.Lock()
_AGY_INSTANCE: AntigravityAgent | None = None


def get_antigravity_agent() -> AntigravityAgent:
    """Return the process-wide singleton ``AntigravityAgent``."""
    global _AGY_INSTANCE
    with _AGY_LOCK:
        if _AGY_INSTANCE is None:
            _AGY_INSTANCE = AntigravityAgent()
        return _AGY_INSTANCE
