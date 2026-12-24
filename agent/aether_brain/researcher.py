"""Researcher Organ: Live Scene Graph + Memory + Learning + Local Runtime Intelligence."""

from __future__ import annotations

from typing import Any, Dict

from ..core.dispatcher import DISPATCHER
from ..core.state import STATE
from ..runtime import LOCAL_RUNTIME
from ..tools import TOOL_REGISTRY
from .learning import LEARNING
from .memory import MEMORY


class ResearcherAgent:
    """Gathers structured context from Blender, Memory, Learning, and E:\\Model before Brain plans."""

    def research(self, raw_prompt: str) -> Dict[str, Any]:
        STATE.phase = "RESEARCHING"
        STATE.active_organ = "RESEARCHER"
        STATE.set_cursor_target(
            role="critic",
            action_label="Researching Scene & Memory",
            detail_label="Auditing layers, lessons & models",
            pulse=True,
        )

        scene_res = DISPATCHER.run_sync(lambda: TOOL_REGISTRY.execute("inspect_scene", {"include_materials": True}))
        scene_summary = scene_res.get("scene", {}) if isinstance(scene_res, dict) else {}

        recalled_memories = MEMORY.recall(raw_prompt, limit=4)
        user_prefs = MEMORY.get_preferences()
        relevant_lessons = LEARNING.get_relevant_lessons(raw_prompt, limit=8)
        local_models = LOCAL_RUNTIME.scan_models()

        brief = {
            "raw_prompt": raw_prompt,
            "scene_summary": scene_summary,
            "recalled_memories": recalled_memories,
            "user_preferences": user_prefs,
            "lessons": relevant_lessons,
            "available_local_models": [
                {"id": m.id, "size_gb": m.size_gb, "vision": m.supports_vision}
                for m in local_models
            ],
            "available_tools": [t.name for t in TOOL_REGISTRY.list_specs()],
        }
        STATE.log(
            f"Researcher brief ready: {scene_summary.get('object_count', 0)} scene objs, "
            f"{len(recalled_memories)} memories, {len(relevant_lessons)} lessons, {len(local_models)} local models."
        )
        return brief


RESEARCHER = ResearcherAgent()
