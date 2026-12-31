"""Coder agent (build / enhance) and Debugger agent (reproduce -> diagnose -> fix -> verify).

Loop: understand -> design -> implement -> VERIFY (syntax + tests) -> FIX (bounded) -> review -> package.
Every claim of success is backed by an executed check, never by the model's say-so.
"""
from __future__ import annotations
import ast, json, re
from pathlib import Path
from .base import BaseAgent
from ..dag import Step
from . import blueprint, scaffolds
from ..policy import Policy

ROLE = ("You are Orion Coder: a principal engineer who ships production-ready software. Rules: complete working code only "
        "(no stubs, no TODO placeholders), validate all input, handle errors, no secrets in code, small cohesive modules, "
        "include real tests for every module. Prefer the standard library unless a dependency is clearly justified. "
        "Return files as <orion_file path=\"relative/path\">...</orion_file> blocks, or surgical <orion_edit path=\"p\"><search>exact old text</search><replace>new</replace></orion_edit>. "
        "Optionally add <orion_note>root cause / rationale in one sentence</orion_note>.")

CODE_EXT = {".py", ".js", ".mjs", ".cjs", ".json", ".html", ".css", ".ts"}


# ---------------- shared helpers ----------------
def verify(ctx) -> dict:
    tools = ctx.tools
    problems, checked = [], 0
    for rel in tools.list_files():
        if Path(rel).suffix in (".py", ".js", ".mjs", ".cjs", ".json"):
            checked += 1
            r = tools.check_syntax(rel)
            if not r["ok"]:
                problems.append({"kind": "syntax", "file": rel, "output": r["error"]})
    tests = {"runner": None}
    if not problems and ctx.cfg["execute_generated_code"]:
        tests = tools.run_tests()
        if tests["returncode"] != 0:
            problems.append({"kind": "tests", "file": None, "output": (tests["stdout"] + "\n" + tests["stderr"]).strip()[-4000:]})
    return {"ok": not problems, "checked": checked, "tests": {k: tests.get(k) for k in ("runner", "returncode", "seconds")}, "problems": problems}


def _project_text(ctx, limit=30000) -> str:
    out, used = [], 0
    for rel in ctx.tools.list_files():
        if Path(rel).suffix in CODE_EXT or rel.endswith(".md"):
            body = ctx.tools.read_file(rel, 12000)
            chunk = f'<file path="{rel}">\n{body}\n</file>\n'
            if used + len(chunk) > limit:
                break
            out.append(chunk); used += len(chunk)
    return "".join(out)


def fix_loop(ctx, v: dict) -> dict:
    """Bounded repair loop. Returns final verify result; records Symptom->Cause->Fix memories on success."""
    rounds = 0; history = []
    while not v["ok"] and rounds < ctx.cfg["max_fix_rounds"]:
        ctx.check_cancel(); rounds += 1
        errors = "\n\n".join(f"[{p['kind']}] {p.get('file') or ''}\n{p['output']}" for p in v["problems"])
        text = ctx.ask_text(ROLE, f"Goal: {ctx.goal}\n\nThe project fails verification (round {rounds}). Fix the ROOT CAUSE with minimal, correct changes.\n\n"
                                  f"## Errors\n{errors}\n\n## Project\n{_project_text(ctx)}", tier="smart", temperature=0.2)
        if not text:
            ctx.log("No model available - cannot auto-fix; reporting diagnosis only.", "warn"); break
        blocks = blueprint.parse(text)
        try:
            changed = blueprint.apply(blocks, ctx.tools)
        except Exception as e:
            history.append({"round": rounds, "error": f"could not apply fix: {e}"}); continue
        if not changed:
            history.append({"round": rounds, "error": "model returned no file changes"}); continue
        v2 = verify(ctx)
        history.append({"round": rounds, "changed": changed, "ok": v2["ok"]})
        ctx.emit("fix_round", round=rounds, changed=changed, ok=v2["ok"])
        if v2["ok"]:
            first = errors.strip().splitlines()[-1][:200] if errors.strip() else "verification failed"
            ctx.failures.append({"symptom": first, "cause": (blocks["notes"] or ["see fix"])[0][:300], "fix": f"edited {', '.join(changed)}"})
        v = v2
    v["fix_history"] = history
    return v


