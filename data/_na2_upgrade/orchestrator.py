"""
orchestrator.py — OrchestratorAgent for Nix Agent 2 Unified Engine.

Interprets user prompts, selects the exact subagent pipeline, manages the shared
Blackboard message bus, and runs the CriticSubagent QA gate before returning.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Dict, List

from .prompt_interpreter import PromptInterpreter
from .subagents import (
    BaseSubagent,
    Blackboard,
    CodingSubagent,
    ComputerActionSubagent,
    CriticSubagent,
    DesignSubagent,
    ResearchSubagent,
    VideoProductionSubagent,
)


class OrchestratorAgent:
    """Directs specialized subagents based on deep prompt interpretation."""

    def __init__(self, workspace_root: Path, output_dir: Path | None = None) -> None:
        self.workspace_root = Path(workspace_root)
        self.output_dir = Path(output_dir) if output_dir else (self.workspace_root / "data" / "unified_outputs")
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.interpreter = PromptInterpreter()

        self.subagents: Dict[str, BaseSubagent] = {
            "video": VideoProductionSubagent(self.output_dir / "videos"),
            "code": CodingSubagent(self.workspace_root),
            "computer_action": ComputerActionSubagent(),
            "design": DesignSubagent(self.workspace_root / "Frontend"),
            "research": ResearchSubagent(),
            "critic": CriticSubagent(),
        }

    def list_subagents(self) -> List[Dict[str, Any]]:
        return [{"name": k, "capabilities": v.capabilities} for k, v in self.subagents.items()]

    def orchestrate(self, prompt: str, context: Dict[str, Any] | None = None) -> Dict[str, Any]:
        task_id = f"na2_{uuid.uuid4().hex[:8]}"
        parsed = self.interpreter.interpret(prompt)
        spec = parsed.to_dict()
        if context:
            spec["context"] = context

        board = Blackboard(task_id=task_id, prompt=prompt)
        board.post("master_agent", "orchestrator", "dispatch", {
            "primary_intent": parsed.primary_intent,
            "routed_subagents": parsed.subagents,
            "confidence": parsed.confidence,
        })

        ordered = [s for s in parsed.subagents if s in self.subagents and s != "critic"]
        if not ordered:
            ordered = ["research"]

        for name in ordered:
            sub = self.subagents[name]
            board.post("orchestrator", name, "dispatch", {"task_id": task_id, "intent": parsed.primary_intent})
            out = sub.run(board, spec)
            board.subagent_outputs[name] = out
            board.post(name, "orchestrator", "result", {"ok": out.get("ok", False)})

        qa = self.subagents["critic"].run(board, spec)
        board.subagent_outputs["critic"] = qa

        return {
            "ok": bool(qa.get("ok", False)),
            "task_id": task_id,
            "interpreted": spec,
            "routed_subagents": ordered + ["critic"],
            "outputs": board.subagent_outputs,
            "artifacts": board.artifacts,
            "communication_trace": board.to_trace(),
        }
