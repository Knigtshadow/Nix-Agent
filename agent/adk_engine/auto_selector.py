"""Intelligent Auto-Selection Router for Orion ADK Engine.

Automatically selects the optimal model tier, thinking effort, workflow topology
(`single` | `sequential` | `parallel` | `dag`), specialist subagents, and LoopAgent
verification budget for any user goal (English, Arabic, or multilingual).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, asdict
from typing import Any, Dict, List, Optional

from .base import MODEL_ROUTING

_DOMAIN_RULES: Dict[str, List[str]] = {
    "video": [
        r"\bvideo\b",
        r"\bmotion\b",
        r"\bafter effects\b",
        r"\bpremiere\b",
        r"\bffmpeg\b",
        r"\bremotion\b",
        r"\breel\b",
        r"\bclip\b",
        r"\btrailer\b",
        r"\bsubtitle|caption|edit\s+video",
        # Arabic video/montage cues
        r"فيديو|مونتاج|ريلز?|مقطع|موشن|ترجمة\s*فيديو|تعديل\s*فيديو|برومو",
    ],
    "design": [
        r"\bpowerpoint\b",
        r"\bpptx\b",
        r"\bslide|deck|presentation\b",
        r"\bgraphic\b",
        r"\blogo\b",
        r"\bicon\s*pack\b",
        r"\bbanner\b",
        r"\bposter\b",
        r"\bbrand|ui\s*mockup",
        # Arabic design/presentation cues
        r"تصميم|باوربوينت|عرض\s*تقديمي|شرائح|شعار|لوجو|بوستر|بنر|هوية\s*بصرية|انفوجرافيك",
    ],
    "research": [
        r"\bresearch\b",
        r"\baudit\b",
        r"\banalyze|analyse\b",
        r"\barchitecture\b",
        r"\bcompare\b",
        r"\breport\b",
        r"\bexplain\s+codebase|inspect",
        # Arabic research/analysis cues
        r"بحث|تحليل|تقرير|مقارنة|مراجعة|فحص|دراسة|استكشاف",
    ],
    "code": [
        r"\bcode|coding\b",
        r"\bapp|application\b",
        r"\bplugin\b",
        r"\bwebsite|web\s*app|frontend|backend\b",
        r"\bapi|server|python|javascript|typescript|android|apk\b",
        r"\brefactor|debug|fix|build|implement|create\b",
        # Arabic coding/software cues
        r"كود|برمجة|تطبيق|موقع|سيرفر|خادم|إصلاح|تطوير|بايثون|سكريبت|أداة",
    ],
}

_COMPLEXITY_SIGNALS = [
    r"\bfull\b",
    r"\bcomplete\b",
    r"\bend[- ]to[- ]end\b",
    r"\bmulti[- ]",
    r"\barchitecture\b",
    r"\bproduction\b",
    r"\bplugin\b",
    r"\bdeploy\b",
    r"\brefactor\b",
    r"\bintegrate\b",
    r"\bpipeline\b",
    r"كامل|متكامل|احترافي|إنتاج|معمارية|دمج|تطوير\s*شامل",
]

_DAG_DEPENDENCY_CUES = [
    r"\bthen\b",
    r"\bafter\s+that\b",
    r"\bfirst\b.*\bthen\b",
    r"\bpipeline\b",
    r"\bend[- ]to[- ]end\b",
    r"\bstep\s+by\s+step\b",
    r"\bworkflow\b",
    r"ثم|بعد\s*ذلك|وبعدين|أولاً.*ثانياً|خطوة\s*بخطوة",
]


@dataclass
class AutoSelection:
    domains: List[str]
    orchestrator_model: str
    executor_model: str
    effort: str
    topology: str  # single | sequential | parallel | dag
    max_iterations: int
    complexity_score: int
    rationale: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def classify_goal_domains(goal: str) -> List[str]:
    """Single source of truth for multilingual regex domain classification."""
    low = (goal or "").lower().strip()
    domains: List[str] = []
    for dom, pats in _DOMAIN_RULES.items():
        if any(re.search(p, low) for p in pats):
            domains.append(dom)
    return domains or ["code"]


def auto_select_plan(goal: str, available_models: Optional[List[str]] = None) -> AutoSelection:
    """Analyze a goal and automatically choose optimal models, effort, topology & subagents."""
    low = (goal or "").lower().strip()
    domains = classify_goal_domains(low)

    # Complexity scoring (1..10)
    score = 2 + len(domains) * 2
    score += sum(1 for p in _COMPLEXITY_SIGNALS if re.search(p, low))
    if len(low) > 120:
        score += 1
    score = max(1, min(10, score))

    # Pick models from Antigravity / Orion lineup
    if score >= 6 or len(domains) >= 2:
        orch_model = MODEL_ROUTING["orchestrator"]["model"]  # gemini-4-carbon
        exec_model = MODEL_ROUTING["executor"]["model"]      # gemini-4-hydrogen
        effort = "High" if score >= 8 else "Medium"
    elif "video" in domains or "design" in domains:
        orch_model = MODEL_ROUTING["generalist"]["model"]    # gemini-4-neon
        exec_model = MODEL_ROUTING["executor"]["model"]      # gemini-4-hydrogen
        effort = "Medium"
    else:
        orch_model = MODEL_ROUTING["generalist"]["model"]    # gemini-4-neon
        exec_model = MODEL_ROUTING["executor"]["model"]      # gemini-4-hydrogen
        effort = "Low" if score <= 3 else "Medium"

    # Respect available_models if caller supplies a restricted pool
    if available_models:
        avail_low = {m.lower(): m for m in available_models if isinstance(m, str) and m.strip()}
        if avail_low:
            if orch_model.lower() not in avail_low:
                for cand in (
                    MODEL_ROUTING["generalist"]["model"],
                    MODEL_ROUTING["orchestrator"]["model"],
                    MODEL_ROUTING["backup"]["model"],
                    MODEL_ROUTING["executor"]["model"],
                ):
                    if cand.lower() in avail_low:
                        orch_model = avail_low[cand.lower()]
                        break
                else:
                    orch_model = next(iter(avail_low.values()))
            if exec_model.lower() not in avail_low:
                for cand in (
                    MODEL_ROUTING["executor"]["model"],
                    MODEL_ROUTING["generalist"]["model"],
                    MODEL_ROUTING["backup"]["model"],
                    MODEL_ROUTING["orchestrator"]["model"],
                ):
                    if cand.lower() in avail_low:
                        exec_model = avail_low[cand.lower()]
                        break
                else:
                    exec_model = orch_model

    has_dag_cue = any(re.search(p, low) for p in _DAG_DEPENDENCY_CUES)
    if len(domains) > 1 and ("research" in domains or has_dag_cue or score >= 7):
        topology = "dag"
    elif len(domains) > 1:
        topology = "parallel"
    elif score >= 6 or has_dag_cue:
        topology = "sequential"
    else:
        topology = "single"

    max_iters = 3 if score >= 7 else (2 if score >= 4 else 1)
    rationale = (
        f"Auto-selected {orch_model} (Orchestrator, {effort}) + {exec_model} (Executor) "
        f"using {topology} topology across [{', '.join(domains)}] (complexity {score}/10, "
        f"LoopAgent max_iterations={max_iters})."
    )
    return AutoSelection(
        domains=domains,
        orchestrator_model=orch_model,
        executor_model=exec_model,
        effort=effort,
        topology=topology,
        max_iterations=max_iters,
        complexity_score=score,
        rationale=rationale,
    )
