"""The agent loop: model <-> tools until done, with permissions, hooks, subagents, sessions, compaction and learning."""
from __future__ import annotations
import json, time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator

from orion_core.llm import extract_json
from .providers import Provider, ModelTurn
from .tools import Tool, ToolContext, ToolError, BUILTIN
from orion_core.policy import PolicyError

MODES = ("default", "acceptEdits", "plan", "bypass")


@dataclass
class AgentDefinition:
    description: str
    prompt: str
    tools: list[str] | None = None          # None = inherit all except Task
    max_turns: int = 15
    tier: str = "smart"                      # 'fast' subagents run on options.fast_provider (cheaper executor model)


@dataclass
class AgentOptions:
    provider: Provider
    fast_provider: Provider | None = None
    cwd: str | Path = "."
    system_prompt: str = ""
    tools: list[Tool] = field(default_factory=lambda: list(BUILTIN))
    allowed_tools: list[str] | None = None
    disallowed_tools: list[str] = field(default_factory=list)
    permission_mode: str = "default"
    can_use_tool: Callable[[str, dict], "bool | str"] | None = None    # True=allow, False/str=deny (str = reason)
    hooks: dict[str, list[Callable]] = field(default_factory=dict)      # PreToolUse / PostToolUse / Stop
    agents: dict[str, AgentDefinition] = field(default_factory=dict)
    skills: object | None = None                                         # orion_core.skills.SkillsEngine
    memory: object | None = None                                         # orion_core.memory.Store
    learn: bool = False                                                  # distil lessons into memory on success
    max_turns: int = 30
    max_tool_output: int = 12000
    context_limit_chars: int = 120_000
    session_dir: str | Path | None = None
    session_id: str | None = None
    on_event: Callable[[dict], None] | None = None


