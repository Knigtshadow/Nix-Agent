"""
master_agent.py — Single Unified MasterAgent for Nix Agent 2.

Merges all Nix Agent 2 subagents behind one clean entry point directed by the
OrchestratorAgent, with zero prototypes or mock fallbacks.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from .orchestrator import OrchestratorAgent


class MasterAgent:
    """Top-level unified agent combining Orchestrator + all specialized subagents."""

    def __init__(self, workspace_root: str | Path | None = None) -> None:
        root = Path(workspace_root) if workspace_root else Path(__file__).resolve().parents[2]
        self.workspace_root = root
        self.orchestrator = OrchestratorAgent(workspace_root=root)

    def run(self, prompt: str, context: Dict[str, Any] | None = None) -> Dict[str, Any]:
        return self.orchestrator.orchestrate(prompt, context=context)

    def status(self) -> Dict[str, Any]:
        return {
            "ok": True,
            "architecture": "Unified MasterAgent + OrchestratorAgent + 6 Production Subagents",
            "workspace_root": str(self.workspace_root),
            "subagents": self.orchestrator.list_subagents(),
            "prototypes_present": False,
        }


_SINGLETON: MasterAgent | None = None


def get_master_agent(workspace_root: str | Path | None = None) -> MasterAgent:
    global _SINGLETON
    if _SINGLETON is None:
        _SINGLETON = MasterAgent(workspace_root=workspace_root)
    return _SINGLETON
