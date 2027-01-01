"""Supporting agents: Researcher (scout) and Reviewer."""
from __future__ import annotations
import json
from .base import BaseAgent
from ..dag import Step
from .coder import static_review


class ResearcherAgent(BaseAgent):
    name = "researcher"
    title = "Researcher / Scout"
    domain = "general"
    description = "Searches long-term memory, skills and (with a model) synthesizes a brief. Read-only."
    capabilities = ["memory search", "skill lookup", "synthesis"]

    def build_steps(self, ctx):
        return [Step("gather", "Gather memory & skills", self.s_gather), Step("synthesize", "Synthesize findings", self.s_syn, ("gather",))]

    def s_gather(self, ctx):
        mem = ctx.store.search(ctx.goal, limit=8)
        sk = ctx.engine.skills.match(ctx.goal, top_k=5, include_drafts=True)
        ctx.results["gathered"] = {"memory": [{"kind": m["kind"], "title": m["title"], "body": m["body"][:400]} for m in mem],
                                   "skills": [{"name": s.name, "score": sc, "status": s.status} for sc, s in sk]}
        return {"memory": len(mem), "skills": len(sk)}

    def s_syn(self, ctx):
        g = ctx.results["gathered"]
        text = ctx.ask_text("You are a research analyst. Be concrete and brief.", f"Question: {ctx.goal}\nKnown context: {json.dumps(g)[:6000]}", tier="fast")
        if not text:
            text = "Offline findings:\n" + "\n".join(f"- [{m['kind']}] {m['title']}" for m in g["memory"]) + "\n" + "\n".join(f"- skill: {s['name']} ({s['score']})" for s in g["skills"])
        ctx.save("RESEARCH.md", text, "doc", "Research brief")
        ctx.results["summary"] = f"{len(g['memory'])} memory hit(s), {len(g['skills'])} skill(s)."
        return "RESEARCH.md"


class ReviewerAgent(BaseAgent):
    name = "reviewer"
    title = "Code Reviewer"
    domain = "coder"
    description = "Static + model code review of options.files. Reports stubs, secrets, unsafe calls, missing tests."
    capabilities = ["static analysis", "security smells", "model review"]

    def build_steps(self, ctx):
        return [Step("intake", "Load files", self.s_in), Step("static", "Static review", self.s_static, ("intake",)),
                Step("model", "Model review", self.s_model, ("static",), optional=True)]

    def s_in(self, ctx):
        files = ctx.options.get("files") or {}
        if ctx.options.get("code"):
            files = {**files, ctx.options.get("path", "main.py"): ctx.options["code"]}
        if not files:
            raise ValueError("Reviewer needs options.files or options.code")
        for p, c in files.items():
            ctx.tools.write_file(p, str(c))
        return list(files)

    def s_static(self, ctx):
        f = static_review(ctx.tools); ctx.results["findings"] = f
        ctx.save("REVIEW.json", json.dumps(f, indent=2), "json", "Static findings")
        ctx.results["summary"] = f"{len(f)} static finding(s)."
        return len(f)

    def s_model(self, ctx):
        body = "\n".join(f"### {p}\n{ctx.tools.read_file(p, 8000)}" for p in ctx.tools.list_files())
        text = ctx.ask_text("You are a staff engineer doing a strict code review: correctness, security, performance, maintainability. "
                            "Give prioritized, concrete findings with fixes.", body[:30000], tier="smart")
        if text:
            ctx.save("REVIEW.md", text, "doc", "Model review")
        return bool(text)
