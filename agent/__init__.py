"""Orion — Unified Root Agent Package.

Houses all agentic brains, ADK orchestration, memory/policy layers, and
provider/MCP bridges in a single top-level package cleanly separated from
`tools/` (HTTP server & system utilities) and `frontend/` (modular UI).
"""

from __future__ import annotations
try:
    import tools.silent_subprocess  # noqa: F401
except Exception:
    pass

import importlib
import sys
from pathlib import Path

AGENT_DIR = Path(__file__).resolve().parent
ROOT_DIR = AGENT_DIR.parent
for _p in (str(AGENT_DIR), str(ROOT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from .adk_engine import (
    AdkMemoryBridge,
    AdkTaskManager,
    AgentContext,
    OrchestratorAgent,
    adk_brain_status,
    auto_select_plan,
    call_adk_llm,
    detect_device_profile,
    execute_device_command,
    get_task_manager,
)

# Lazy submodule map to expose production modules without circular imports.
_LAZY_SUBMODULES = {
    "memory_fts": ".memory_fts",
    "mcp_pool": ".mcp_pool",
    "worktree_runner": ".worktree_runner",
    "brain_router": ".adk_engine.brain_router",
    "orion_sdk": ".orion_sdk",
    "orion_core": ".orion_core",
    "swarm_monitor": ".swarm_monitor",
    "nous_portal_oauth": ".adk_engine.nous_portal_oauth",
    "nous_free_models": ".adk_engine.nous_free_models",
    "nous_swarm": ".adk_engine.nous_swarm",
}


def __getattr__(name: str):
    if name in _LAZY_SUBMODULES:
        mod = importlib.import_module(_LAZY_SUBMODULES[name], __name__)
        globals()[name] = mod
        return mod
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))


__all__ = [
    "AGENT_DIR",
    "ROOT_DIR",
    "AdkMemoryBridge",
    "AdkTaskManager",
    "AgentContext",
    "OrchestratorAgent",
    "adk_brain_status",
    "auto_select_plan",
    "brain_router",
    "call_adk_llm",
    "detect_device_profile",
    "execute_device_command",
    "get_task_manager",
    "mcp_pool",
    "memory_fts",
    "worktree_runner",
    "nous_portal_oauth",
    "nous_free_models",
    "nous_swarm",
]
