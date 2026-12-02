"""Domain specialist subagents for Nix Agent 2 ADK Engine."""

from __future__ import annotations

from typing import Optional

from ..base import AgentContext, AgentResult
from ..orchestrator import OrchestratorAgent
from .coder import CoderSubagent
from .critic import CriticSubagent, rank_relevant_files
from .design import DesignSubagent
from .research import ResearchSubagent
from .video import VideoSubagent


def default_verifier(ctx: AgentContext, res: AgentResult) -> list[str]:
    """Cross-domain verification hook for LoopAgent."""
    from pathlib import Path

    issues: list[str] = []
    for fpath in res.written_files:
        p = Path(fpath)
        if not p.exists() or p.stat().st_size == 0:
            issues.append(f"Missing or empty artifact: {fpath}")
            continue
        if fpath.endswith(".py"):
            import py_compile

            try:
                py_compile.compile(fpath, doraise=True)
            except Exception as exc:
                issues.append(f"Python syntax error in {fpath}: {exc}")
    return issues


def build_default_orchestrator(max_iterations: int = 2) -> OrchestratorAgent:
    """Create the default Nix Agent 2 ADK Orchestrator wired with all 4 specialist subagents."""
    orch = OrchestratorAgent(
        subagents={
            "code": CoderSubagent(),
            "video": VideoSubagent(),
            "design": DesignSubagent(),
            "research": ResearchSubagent(),
        },
        verifier=default_verifier,
        max_iterations=max_iterations,
    )
    return orch


__all__ = [
    "CoderSubagent",
    "CriticSubagent",
    "VideoSubagent",
    "DesignSubagent",
    "ResearchSubagent",
    "rank_relevant_files",
    "build_default_orchestrator",
    "default_verifier",
]
