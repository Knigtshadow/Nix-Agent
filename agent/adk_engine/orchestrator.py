"""Central ADK OrchestratorAgent for Nix Agent 2 & Nix Studio."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .auto_selector import AutoSelection, auto_select_plan, classify_goal_domains
from .base import MODEL_ROUTING, AgentContext, AgentResult, BaseAgent
from .brain_router import DagNode, ThreadSafeBlackboard, plan_dag_with_llm, run_self_healing_dag
from .llm_bridge import adk_brain_status
from .telemetry_otel import get_telemetry_exporter
from .memory_bridge import AdkMemoryBridge
from .guardrails import ActionSafetyAgent, PolicyGuardian, sanitize_untrusted_text
from .self_improvement import SelfImprovementEngine
from .task_director import (
    AntiStallObserver,
    ContextCacheManager,
    QuotaBudgetTracker,
    ThoughtSignatureLedger,
    check_ambiguity_gate,
    select_thinking_level,
)
from .workflows import LoopAgent, ParallelAgent, SequentialAgent


def _is_multilingual_or_nontrivial(goal: str, selection: AutoSelection) -> bool:
    """Determine whether a goal should invoke LLM DAG decomposition."""
    if selection.topology == "dag":
        return True
    if selection.complexity_score >= 4 or len(selection.domains) > 1:
        return True
    # Detect non-ASCII scripts (e.g., Arabic, CJK, Cyrillic) where semantic planning shines
    return any(ord(ch) > 127 for ch in (goal or ""))


class OrchestratorAgent(BaseAgent):
    """Plans work using Gemini 4 Carbon/Neon, routes via DAG/topology, and self-heals with Critic inside the loop."""

    name = "OrchestratorAgent"
    model_tier = "orchestrator"

    def __init__(
        self,
        subagents: Optional[Dict[str, BaseAgent]] = None,
        verifier: Optional[Callable[[AgentContext, AgentResult], List[str]]] = None,
        max_iterations: int = 2,
    ) -> None:
        super().__init__(name="OrchestratorAgent", model_tier="orchestrator")
        self.subagents: Dict[str, BaseAgent] = subagents or {}
        self.verifier = verifier
        self.max_iterations = max(1, int(max_iterations))

    def register_subagent(self, domain: str, agent: BaseAgent) -> None:
        self.subagents[domain] = agent

    def _resolve_available_models(self, ctx: AgentContext) -> Optional[List[str]]:
        explicit = ctx.get_state("available_models")
        if isinstance(explicit, list) and explicit:
            return [str(m) for m in explicit if m]
        try:
            st = adk_brain_status()
            models = st.get("available_models")
            if isinstance(models, list) and models:
                return [str(m) for m in models if m]
        except Exception:
            pass
        return None

    def execute(self, ctx: AgentContext) -> AgentResult:
        _otel = get_telemetry_exporter(Path(ctx.workspace) / 'data' / 'adk' / 'otel_spans.jsonl') if ctx.workspace else get_telemetry_exporter()
        with _otel.span('orchestrator.execute', attributes={'component': 'OrchestratorAgent', 'task_id': ctx.task_id}):
            return self._execute_traced(ctx)

    def _execute_traced(self, ctx: AgentContext) -> AgentResult:
        # Pillar 4: Indirect Prompt Injection check + PolicyGuardian & ActionSafetyAgent initialization
        clean_goal, ipi_flags = sanitize_untrusted_text(ctx.goal)
        if ipi_flags:
            ctx.emit('security', self.name, f'Neutralized {len(ipi_flags)} indirect prompt-injection pattern(s)')
            ctx.goal = clean_goal
        amb = check_ambiguity_gate(ctx.goal)
        if amb['halt']:
            return AgentResult(ok=False, agent=self.name, summary=amb['reason'], issues=[amb['reason']])
        ctx.set_state('policy_guardian', PolicyGuardian(ctx.workspace))
        ctx.set_state('action_safety_agent', ActionSafetyAgent())
        ctx.set_state('anti_stall_observer', AntiStallObserver(max_iterations=max(8, self.max_iterations * 4)))
        ctx.set_state('thought_ledger', ThoughtSignatureLedger())
        ctx.set_state('context_cache', ContextCacheManager())
        ctx.set_state('quota_tracker', QuotaBudgetTracker())
        mem = AdkMemoryBridge(ctx.workspace)
        self_imp = SelfImprovementEngine(ctx.workspace)
        learned_guardrails = self_imp.recall_guardrails(ctx.goal, limit=6)
        if learned_guardrails:
            ctx.state['learned_guardrails'] = learned_guardrails
            ctx.emit('thought', self.name, f'Loaded {len(learned_guardrails)} verified procedural guardrail(s) from SelfImprovementEngine')
        recalled = mem.recall_for_goal(ctx.goal)
        ctx.set_state("recalled_memory", recalled)
        if recalled.get("skills"):
            ctx.emit("thought", self.name, f"Recalled {len(recalled['skills'])} matching procedural skill(s)")

        available_models = self._resolve_available_models(ctx)
        selection = auto_select_plan(ctx.goal, available_models=available_models)

        # Apply auto-selected models & loop budget unless caller explicitly overrode
        if not ctx.get_state("manual_models"):
            ctx.orchestrator_model = selection.orchestrator_model
            ctx.executor_model = selection.executor_model

        # Plan DAG via LLM for non-trivial or multilingual goals (graceful offline fallback inside)
        available_domains = list(self.subagents.keys()) or ["research", "code", "design", "video"]
        dag_nodes: List[DagNode] = []
        if _is_multilingual_or_nontrivial(ctx.goal, selection):
            dag_nodes = plan_dag_with_llm(
                ctx.goal,
                available_domains=available_domains,
                model=ctx.orchestrator_model,
                workspace=ctx.workspace,
                effort=selection.effort,
                live=ctx.get_state("live_llm"),
                llm_caller=ctx.get_state("dag_llm_caller"),
            )

        # Derive active domains from DAG if planned, otherwise from auto_selector
        if dag_nodes:
            domains = list(dict.fromkeys(n.domain for n in dag_nodes if n.domain in self.subagents))
            if not domains:
                domains = selection.domains
        else:
            domains = selection.domains

        # Honor explicit topology override if supplied, else selection.topology
        topology = str(ctx.get_state("topology_override") or selection.topology).strip().lower()
        has_dag_deps = any(bool(n.depends_on) for n in dag_nodes)
        use_dag = (topology == "dag" and bool(dag_nodes)) or (len(dag_nodes) > 1 and has_dag_deps)

        ctx.set_state("auto_selection", selection.to_dict())
        ctx.set_state("domains", domains)
        ctx.set_state("dag_plan", [n.to_dict() for n in dag_nodes])
        ctx.set_state(
            "model_routing",
            {
                "orchestrator": ctx.orchestrator_model,
                "executor": ctx.executor_model,
                "effort": selection.effort,
                "thinking_level": select_thinking_level(ctx.goal, complexity_score=selection.complexity_score, multi_agent=len(domains) > 1),
                "topology": "dag" if use_dag else topology,
                "available_models": available_models or [],
                "defaults": MODEL_ROUTING,
            },
        )
        ctx.emit("thought", self.name, selection.rationale, {"auto_selection": selection.to_dict()})

        steps = [
            {
                "title": f"Auto-select & plan ({', '.join(domains)} · {ctx.orchestrator_model})",
                "status": "in_progress",
            }
        ]
        if use_dag:
            for n in dag_nodes:
                steps.append({"title": f"DAG [{n.domain}] {n.title}", "status": "pending"})
        else:
            for d in domains:
                steps.append({"title": f"Execute {d} subagent workflow", "status": "pending"})
        steps.append({"title": "Verify outputs (Critic) & finalize checkpoint", "status": "pending"})
        ctx.set_steps(steps, agent=self.name)
        ctx.update_step(0, "done", agent=self.name)

        selected: List[BaseAgent] = []
        for idx, d in enumerate(domains, start=1):
            ag = self.subagents.get(d)
            if ag:
                if not use_dag:
                    ctx.update_step(idx, "in_progress", agent=self.name)
                selected.append(ag)

        if not selected:
            ctx.update_step(len(steps) - 1, "failed", agent=self.name)
            return AgentResult(
                ok=False,
                agent=self.name,
                summary=f"No subagents registered for domains: {domains}",
                issues=[f"Missing subagents for {domains}"],
            )

        effective_iters = (
            max(self.max_iterations, selection.max_iterations)
            if ctx.get_state("auto_iters", True)
            else self.max_iterations
        )

        from .agents.critic import CriticSubagent

        critic_node: BaseAgent = ctx.get_state("critic_override") or CriticSubagent()

        if use_dag:
            for idx in range(1, len(dag_nodes) + 1):
                ctx.update_step(idx, "in_progress", agent=self.name)
            bb = ThreadSafeBlackboard(
                initial_state={"goal": ctx.goal, "domains": domains},
                cancel_event=ctx.cancel_event,
                pause_event=ctx.pause_event,
            )
            res = run_self_healing_dag(
                nodes=dag_nodes,
                subagents=self.subagents,
                ctx=ctx,
                verifier=self.verifier,
                critic=critic_node,
                blackboard=bb,
                max_iterations=effective_iters,
            )
        else:
            if len(selected) > 1 and topology == "sequential":
                work_node: BaseAgent = SequentialAgent(selected, name="DomainSequence", checkpoint=True)
            elif len(selected) > 1:
                work_node = ParallelAgent(selected, name="DomainFanOut")
            else:
                work_node = selected[0]

            # CriticSubagent runs INSIDE LoopAgent so any critic defect triggers self-healing retries
            loop_node = LoopAgent(
                worker=work_node,
                verifier=self.verifier,
                critic=critic_node,
                max_iterations=effective_iters,
                name="AdkVerificationLoop",
            )
            res = loop_node.run(ctx)

        # Gate lesson recording STRICTLY on res.ok (only record when self-healing actually succeeded)
        healed_issues = ctx.get_state("healed_from_issues") or ctx.get_state("last_verify_issues")
        if res.ok and ctx.get_state("had_verify_issues") and healed_issues:
            mem.record_lesson(
                trigger=ctx.goal[:120],
                lesson=f"Self-healed issues: {'; '.join(str(x) for x in healed_issues[:3])}",
                domain=domains[0] if domains else "code",
            )

        for idx in range(1, len(steps) - 1):
            ctx.update_step(idx, "done" if res.ok else "failed", agent=self.name)
        ctx.update_step(len(steps) - 1, "done" if res.ok else "failed", agent=self.name)

        ckpt = ctx.save_checkpoint()
        mem.record_episode(ctx.task_id, ctx.goal, domains, res.ok, res.artifacts)
        ctx.emit(
            "done",
            self.name,
            res.summary,
            {
                "ok": res.ok,
                "checkpoint": ckpt,
                "domains": domains,
                "topology": "dag" if use_dag else topology,
                "auto_selection": selection.to_dict(),
            },
        )

        res.outputs["domains"] = domains
        res.outputs["topology"] = "dag" if use_dag else topology
        res.outputs["auto_selection"] = selection.to_dict()
        res.outputs["checkpoint"] = ckpt
        res.outputs["orchestrator_model"] = ctx.orchestrator_model
        res.outputs["executor_model"] = ctx.executor_model
        if dag_nodes:
            res.outputs["dag_plan"] = [n.to_dict() for n in dag_nodes]
        return res
