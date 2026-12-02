"""Complexity Router & Milestone Checklist Manager (`task.md`) for Task Agent pro.

Replicates Gemini's exact task-tracking logic offline:
- Evaluates whether a goal is Fast-Path (direct single-phase lookup/command)
  or Complex Multi-Phase (requires a live `task.md` milestone checklist).
- Tracks macro milestones (`pending` -> `in_progress` -> `completed` | `failed`)
  and writes verified facts/outputs beneath each completed milestone into
  `data/checklists/<task_id>_task.md`.
"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, List


class ChecklistManager:
    """Routes Fast-Path vs. Milestone Checklist and persists live task.md files."""

    def __init__(self, data_dir: str | Path) -> None:
        self.dir = Path(data_dir).resolve() / "checklists"
        self.dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def classify_complexity(goal: str, steps: List[Dict[str, Any]], has_blueprint: bool = False) -> str:
        """Return 'fast_path' or 'milestone_checklist' using Gemini complexity criteria."""
        if has_blueprint or len(steps) >= 3:
            return "milestone_checklist"
        low = (goal or "").lower()
        complex_hints = ("build", "refactor", "audit", "compare", "pipeline", "multi", "deploy", "migrate", "benchmark")
        if any(h in low for h in complex_hints) and len(steps) >= 2:
            return "milestone_checklist"
        return "fast_path"

    def _safe_path(self, task_id: str) -> Path:
        raw = str(task_id or "").strip()
        if not raw or ".." in raw or "/" in raw or "\\" in raw or "\x00" in raw:
            raise ValueError(f"Invalid task_id for checklist path: {task_id!r}")
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", raw).strip("._")
        if not safe:
            raise ValueError(f"Invalid task_id for checklist path: {task_id!r}")
        path = (self.dir / f"{safe}_task.md").resolve()
        if not path.is_relative_to(self.dir):
            raise ValueError(f"Checklist path escapes base dir: {path}")
        return path

    def init_checklist(self, task_id: str, goal: str, milestones: List[Dict[str, Any]]) -> Path:
        path = self._safe_path(task_id)
        self._render(path, task_id, goal, milestones)
        return path

    def update_checklist(self, task_id: str, goal: str, milestones: List[Dict[str, Any]]) -> Path:
        path = self._safe_path(task_id)
        self._render(path, task_id, goal, milestones)
        return path

    @staticmethod
    def _render(path: Path, task_id: str, goal: str, milestones: List[Dict[str, Any]]) -> None:
        marks = {"pending": "[ ]", "in_progress": "[/]", "completed": "[x]", "failed": "[!]"}
        lines = [f"# Task Agent pro Checklist — `{task_id}`", f"**Goal:** {goal}", ""]
        for m in milestones:
            st = marks.get(m.get("status", "pending"), "[ ]")
            lines.append(f"- {st} **{m.get('title', 'Untitled milestone')}**")
            if m.get("notes"):
                lines.append(f"  - {m['notes']}")
        content = "\n".join(lines) + "\n"
        fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".chk_", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(content)
            os.replace(tmp_name, path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
