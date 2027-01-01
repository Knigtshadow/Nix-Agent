"""Tool definition, @tool decorator and the built-in tool set (Read, Write, Edit, Glob, Grep, Bash, TodoWrite, Task, Skill, Remember, Recall)."""
from __future__ import annotations
import fnmatch, re, shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from orion_core.policy import Policy, PolicyError
from orion_core.tools import ToolRuntime


class ToolError(Exception):
    """Error whose message is shown to the model so it can correct itself."""


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict
    fn: Callable
    category: str = "read"            # read | write | exec
    read_only: bool = True

    def schema(self) -> dict:
        return {"name": self.name, "description": self.description, "parameters": self.parameters}


def tool(name: str, description: str, params: dict | None = None, required: list | None = None, category: str = "read"):
    """@tool("Name", "what it does", {"arg": ("string", "meaning")}, required=["arg"], category="write")"""
    props = {k: {"type": v[0], "description": v[1]} for k, v in (params or {}).items()}
    schema = {"type": "object", "properties": props, "required": required if required is not None else list(props)}

    def deco(fn):
        return Tool(name, description, schema, fn, category, category == "read")
    return deco


class ToolContext:
    def __init__(self, cwd: Path, agent):
        self.cwd = Path(cwd).resolve(); self.agent = agent
        self.policy = Policy(self.cwd)
        self.runtime = ToolRuntime(self.cwd, {"command_timeout_sec": 120})
        self.read_files: set[str] = set(); self.todos: list = []

    def path(self, rel: str) -> Path:
        try:
            return self.policy.resolve(rel)
        except PolicyError as e:
            raise ToolError(str(e))


def _read(a, ctx):
    p = ctx.path(a["path"])
    if not p.is_file():
        raise ToolError(f"no such file: {a['path']}")
    lines = p.read_text("utf-8", errors="replace").splitlines()
    off, lim = max(int(a.get("offset", 1)), 1), min(int(a.get("limit", 2000)), 5000)
    ctx.read_files.add(str(p))
    return "\n".join(f"{i:>5}\t{l}" for i, l in enumerate(lines[off - 1: off - 1 + lim], off)) or "(empty file)"


def _write(a, ctx):
    p = ctx.path(a["path"])
    if p.exists() and str(p) not in ctx.read_files:
        raise ToolError("file exists: Read it first before overwriting")
    p.parent.mkdir(parents=True, exist_ok=True); p.write_text(a["content"], "utf-8"); ctx.read_files.add(str(p))
    return f"wrote {a['path']} ({len(a['content'])} chars)"


def _edit(a, ctx):
    p = ctx.path(a["path"])
    if not p.is_file():
        raise ToolError(f"no such file: {a['path']}")
    if str(p) not in ctx.read_files:
        raise ToolError("Read the file before editing it")
    text = p.read_text("utf-8"); old, new = a["old"], a["new"]; n = text.count(old)
    if n == 0:
        raise ToolError("old text not found (must match exactly, including whitespace)")
    if n > 1 and not a.get("replace_all"):
        raise ToolError(f"old text matches {n} places; add context to make it unique or set replace_all")
    p.write_text(text.replace(old, new) if a.get("replace_all") else text.replace(old, new, 1), "utf-8")
    return f"edited {a['path']} ({n if a.get('replace_all') else 1} replacement)"


def _glob(a, ctx):
    hits = sorted((p for p in ctx.cwd.glob(a["pattern"]) if p.is_file() and not p.is_symlink()), key=lambda p: -p.stat().st_mtime)
    return "\n".join(str(p.relative_to(ctx.cwd)) for p in hits[:200]) or "(no matches)"


def _grep(a, ctx):
    try:
        rx = re.compile(a["pattern"])
    except re.error as e:
        raise ToolError(f"bad regex: {e}")
    out = []
    for p in sorted(ctx.cwd.rglob(a.get("glob") or "*")):
        if not p.is_file() or p.is_symlink() or "__pycache__" in p.parts or p.stat().st_size > 1_000_000:
            continue
        try:
            for i, line in enumerate(p.read_text("utf-8").splitlines(), 1):
                if rx.search(line):
                    out.append(f"{p.relative_to(ctx.cwd)}:{i}:{line[:200]}")
                    if len(out) >= 100:
                        return "\n".join(out) + "\n(truncated)"
        except UnicodeDecodeError:
            continue
    return "\n".join(out) or "(no matches)"