def static_review(tools) -> list[dict]:
    """Cheap, deterministic review: stubs, TODOs, secrets, bare excepts, eval/exec, long functions, missing tests."""
    findings = []; files = tools.list_files()
    if not any("test" in f.lower() for f in files):
        findings.append({"severity": "high", "file": None, "msg": "No tests found."})
    for rel in files:
        ext = Path(rel).suffix
        if ext not in (".py", ".js", ".mjs", ".ts", ".html"):
            continue
        text = tools.read_file(rel, 400_000)
        for m in re.finditer(r"(TODO|FIXME|XXX|NotImplementedError)", text):
            findings.append({"severity": "medium", "file": rel, "line": text.count("\n", 0, m.start()) + 1, "msg": f"Unfinished marker: {m.group(1)}"})
        if Policy.scrub(text) != text:
            findings.append({"severity": "critical", "file": rel, "msg": "Possible hard-coded secret."})
        if ext == ".py":
            try:
                tree = ast.parse(text)
            except SyntaxError:
                continue
            for n in ast.walk(tree):
                if isinstance(n, ast.ExceptHandler) and n.type is None:
                    findings.append({"severity": "medium", "file": rel, "line": n.lineno, "msg": "Bare `except:` hides errors."})
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("eval", "exec"):
                    findings.append({"severity": "high", "file": rel, "line": n.lineno, "msg": f"Use of {n.func.id}()."})
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if len(n.body) == 1 and isinstance(n.body[0], ast.Pass):
                        findings.append({"severity": "high", "file": rel, "line": n.lineno, "msg": f"Stub function {n.name}()."})
                    if n.end_lineno and n.end_lineno - n.lineno > 80:
                        findings.append({"severity": "low", "file": rel, "line": n.lineno, "msg": f"{n.name}() is {n.end_lineno-n.lineno} lines - consider splitting."})
        if ext in (".js", ".mjs", ".ts") and re.search(r"\beval\(", text):
            findings.append({"severity": "high", "file": rel, "msg": "Use of eval()."})
        if ext == ".html" and re.search(r"\.innerHTML\s*=", text) is None and False:
            pass
    return findings


# ---------------- agents ----------------
class CoderAgent(BaseAgent):
    name = "coder"
    title = "Coder"
    domain = "coder"
    description = ("Builds, enhances and hardens real applications: design -> implement -> verify (syntax + tests) -> "
                   "bounded auto-fix -> review. Offline it emits verified starter scaffolds.")
    capabilities = ["spec & architecture", "multi-file implementation", "syntax + test verification", "bounded self-repair loop",
                    "symbol index for large repos", "static review (stubs, secrets, unsafe calls)", "episodic failure memory", "snapshot rollback"]

    def build_steps(self, ctx):
        return [
            Step("spec", "Understand requirements & pick the stack", self.s_spec),
            Step("design", "Design file layout & contracts", self.s_design, ("spec",)),
            Step("implement", "Implement files", self.s_implement, ("design",)),
            Step("verify", "Verify: syntax + tests (auto-fix loop)", self.s_verify, ("implement",)),
            Step("review", "Static review & quality gate", self.s_review, ("verify",)),
            Step("package", "Package & summarize", self.s_package, ("review",)),
        ]

    def s_spec(self, ctx):
        it = ctx.intent
        spec = ctx.ask_json(ROLE, f"Request: {ctx.goal}\nStack hint: {it.get('stack')}\nReturn ONLY JSON: {{\"name\":str,\"summary\":str,\"stack\":\"python|node|web\","
                                  "\"requirements\":[str],\"acceptance_tests\":[str],\"risks\":[str]}", tier="smart", temperature=0.3)
        if not isinstance(spec, dict) or "requirements" not in spec:
            spec = {"name": scaffolds.slug(ctx.goal), "summary": ctx.goal, "stack": it.get("stack") or "python",
                    "requirements": [ctx.goal], "acceptance_tests": ["project passes its own test suite"], "risks": ["offline mode: starter scaffold only"]}
            ctx.results["spec_source"] = "offline"
        else:
            ctx.results["spec_source"] = "llm"
        ctx.results["spec"] = spec
        ctx.save("SPEC.md", f"# {spec['name']}\n\n{spec['summary']}\n\n## Requirements\n" + "\n".join(f"- {r}" for r in spec["requirements"]) +
                 "\n\n## Acceptance tests\n" + "\n".join(f"- {r}" for r in spec.get("acceptance_tests", [])) + "\n", "doc", "Specification")
        return {"stack": spec.get("stack"), "source": ctx.results["spec_source"]}

    def s_design(self, ctx):
        spec = ctx.results["spec"]
        design = None
        if ctx.results["spec_source"] == "llm":
            design = ctx.ask_json(ROLE, f"Spec: {json.dumps(spec)}\nReturn ONLY JSON: {{\"files\":[{{\"path\":str,\"purpose\":str}}],\"test_command\":str}}. "
                                        "Include tests. 3-5 cohesive files max. Order so dependencies come first.", tier="smart", temperature=0.3)
        if not (isinstance(design, dict) and design.get("files")):
            kind = scaffolds.pick(ctx.goal, ctx.intent.get("stack") or spec.get("stack") or "python")
            design = {"files": [], "scaffold": kind}
        else:
            design["files"] = design["files"][:5]
        ctx.results["design"] = design
        return {"files": len(design["files"]), "scaffold": design.get("scaffold")}

    def s_implement(self, ctx):
        design = ctx.results["design"]
        if design.get("scaffold"):
            for rel, body in scaffolds.files_for(design["scaffold"], ctx.goal).items():
                ctx.save(rel, body, "code" if Path(rel).suffix != ".md" else "doc", rel)
            return {"mode": "scaffold", "files": len(ctx.tools.list_files())}
        written = []
        for f in design["files"]:
            ctx.check_cancel()
            sig = json.dumps({k: [s["name"] for s in v] for k, v in ctx.tools.symbol_index().items()})
            text = ctx.ask_text(ROLE, f"Spec: {json.dumps(ctx.results['spec'])}\nFull layout: {json.dumps(design['files'])}\n"
                                      f"Already written (symbols): {sig}\n\nWrite ONLY the file `{f['path']}` ({f.get('purpose','')}). "
                                      "It must be complete, correct and consistent with the other files.", tier="smart", temperature=0.2)
            if not text:
                ctx.log("Model unavailable mid-implementation -> falling back to verified scaffold", "warn")
                kind = scaffolds.pick(ctx.goal, ctx.intent.get("stack") or ctx.results["spec"].get("stack") or "python")
                design["files"] = []
                design["scaffold"] = kind
                for rel, body in scaffolds.files_for(kind, ctx.goal).items():
                    ctx.save(rel, body, "code" if Path(rel).suffix != ".md" else "doc", rel)
                return {"mode": "scaffold", "files": len(ctx.tools.list_files())}
            blocks = blueprint.parse(text)
            if not blocks["files"] and text.strip():           # tolerate raw code without wrapper
                blocks["files"] = [(f["path"], blueprint._unfence(text))]
            for path, body in blocks["files"]:
                ctx.save(path, body, "code", path); written.append(path)
        return {"mode": "llm", "files": written}

    def s_verify(self, ctx):
        v = verify(ctx)
        ctx.emit("verify", ok=v["ok"], problems=len(v["problems"]))
        if not v["ok"]:
            v = fix_loop(ctx, v)
        ctx.results["verify"] = v
        if not v["ok"]:
            ctx.log("Verification still failing after fix loop: " + (v["problems"][0]["output"][:300] if v["problems"] else ""), "warn")
        return {"ok": v["ok"], "tests": v["tests"], "fix_rounds": len(v.get("fix_history", []))}

    def s_review(self, ctx):
        ctx.results["review"] = static_review(ctx.tools)
        sev = {}
        for f in ctx.results["review"]:
            sev[f["severity"]] = sev.get(f["severity"], 0) + 1
        ctx.emit("review", findings=len(ctx.results["review"]), by_severity=sev)
        return sev

    def s_package(self, ctx):
        v, rv = ctx.results["verify"], ctx.results["review"]
        report = {"verified": v["ok"], "tests": v["tests"], "fix_history": v.get("fix_history", []), "review": rv,
                  "symbols": ctx.tools.symbol_index()}
        ctx.save("QUALITY_REPORT.json", json.dumps(report, indent=2), "json", "Quality report")
        mode = "model-written" if ctx.results["design"].get("files") else "offline verified starter scaffold"
        ctx.results["summary"] = (f"{mode}: {len(ctx.tools.list_files())} files, verification {'PASSED' if v['ok'] else 'FAILED'}"
                                  f" ({v['tests'].get('runner') or 'syntax only'}), {len(rv)} review finding(s).")
        return ctx.results["summary"]

    def summarize(self, ctx):
        return ctx.results.get("summary") or "Coder run did not finish."


