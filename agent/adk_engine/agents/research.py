"""Workspace Research & Architecture Audit Specialist Subagent."""

from __future__ import annotations

from pathlib import Path
from typing import Dict

from ..base import AgentContext, AgentResult, BaseAgent


class ResearchSubagent(BaseAgent):
    """Audits workspace layout, file counts by language, and generates a research report."""

    name = "ResearchSubagent"
    model_tier = "orchestrator"
    description = "Audits repository architecture, tech stack, and produces a structured Markdown report."

    def execute(self, ctx: AgentContext) -> AgentResult:
        ws = Path(ctx.workspace)
        out_dir = ws / ".orion_adk_outputs" / ctx.task_id
        out_dir.mkdir(parents=True, exist_ok=True)

        ext_counts: Dict[str, int] = {}
        top_dirs = []
        total_files = 0
        skip = {".git", "node_modules", "__pycache__", ".venv", "venv", ".orion_adk_outputs", ".orion_adk_checkpoints"}

        try:
            for item in sorted(ws.iterdir()):
                if item.name in skip or item.name.startswith("."):
                    continue
                if item.is_dir():
                    top_dirs.append(item.name)
                else:
                    total_files += 1
                    ext = item.suffix.lower() or "(no ext)"
                    ext_counts[ext] = ext_counts.get(ext, 0) + 1
            for dname in top_dirs[:12]:
                dpath = ws / dname
                for sub in dpath.rglob("*"):
                    if any(part in skip for part in sub.parts):
                        continue
                    if sub.is_file():
                        total_files += 1
                        ext = sub.suffix.lower() or "(no ext)"
                        ext_counts[ext] = ext_counts.get(ext, 0) + 1
                        if total_files >= 800:
                            break
        except Exception:
            pass

        top_exts = sorted(ext_counts.items(), key=lambda kv: kv[1], reverse=True)[:10]
        lines = [
            "# Orion ADK Workspace Research Report",
            f"- **Goal:** {ctx.goal}",
            f"- **Workspace:** `{ws}`",
            f"- **Model:** `{self.resolve_model(ctx)}`",
            f"- **Scanned Files:** {total_files}",
            f"- **Top Directories:** {', '.join(top_dirs[:12]) or '(none)'}",
            "",
            "## Language / File Breakdown",
        ]
        for ext, cnt in top_exts:
            lines.append(f"- `{ext}`: {cnt} file(s)")

        rep_path = out_dir / "research_report.md"
        rep_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        ctx.record_written_file(str(rep_path))
        ctx.add_artifact("report", str(rep_path), "Workspace Research Report", {"domain": "research"})
        ctx.emit("tool", self.name, f"Scanned {total_files} files across {len(top_dirs)} folders -> research_report.md")

        return AgentResult(
            ok=True,
            agent=self.name,
            summary=f"Audited {total_files} files across {len(top_dirs)} workspace folders.",
            outputs={"total_files": total_files, "top_dirs": top_dirs[:12], "extensions": dict(top_exts)},
            artifacts=[{"kind": "report", "path": str(rep_path), "title": "Workspace Research Report"}],
            written_files=[str(rep_path)],
        )
