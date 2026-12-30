"""CoALA 4-Tier Memory & Reusable Skill Bridge for Orion ADK Engine."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List


class AdkMemoryBridge:
    """Connects ADK Orchestrator to workspace semantic preferences, episodic runs, and skills."""

    def __init__(self, workspace: str) -> None:
        self.workspace = Path(workspace).resolve()
        self.store_dir = self.workspace / "data" / "adk" / "memory"
        self.store_dir.mkdir(parents=True, exist_ok=True)
        self.skills_file = self.store_dir / "skills.json"
        self.episodic_file = self.store_dir / "episodic.json"
        self.lessons_file = self.store_dir / "ace_lessons.json"

    def _read_json(self, path: Path, default: Any) -> Any:
        if not path.exists():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default

    def _write_json(self, path: Path, data: Any) -> None:
        path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")

    def recall_for_goal(self, goal: str, limit: int = 5) -> Dict[str, Any]:
        """Recall matching procedural skills and recent episodic runs before planning."""
        words = {w.lower() for w in (goal or "").split() if len(w) > 3}
        skills: List[Dict[str, Any]] = self._read_json(self.skills_file, [])
        matched_skills = [
            s for s in skills
            if not words or any(w in (s.get("name", "") + " " + s.get("description", "")).lower() for w in words)
        ][:limit]
        episodic: List[Dict[str, Any]] = self._read_json(self.episodic_file, [])
        recent_runs = episodic[-limit:]
        lessons: List[Dict[str, Any]] = self._read_json(self.lessons_file, [])
        matched_lessons = [
            l for l in lessons
            if not words or any(w in (l.get("lesson", "") + " " + l.get("trigger", "")).lower() for w in words)
        ][:limit]
        return {
            "skills": matched_skills,
            "lessons": matched_lessons,
            "recent_runs": recent_runs,
            "total_skills": len(skills),
            "total_lessons": len(lessons),
            "total_runs": len(episodic),
        }

    def record_lesson(self, trigger: str, lesson: str, domain: str = "code") -> Dict[str, Any]:
        """Store an ACE reflection lesson learned from a self-heal or verification cycle."""
        lessons: List[Dict[str, Any]] = self._read_json(self.lessons_file, [])
        entry = {
            "trigger": trigger[:160],
            "lesson": lesson[:320],
            "domain": domain,
            "created_at": time.time(),
        }
        lessons.insert(0, entry)
        self._write_json(self.lessons_file, lessons[:100])
        return entry

    def record_episode(self, task_id: str, goal: str, domains: List[str], ok: bool, artifacts: List[Dict[str, Any]]) -> None:
        episodic: List[Dict[str, Any]] = self._read_json(self.episodic_file, [])
        episodic.append({
            "task_id": task_id,
            "goal": goal[:240],
            "domains": domains,
            "ok": ok,
            "artifact_count": len(artifacts),
            "timestamp": time.time(),
        })
        self._write_json(self.episodic_file, episodic[-100:])

    def save_skill(self, name: str, description: str, domains: List[str], template_goal: str) -> Dict[str, Any]:
        skills: List[Dict[str, Any]] = self._read_json(self.skills_file, [])
        entry = {
            "id": f"skill-{int(time.time())}",
            "name": name.strip() or "Custom ADK Skill",
            "description": description.strip(),
            "domains": domains or ["code"],
            "template_goal": template_goal.strip(),
            "created_at": time.time(),
        }
        skills = [s for s in skills if s.get("name") != entry["name"]]
        skills.insert(0, entry)
        self._write_json(self.skills_file, skills[:80])
        return entry

    def list_skills(self) -> List[Dict[str, Any]]:
        return self._read_json(self.skills_file, [])
