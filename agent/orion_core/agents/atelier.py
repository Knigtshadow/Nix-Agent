"""Core integration: runs the SDK-based Atelier agent as a normal Orion run (events, artifacts, approvals, memory)."""
from __future__ import annotations
import os, threading
from .base import BaseAgent
from ..dag import Step


class AtelierAgent(BaseAgent):
    name = "atelier"
    title = "Atelier (code + motion + 3D)"
    domain = "creative"
    description = ("Tool-using SDK agent for production code, 2D motion graphics (JSON -> mp4), 3D scenes (Three.js + Blender) and animated scenes. "
                   "Plans, builds, inspects and fixes iteratively. Requires a Gemini key.")
    capabilities = ["agent loop with tools", "subagents (motion, 3D, review)", "permission modes + approvals", "resumable sessions", "lesson memory", "motion renderer", "Three.js/Blender export"]

    def build_steps(self, ctx):
        return [Step("agent", "Atelier agent loop", self.run_agent)]

    def run_agent(self, ctx):
        from orion_sdk import GeminiProvider
        from orion_sdk.presets import create_atelier
        eng = ctx.engine
        provider = getattr(eng, "sdk_provider", None); fast = getattr(eng, "sdk_fast_provider", None)
        if provider is None:
            key = ctx.cfg.get("gemini_api_key")
            if key:
                provider = GeminiProvider(key, model=ctx.cfg["gemini_models"]["smart"], timeout=ctx.cfg["request_timeout_sec"])
                fast = GeminiProvider(key, model=ctx.cfg["gemini_models"]["fast"], timeout=ctx.cfg["request_timeout_sec"])   # cheap executor for subagents
            elif ctx.cfg.get("orion_engine_enabled") and os.environ.get("ORION_OFFLINE") != "1":
                from orion_sdk.providers import OrionEngineSDKProvider
                nx_m = ctx.cfg.get("orion_engine_models") or {}
                provider = OrionEngineSDKProvider(model=nx_m.get("smart", "gemini-4-neon-high"), timeout=ctx.cfg["request_timeout_sec"])
                fast = OrionEngineSDKProvider(model=nx_m.get("fast", "gemini-4-hydrogen-high"), timeout=ctx.cfg["request_timeout_sec"])
            else:
                raise ValueError("Atelier needs a Gemini API key (set GEMINI_API_KEY or config.local.json). The loop requires a real model.")
        seen = set(ctx.tools.list_files()); counter = [0]

        def on_event(ev):
            t = ev["type"]
            if t == "text":
                ctx.emit("assistant_text", text=ev["text"])
            elif t == "tool_use":
                ctx.emit("tool_use", id=ev["id"], name=ev["name"], args={k: (str(v)[:300]) for k, v in ev["args"].items()})
            elif t == "tool_result":
                ctx.emit("tool_result", id=ev["id"], name=ev["name"], output=ev["output"][:1500], is_error=ev["is_error"])
                for f in ctx.tools.list_files():
                    if f not in seen:
                        seen.add(f); ctx.artifact(f, f.rsplit(".", 1)[-1], f)
            elif t in ("todos", "compaction"):
                ctx.emit(t, **{k: v for k, v in ev.items() if k != "type"})
            elif t == "subagent":
                inner = ev["event"]
                if inner["type"] in ("tool_use", "tool_result"):
                    ctx.emit("subagent", agent=ev["agent"], kind=inner["type"], name=inner["name"], error=inner.get("is_error", False))
            ctx.check_cancel()

        def can_use_tool(name, args):
            if not ctx.cfg["require_approval"]:
                return True
            counter[0] += 1; step_id = f"tool{counter[0]}:{name}"
            ev = {"event": threading.Event(), "decision": None}
            eng.approvals[(ctx.run_id, step_id)] = ev
            ctx.emit("approval_required", id=step_id, title=f"{name} {str(args)[:120]}")
            ok = ev["event"].wait(ctx.cfg["approval_timeout_sec"]) and ev["decision"] == "approve"
            return True if ok else "not approved by the user"

        agent = create_atelier(provider, ctx.workspace, fast_provider=fast, can_use_tool=can_use_tool, skills=eng.skills, memory=eng.store,
                               learn=ctx.options.get("learn", True), session_dir=ctx.workspace / ".orion_session", session_id=ctx.run_id,
                               on_event=on_event, max_turns=int(ctx.options.get("max_turns", 30)))
        goal = ctx.goal + ("\n\n(You were interrupted earlier. Review the workspace and the conversation so far, then finish the task.)" if ctx.options.get("resumed") else "")
        final = agent.run(goal)
        ctx.results["used_memory"] = sorted(set(agent.used_memory_ids))
        ctx.store.add_usage(ctx.run_id, "gemini", ctx.cfg["gemini_models"]["smart"], final["usage"]["input"], final["usage"]["output"])
        ctx.results["summary"] = (final["text"] or "")[:600] or "Atelier finished."
        if final["subtype"] != "success":
            raise RuntimeError(f"agent stopped: {final['subtype']}: {final['text'][:200]}")
        return {"turns": final["turns"], "usage": final["usage"]}
