"""Local Front-Edge Prompt Interpreter, Reviewer & Enhancer for Nix-Agent-2.

Runs directly on the tablet (Termux) or PC before dispatching jobs over the
Google Drive Bus or local ADK engine:
  - Interprets raw user goals (including voice-to-text / multilingual prompts)
  - Decomposes complex requests into grouped Tasks & Subtasks with acceptance criteria
  - Enhances prompts with workspace context, Nix-Agent-2 rules, and zero-paid-API defaults
  - Works 100% locally with zero paid token billing
"""

from __future__ import annotations

import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class SubtaskSpec:
    id: str
    title: str
    domain: str = "general"
    status: str = "queued"  # queued | running | done | failed | healing
    healer_agent: str = ""
    error: str = ""
    output: str = ""


@dataclass
class TaskGroupSpec:
    id: str
    title: str
    status: str = "queued"  # queued | running | done | failed
    subtasks: List[SubtaskSpec] = field(default_factory=list)


@dataclass
class EnhancedPromptPlan:
    plan_id: str
    raw_prompt: str
    enhanced_prompt: str
    intent: str
    domains: List[str]
    groups: List[TaskGroupSpec]
    constraints: List[str]
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


_DOMAIN_KEYWORDS = {
    "code": ("code", "python", "js", "html", "css", "app", "apk", "api", "server", "bug", "fix", "build", "script", "backend", "frontend"),
    "video": ("video", "reel", "edit", "ffmpeg", "after effects", "premiere", "caption", "audio", "montage", "cutout"),
    "design": ("design", "ui", "ux", "slide", "deck", "pptx", "logo", "icon", "poster", "theme", "animation", "three.js"),
    "research": ("research", "compare", "analyze", "audit", "find", "report", "benchmark", "investigate", "summary"),
}


class LocalPromptEnhancer:
    """Zero-token-cost local interpreter & prompt enhancer for tablet and PC front-edge."""

    def detect_domains(self, text: str) -> List[str]:
        low = str(text or "").lower()
        found = [dom for dom, kws in _DOMAIN_KEYWORDS.items() if any(k in low for k in kws)]
        return found or ["code"]

    def interpret_and_enhance(
        self,
        raw_prompt: str,
        *,
        workspace_rules: Optional[List[str]] = None,
        context_files: Optional[List[str]] = None,
    ) -> EnhancedPromptPlan:
        cleaned = re.sub(r"\s+", " ", str(raw_prompt or "").strip())
        domains = self.detect_domains(cleaned)
        intent = "multi_agent_task" if len(domains) > 1 or len(cleaned.split()) > 14 else "focused_task"

        constraints = [
            "Produce real production code only — no prototypes or mock stubs unless explicitly requested.",
            "Preserve existing modular frontend/ UI layout and styles.",
            "Use local ADK / signed-in free backends — zero paid API token billing.",
            "Verify every output deterministically before marking complete.",
        ]
        if workspace_rules:
            for r in workspace_rules:
                if r and r not in constraints:
                    constraints.append(str(r))

        plan_id = f"plan_{uuid.uuid4().hex[:8]}"
        groups: List[TaskGroupSpec] = [
            TaskGroupSpec(
                id="grp_interpret",
                title="Interpret & Architect Execution Plan",
                status="queued",
                subtasks=[
                    SubtaskSpec(id="st_ctx", title="Index workspace context & constraints", domain="research"),
                    SubtaskSpec(id="st_spec", title="Finalize structured task specification", domain=domains[0]),
                ],
            ),
            TaskGroupSpec(
                id="grp_execute",
                title=f"Execute Core Work ({', '.join(domains).upper()})",
                status="queued",
                subtasks=[
                    SubtaskSpec(id=f"st_exec_{i+1}", title=f"Run {dom} subagent deliverables", domain=dom)
                    for i, dom in enumerate(domains)
                ],
            ),
            TaskGroupSpec(
                id="grp_verify",
                title="Verify, Self-Heal & Package Outputs",
                status="queued",
                subtasks=[
                    SubtaskSpec(id="st_test", title="Run automated syntax & contract checks", domain="code"),
                    SubtaskSpec(id="st_pkg", title="Sync verified artifacts & summary to client", domain="general"),
                ],
            ),
        ]

        files_line = f"\nAttached Context Files: {', '.join(context_files)}" if context_files else ""
        enhanced = (
            f"OBJECTIVE:\n{cleaned}{files_line}\n\n"
            f"TARGET DOMAINS: {', '.join(domains)}\n"
            f"EXECUTION PHASES:\n"
            + "\n".join(
                f"  {idx+1}. {g.title}: " + "; ".join(st.title for st in g.subtasks)
                for idx, g in enumerate(groups)
            )
            + "\n\nHARD CONSTRAINTS:\n"
            + "\n".join(f"  - {c}" for c in constraints)
        )

        return EnhancedPromptPlan(
            plan_id=plan_id,
            raw_prompt=cleaned,
            enhanced_prompt=enhanced,
            intent=intent,
            domains=domains,
            groups=groups,
            constraints=constraints,
        )