def _bash(a, ctx):
    cmd = a["command"]
    if re.search(r"[|;&<>`$]", cmd):
        raise ToolError("no shell: pipes/redirects/substitution are not supported. Run one program per call (python3, node, ffmpeg, ffprobe, git read-only, blender).")
    try:
        argv = shlex.split(cmd)
        r = ctx.runtime.run(argv, timeout=min(int(a.get("timeout", 120)), 600), approved=True)
    except PolicyError as e:
        raise ToolError(f"blocked by policy: {e}")
    out = (r["stdout"] + (("\n[stderr]\n" + r["stderr"]) if r["stderr"].strip() else "")).strip()
    return f"exit={r['returncode']} ({r['seconds']}s)\n{out}"


def _todo(a, ctx):
    ctx.todos = a["todos"]; ctx.agent._side_events.append({"type": "todos", "todos": ctx.todos})
    return "todo list updated"


def _task(a, ctx):
    return ctx.agent.run_subagent(a["agent"], a["prompt"])


def _skill(a, ctx):
    s = ctx.agent.skills.get(a["name"]) if ctx.agent.skills else None
    if not s:
        raise ToolError("unknown skill: " + a["name"])
    return s.body


def _remember(a, ctx):
    if not ctx.agent.o.memory:
        raise ToolError("memory is not enabled")
    ctx.agent.o.memory.remember("lesson", a["title"], a["lesson"], (a.get("tags") or "").split())
    return "saved"


def _recall(a, ctx):
    if not ctx.agent.o.memory:
        raise ToolError("memory is not enabled")
    rows = ctx.agent.o.memory.search(a["query"], limit=5)
    return "\n".join(f"- [{r['kind']}] {r['title']}: {r['body'][:400]}" for r in rows) or "(nothing remembered)"


S, I, B = "string", "integer", "boolean"
BUILTIN = [
    Tool("Read", "Read a text file with line numbers.", {"type": "object", "properties": {"path": {"type": S, "description": "relative path"}, "offset": {"type": I, "description": "first line (1-based)"}, "limit": {"type": I, "description": "max lines"}}, "required": ["path"]}, _read),
    Tool("Write", "Create or overwrite a file. Existing files must be Read first.", {"type": "object", "properties": {"path": {"type": S, "description": "relative path"}, "content": {"type": S, "description": "full file content"}}, "required": ["path", "content"]}, _write, "write", False),
    Tool("Edit", "Replace exact text in a file you have Read. Fails unless 'old' matches once (or replace_all).", {"type": "object", "properties": {"path": {"type": S, "description": "relative path"}, "old": {"type": S, "description": "exact text to replace"}, "new": {"type": S, "description": "replacement"}, "replace_all": {"type": B, "description": "replace every match"}}, "required": ["path", "old", "new"]}, _edit, "write", False),
    Tool("Glob", "Find files by glob pattern (e.g. '**/*.py').", {"type": "object", "properties": {"pattern": {"type": S, "description": "glob"}}, "required": ["pattern"]}, _glob),
    Tool("Grep", "Regex search in files.", {"type": "object", "properties": {"pattern": {"type": S, "description": "regex"}, "glob": {"type": S, "description": "file glob filter"}}, "required": ["pattern"]}, _grep),
    Tool("Bash", "Run ONE allow-listed program (python3, node, ffmpeg, ffprobe, git read-only, blender) in the workspace. No shell features.", {"type": "object", "properties": {"command": {"type": S, "description": "program and arguments"}, "timeout": {"type": I, "description": "seconds"}}, "required": ["command"]}, _bash, "exec", False),
    Tool("TodoWrite", "Maintain a task list for multi-step work. Send the complete list each time.", {"type": "object", "properties": {"todos": {"type": "array", "description": "list of todos", "items": {"type": "object", "properties": {"content": {"type": S, "description": "task"}, "status": {"type": S, "description": "pending | in_progress | completed"}}, "required": ["content", "status"]}}}, "required": ["todos"]}, _todo),
    Tool("Task", "Delegate a self-contained job to a specialist subagent; returns its final answer.", {"type": "object", "properties": {"agent": {"type": S, "description": "subagent name"}, "prompt": {"type": S, "description": "complete instructions"}}, "required": ["agent", "prompt"]}, _task),
    Tool("Skill", "Load a skill's full instructions by name.", {"type": "object", "properties": {"name": {"type": S, "description": "skill name"}}, "required": ["name"]}, _skill),
    Tool("Remember", "Save a durable lesson for future tasks (what worked, what failed, a rule).", {"type": "object", "properties": {"title": {"type": S, "description": "short title"}, "lesson": {"type": S, "description": "the lesson"}, "tags": {"type": S, "description": "space-separated tags"}}, "required": ["title", "lesson"]}, _remember, "write", False),
    Tool("Recall", "Search saved lessons and past results.", {"type": "object", "properties": {"query": {"type": S, "description": "what to look for"}}, "required": ["query"]}, _recall),
]
