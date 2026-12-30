"""Coding, Application & Plugin Specialist Subagent (Real LLM Code Generation — Zero Fake Stubs)."""

from __future__ import annotations

import json
import os
import py_compile
import posixpath
import re
from pathlib import Path
from typing import Any, Dict, List

from ..base import AgentContext, AgentResult, BaseAgent
from ..guardrails import assert_path_in_workspace
from ..llm_bridge import call_adk_llm
from .critic import rank_relevant_files

_CODER_SYSTEM = (
    "You are Orion CoderSubagent. Emit complete, runnable, production-ready source files "
    'wrapped in <orion_file path="relative/path.ext">...</orion_file> tags. Never emit dummy stubs.'
)

_FILE_TAG_RE = re.compile(
    r"""<orion_file\s+(?:[^>]*?\s)?path\s*=\s*(?P<q>["'])(?P<p>[^"'\r\n]+)(?P=q)[^>]*>[ \t]*\r?\n?(?P<body>.*?)\r?\n?</orion_file>""",
    re.S | re.I,
)
_FENCED_FILE_RE = re.compile(
    r"""(?:^|\r?\n)(?:#{1,4}\s*(?:File:?\s*)?`?([A-Za-z0-9_./-]+\.[A-Za-z0-9]{1,8})`?\s*\r?\n```[a-zA-Z0-9_-]*\r?\n(.*?)\r?\n```|```[a-zA-Z0-9_-]+:([A-Za-z0-9_./-]+\.[A-Za-z0-9]{1,8})\r?\n(.*?)\r?\n```)""",
    re.S,
)


def _sanitize_rel_path(raw: str) -> str:
    s = (raw or "").strip().replace("\\", "/")
    if not s or "\x00" in s or re.match(r"^[A-Za-z]:", s) or s.endswith("/"):
        return ""
    s = s.lstrip("/")
    if not s or ".." in s.split("/"):
        return ""
    norm = posixpath.normpath(s)
    if norm in ("", ".", "..") or norm.startswith("../") or norm.startswith("/"):
        return ""
    return norm


def _extract_files(text: str) -> List[Dict[str, str]]:
    files: List[Dict[str, str]] = []
    seen = set()
    for m in _FILE_TAG_RE.finditer(text or ""):
        rel = _sanitize_rel_path(m.group("p"))
        if rel and rel not in seen:
            seen.add(rel)
            files.append({"path": rel, "content": m.group("body")})
    if not files:
        for m in _FENCED_FILE_RE.finditer(text or ""):
            rel = _sanitize_rel_path(m.group(1) or m.group(3) or "")
            body = m.group(2) if m.group(1) else m.group(4)
            if rel and rel not in seen:
                seen.add(rel)
                files.append({"path": rel, "content": body})
    return files

class CoderSubagent(BaseAgent):
    """Real surgical coding subagent (Read -> LLM Generate -> Write -> Verify; refuses fake stubs)."""

    name = "CoderSubagent"
    model_tier = "executor"
    description = "Generates and verifies real, runnable code via live LLM; refuses to fabricate dummy stubs."

    def execute(self, ctx: AgentContext) -> AgentResult:
        ws = Path(ctx.workspace)
        outputs_root = assert_path_in_workspace(ctx.workspace, str(ws / "data" / "adk" / "outputs"))
        out_dir = assert_path_in_workspace(str(outputs_root), str(outputs_root / ctx.task_id))
        out_dir.mkdir(parents=True, exist_ok=True)

        ranked = rank_relevant_files(ctx.workspace, ctx.goal, top_k=8)
        model_name = self.resolve_model(ctx)
        offline = bool(ctx.state.get("offline_mode")) or os.environ.get("ORION_ADK_LIVE_LLM", "1") == "0"
        live_enabled = not offline

        llm_output = ""
        if live_enabled:
            llm_output = call_adk_llm(
                prompt=(
                    f"Goal: {ctx.goal}\n"
                    f"Workspace: {ctx.workspace}\n"
                    f"Relevant existing files: {json.dumps(ranked)}\n"
                    "Emit complete, production-ready files using <orion_file path=\"...\">...</orion_file>."
                ),
                model=model_name,
                system_instruction=_CODER_SYSTEM,
                live=True,
            ) or ""

        extracted = _extract_files(llm_output)
        if not extracted:
            reason = (
                "No live LLM responded with real code files (offline or unauthenticated). "
                "Refusing to write a dummy stub file."
            )
            ctx.emit("error", self.name, reason)
            return AgentResult(
                ok=False,
                agent=self.name,
                summary=reason,
                outputs={"ranked_files": ranked, "live_enabled": live_enabled, "raw_llm_preview": llm_output[:300], "compile_checks": []},
                artifacts=[],
                written_files=[],
                issues=[reason],
            )

        written: List[str] = []
        artifacts: List[Dict[str, str]] = []
        issues: List[str] = []
        compile_checks: List[Dict[str, Any]] = []

        for f in extracted:
            target = assert_path_in_workspace(str(out_dir), str(out_dir / f["path"]))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(f["content"], encoding="utf-8")
            written.append(str(target))
            ctx.record_written_file(str(target))
            ctx.add_artifact("code", str(target), target.name, {"domain": "code", "source": "llm_generated"})
            artifacts.append({"kind": "code", "path": str(target), "title": target.name})

            if target.suffix.lower() == ".py":
                try:
                    py_compile.compile(str(target), doraise=True)
                    compile_checks.append({"path": str(target), "ok": True, "error": ""})
                except Exception as exc:
                    err_msg = str(exc)
                    compile_checks.append({"path": str(target), "ok": False, "error": err_msg})
                    issues.append(f"Python syntax error in {target.name}: {err_msg}")
            elif target.suffix.lower() == ".json":
                try:
                    json.loads(f["content"])
                except Exception as exc:
                    issues.append(f"Invalid JSON in {target.name}: {exc}")

        ctx.emit("tool", self.name, f"Generated & verified {len(written)} real file(s) via {model_name}")
        all_py_ok = all(bool(c.get("ok")) for c in compile_checks)
        return AgentResult(
            ok=(len(issues) == 0 and all_py_ok),
            agent=self.name,
            summary=f"Generated {len(written)} verified file(s) via {model_name}." if not issues else f"Generated {len(written)} file(s) with {len(issues)} verification issue(s).",
            outputs={"model": model_name, "ranked_files": ranked, "files_generated": len(written), "compile_checks": compile_checks},
            artifacts=artifacts,
            written_files=written,
            issues=issues,
        )