class DebuggerAgent(CoderAgent):
    name = "debugger"
    title = "Debugger"
    description = ("Give it broken code (options.files / options.code) and optionally the error text: it reproduces, diagnoses, "
                   "fixes with a bounded loop and proves the fix by running checks.")
    capabilities = ["reproduce", "root-cause diagnosis", "minimal-diff fixes", "regression verification", "Symptom->Cause->Fix memory"]

    def build_steps(self, ctx):
        return [
            Step("intake", "Load the code under investigation", self.s_intake),
            Step("verify", "Reproduce failures (syntax + tests)", self.s_verify, ("intake",)),
            Step("review", "Static review", self.s_review, ("verify",)),
            Step("package", "Report", self.s_dpackage, ("review",)),
        ]

    def s_intake(self, ctx):
        files = ctx.options.get("files") or {}
        if ctx.options.get("code"):
            files = {**files, ctx.options.get("path", "main.py"): ctx.options["code"]}
        if not isinstance(files, dict) or not files:
            raise ValueError("Debugger needs code: pass options.files {path: content} or options.code")
        for p, c in files.items():
            ctx.tools.write_file(p, str(c))
        if ctx.options.get("error"):
            ctx.results["reported_error"] = str(ctx.options["error"])[:4000]
        return {"files": list(files)}

    def s_dpackage(self, ctx):
        v = ctx.results["verify"]
        ctx.save("DEBUG_REPORT.json", json.dumps({"fixed": v["ok"], "problems": v["problems"], "fix_history": v.get("fix_history", []),
                                                  "reported_error": ctx.results.get("reported_error")}, indent=2), "json", "Debug report")
        ctx.results["summary"] = ("Fixed and verified." if v["ok"] and v.get("fix_history") else "No failures reproduced." if v["ok"]
                                  else f"Unresolved: {v['problems'][0]['output'][:160] if v['problems'] else 'unknown'}")
        return ctx.results["summary"]