class Agent:
    def __init__(self, options: AgentOptions, _depth: int = 0):
        if options.permission_mode not in MODES:
            raise ValueError(f"permission_mode must be one of {MODES}")
        self.o = options; self.depth = _depth
        self.skills = options.skills
        self.messages: list[dict] = []
        self._side_events: list[dict] = []
        self.ctx = ToolContext(Path(options.cwd), self)
        self.tools = {t.name: t for t in options.tools}
        self.usage = {"input": 0, "output": 0}
        self.used_memory_ids: list[int] = []
        self._load_session()

    # ---------- sessions ----------
    def _session_path(self) -> Path | None:
        if not (self.o.session_dir and self.o.session_id):
            return None
        d = Path(self.o.session_dir); d.mkdir(parents=True, exist_ok=True)
        return d / (Path(self.o.session_id).name + ".jsonl")

    def _load_session(self):
        p = self._session_path()
        if p and p.exists():
            self.messages = [json.loads(l) for l in p.read_text("utf-8").splitlines() if l.strip()]

    def _persist(self, rewrite=False):
        p = self._session_path()
        if not p:
            return
        if rewrite or not p.exists():
            p.write_text("".join(json.dumps(m) + "\n" for m in self.messages), "utf-8")
        else:
            with p.open("a", encoding="utf-8") as f:
                f.write(json.dumps(self.messages[-1]) + "\n")

    def _push(self, msg):
        self.messages.append(msg); self._persist()

    # ---------- prompt ----------
    def _visible_tools(self) -> list[Tool]:
        names = [n for n in self.tools if n not in self.o.disallowed_tools and (self.o.allowed_tools is None or n in self.o.allowed_tools)]
        if self.depth > 0 or not self.o.agents:
            names = [n for n in names if n != "Task"]       # Task only when subagents exist, and never inside a subagent
        if self.o.permission_mode == "plan":
            names = [n for n in names if self.tools[n].read_only]
        return [self.tools[n] for n in names]

    def _system(self, prompt: str) -> str:
        parts = [self.o.system_prompt or "You are a capable software and creative-technology agent. Work step by step, use tools, verify your work."]
        parts.append(f"\nWorkspace: {self.ctx.cwd}  (all paths are relative to it). Permission mode: {self.o.permission_mode}."
                     + (" You are in PLAN mode: investigate and propose a plan; do not modify anything." if self.o.permission_mode == "plan" else ""))
        if self.o.agents and self.depth == 0:
            parts.append("\nSubagents (delegate with the Task tool):\n" + "\n".join(f"- {n}: {d.description}" for n, d in self.o.agents.items()))
        if self.skills and self.skills.skills:
            act = [s for s in self.skills.skills.values() if s.status != "draft"]
            if act:
                parts.append("\nSkills (load full text with the Skill tool when relevant):\n" + "\n".join(f"- {s.name}: {s.description or s.when_to_use}" for s in act))
        if self.o.memory:
            rows = self.o.memory.search(prompt, kinds=("lesson", "failure"), limit=4)
            if rows:
                parts.append("\nLessons from earlier work (apply them):\n" + "\n".join(f"- {r['title']}: {r['body'][:300]}" for r in rows))
        return "\n".join(parts)

    # ---------- permissions & hooks ----------
    def _hooks(self, name, event):
        out = {}
        for h in self.o.hooks.get(name, []):
            r = h(event)
            if isinstance(r, dict):
                out.update(r)
        return out

    def _permit(self, t: Tool, args: dict):
        """Returns (allowed, reason)."""
        if t.name in self.o.disallowed_tools:
            return False, f"{t.name} is disallowed"
        if self.o.allowed_tools is not None and t.name not in self.o.allowed_tools:
            return False, f"{t.name} is not in allowed_tools"
        mode = self.o.permission_mode
        if mode == "plan" and not t.read_only:
            return False, "plan mode is read-only"
        if mode == "bypass" or t.category == "read":
            return True, ""
        if mode == "acceptEdits" and t.category == "write":
            return True, ""
        if self.o.can_use_tool:
            r = self.o.can_use_tool(t.name, args)
            return (True, "") if r is True else (False, r if isinstance(r, str) else "denied by user")
        return False, f"{t.name} needs approval and no can_use_tool handler is set"

    # ---------- execution ----------
    def _execute(self, call) -> dict:
        t = self.tools.get(call.name)
        base = {"id": call.id, "name": call.name}
        if not t:
            return {**base, "output": f"unknown tool {call.name}", "is_error": True}
        args = dict(call.args)
        missing = [k for k in t.parameters.get("required", []) if k not in args]
        if missing:
            return {**base, "output": f"missing required argument(s): {', '.join(missing)}", "is_error": True}
        h = self._hooks("PreToolUse", {"name": t.name, "args": args})
        if h.get("decision") == "deny":
            return {**base, "output": "blocked by hook: " + h.get("reason", ""), "is_error": True, "denied": True}
        args = h.get("args", args)
        ok, why = self._permit(t, args)
        if not ok:
            return {**base, "output": f"permission denied: {why}", "is_error": True, "denied": True}
        try:
            out, err = t.fn(args, self.ctx), False
        except (ToolError, PolicyError) as e:
            out, err = str(e), True
        except Exception as e:                                   # tool bug: report, never crash the loop
            out, err = f"{type(e).__name__}: {e}", True
        out = str(out)
        if len(out) > self.o.max_tool_output:
            out = out[: self.o.max_tool_output] + f"\n...[truncated {len(out) - self.o.max_tool_output} chars]"
        extra = self._hooks("PostToolUse", {"name": t.name, "args": args, "output": out, "is_error": err})
        if extra.get("append"):
            out += "\n" + str(extra["append"])
        return {**base, "output": out, "is_error": err}

    def run_subagent(self, name: str, prompt: str) -> str:
        d = self.o.agents.get(name)
        if not d or self.depth > 0:
            raise ToolError(f"unknown subagent '{name}'" if not d else "subagents cannot spawn subagents")
        prov = self.o.fast_provider if (d.tier == "fast" and self.o.fast_provider) else self.o.provider
        opts = AgentOptions(provider=prov, cwd=self.ctx.cwd, system_prompt=d.prompt, tools=[t for t in self.o.tools if t.name != "Task"],
                            allowed_tools=d.tools, disallowed_tools=self.o.disallowed_tools, permission_mode=self.o.permission_mode,
                            can_use_tool=self.o.can_use_tool, hooks=self.o.hooks, skills=self.skills, memory=self.o.memory, max_turns=d.max_turns,
                            max_tool_output=self.o.max_tool_output)
        child = Agent(opts, _depth=1); child.ctx.read_files = self.ctx.read_files; child.used_memory_ids = self.used_memory_ids; final = ""
        for ev in child.query(prompt):
            self._side_events.append({"type": "subagent", "agent": name, "event": ev})
            if ev["type"] == "result":
                final = ev["text"]
                for k in self.usage:
                    self.usage[k] += child.usage[k]
        return final or "(subagent returned nothing)"

    # ---------- compaction ----------
    def _size(self):
        return sum(len(json.dumps(m)) for m in self.messages)

    def _compact(self) -> dict | None:
        if self._size() <= self.o.context_limit_chars or len(self.messages) < 14:
            return None
        k = len(self.messages) - 8
        while k > 2 and self.messages[k]["role"] == "tool":
            k -= 1
        if k <= 2:
            return None
        old = self.messages[1:k]
        lines = []
        for m in old:
            if m["role"] == "user":
                lines.append("USER: " + m["text"][:400])
            elif m["role"] == "assistant":
                lines.append("ASSISTANT: " + m.get("text", "")[:300] + "".join(f" [called {c['name']}]" for c in m.get("tool_calls", [])))
            else:
                lines.append("TOOL: " + "; ".join(f"{r['name']}={'ERR ' if r['is_error'] else ''}{r['output'][:120]}" for r in m["results"]))
        transcript = "\n".join(lines)[:40000]
        try:
            summary = self.o.provider.generate("Summarize this agent transcript for your own future reference: goals, decisions, files touched, what works/fails, open items. Be dense.",
                                               [{"role": "user", "text": transcript}], []).text.strip()
        except Exception:
            summary = ""
        summary = summary or "(model summary unavailable) " + transcript[:3000]
        before = len(self.messages)
        first = dict(self.messages[0]); first["text"] += "\n\n[Summary of earlier conversation]\n" + summary
        self.messages = [first] + self.messages[k:]
        self._persist(rewrite=True)
        return {"type": "compaction", "dropped": before - len(self.messages), "chars": self._size()}

    # ---------- learning ----------
    def _reflect(self, prompt: str, final: str):
        if not (self.o.learn and self.o.memory and self.depth == 0):
            return
        tr = "\n".join((m.get("text") or "")[:300] if m["role"] != "tool" else "; ".join(f"{r['name']}:{'ERR' if r['is_error'] else 'ok'} {r['output'][:100]}" for r in m["results"]) for m in self.messages[-30:])
        try:
            raw = self.o.provider.generate('Extract 0-3 durable, reusable lessons from this finished task (rules, pitfalls, techniques). Reply ONLY JSON: [{"title":str,"lesson":str}]',
                                           [{"role": "user", "text": f"Task: {prompt}\nResult: {final[:500]}\nTranscript:\n{tr}"}], []).text
            for l in extract_json(raw)[:3]:
                self.o.memory.remember("lesson", str(l["title"]), str(l["lesson"]), ["sdk"])
        except Exception:
            pass

    # ---------- main loop ----------
    def _emit(self, ev):
        if self.o.on_event:
            self.o.on_event(ev)
        return ev

    def query(self, prompt: str) -> Iterator[dict]:
        self._push({"role": "user", "text": prompt})
        system = self._system(prompt); turns = 0; last_text = ""
        while True:
            if turns >= self.o.max_turns:
                yield self._emit({"type": "result", "subtype": "error_max_turns", "text": last_text or "Stopped: max_turns reached.", "turns": turns, "usage": self.usage}); return
            c = self._compact()
            if c:
                yield self._emit(c)
            visible = self._visible_tools()
            try:
                turn: ModelTurn = self.o.provider.generate(system, self.messages, [t.schema() for t in visible])
            except Exception as e:
                yield self._emit({"type": "result", "subtype": "error", "text": f"{type(e).__name__}: {e}", "turns": turns, "usage": self.usage}); return
            turns += 1
            for k in self.usage:
                self.usage[k] += int(turn.usage.get(k, 0))
            self._push({"role": "assistant", "text": turn.text, "tool_calls": [{"id": c.id, "name": c.name, "args": c.args} for c in turn.tool_calls], "raw": turn.raw})
            if turn.text:
                last_text = turn.text; yield self._emit({"type": "text", "text": turn.text})
            if not turn.tool_calls:
                self._hooks("Stop", {"text": turn.text})
                self._reflect(prompt, turn.text)
                yield self._emit({"type": "result", "subtype": "success", "text": turn.text, "turns": turns, "usage": self.usage}); return
            results = []
            for call in turn.tool_calls:
                yield self._emit({"type": "tool_use", "id": call.id, "name": call.name, "args": call.args})
                r = self._execute(call); results.append(r)
                for se in self._side_events:
                    yield self._emit(se)
                self._side_events.clear()
                yield self._emit({"type": "tool_result", **r})
            self._push({"role": "tool", "results": [{"id": r["id"], "name": r["name"], "output": r["output"], "is_error": r["is_error"]} for r in results]})

    def run(self, prompt: str) -> dict:
        events = list(self.query(prompt))
        return {**events[-1], "events": events}
