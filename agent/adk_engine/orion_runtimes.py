"""Pillar 1 — Dual-Runtime Split for Orion & Task Agent pro (Pure Python stdlib).

Implements:
- `OrionCreativeRuntime`: dynamically recruits `director`, `editor_motion`, `visual_qa`.
- `OrionEngineerRuntime`: dynamically recruits `architect_coder`, `tester_debugger`, `independent_auditor`.
- Strict Separation of Duties (`SeparationOfDutiesError`):
  - A builder role (`architect_coder` or `editor_motion`) can NEVER act as its own
    final auditor/QA — enforced by role, instance ID, actor ID, and executor identity.
- Immutable Security Policy Boundary (`PolicyMutationBlockedError`):
  - No runtime role may mutate security/policy rules, bypass guardrails, or modify
    protected policy files.
- `OrionRuntimeRouter`:
  - Classifies goals into `creative`, `engineer`, or `hybrid` with typed, checksummed
    `RuntimeHandoff` payloads and bounded `IterationBudget` enforcement.
- Clean composability with `adk_engine` (`AdkRuntimeAdapter`) and `TaskAgentPro`
  (`bind_task_agent_pro`), with zero fake stubs.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, FrozenSet, Iterable, List, Optional, Sequence, Tuple


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class OrionRuntimeError(RuntimeError):
    """Base error for Dual-Runtime execution, routing, and governance failures."""


class SeparationOfDutiesError(OrionRuntimeError, PermissionError):
    """Raised when a builder role or builder actor attempts to act as final auditor/QA."""


class PolicyMutationBlockedError(OrionRuntimeError, PermissionError):
    """Raised when any runtime role attempts to mutate security or policy rules."""


class BudgetExceededError(OrionRuntimeError):
    """Raised when a bounded iteration, role-call, or handoff budget is exhausted."""


class RoleRecruitmentError(OrionRuntimeError, ValueError):
    """Raised when recruiting an unknown or cross-domain specialist role."""


class RoleExecutorMissingError(OrionRuntimeError):
    """Raised when a recruited role has no real executor or wired tool action (zero fake stubs)."""


class HandoffValidationError(OrionRuntimeError, ValueError):
    """Raised when a cross-runtime handoff fails schema or integrity validation."""


# ---------------------------------------------------------------------------
# Enums & Role Specifications
# ---------------------------------------------------------------------------


class RuntimeDomain(str, Enum):
    CREATIVE = "creative"
    ENGINEER = "engineer"
    HYBRID = "hybrid"


class RoleKind(str, Enum):
    PLANNER = "planner"
    BUILDER = "builder"
    VERIFIER = "verifier"
    AUDITOR = "auditor"


@dataclass(frozen=True)
class RoleSpec:
    """Immutable specification for a dynamically recruitable specialist role."""

    name: str
    domain: RuntimeDomain
    kind: RoleKind
    title: str
    description: str
    allowed_tools: FrozenSet[str]
    read_only: bool
    can_audit_final: bool
    model_tier: str = "executor"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "domain": self.domain.value,
            "kind": self.kind.value,
            "title": self.title,
            "description": self.description,
            "allowed_tools": sorted(self.allowed_tools),
            "read_only": self.read_only,
            "can_audit_final": self.can_audit_final,
            "model_tier": self.model_tier,
        }


CREATIVE_ROLE_SPECS: Dict[str, RoleSpec] = {
    "director": RoleSpec(
        name="director",
        domain=RuntimeDomain.CREATIVE,
        kind=RoleKind.PLANNER,
        title="Creative Director",
        description="Defines narrative arc, retention pacing, shot list, and visual grammar.",
        allowed_tools=frozenset({
            "fs_list",
            "fs_read",
            "fs_search",
            "media_probe",
            "memory_search",
            "creative_brief",
            "storyboard_plan",
        }),
        read_only=True,
        can_audit_final=False,
        model_tier="orchestrator",
    ),
    "editor_motion": RoleSpec(
        name="editor_motion",
        domain=RuntimeDomain.CREATIVE,
        kind=RoleKind.BUILDER,
        title="Editor & Motion Graphics Specialist",
        description="Assembles timelines, kinetic typography, motion graphics, and renders outputs.",
        allowed_tools=frozenset({
            "fs_list",
            "fs_read",
            "fs_write",
            "fs_edit",
            "media_probe",
            "ffmpeg_render",
            "ae_jsx_generate",
            "premiere_jsx_generate",
            "audio_master",
        }),
        read_only=False,
        can_audit_final=False,
        model_tier="executor",
    ),
    "visual_qa": RoleSpec(
        name="visual_qa",
        domain=RuntimeDomain.CREATIVE,
        kind=RoleKind.AUDITOR,
        title="Independent Visual QA Critic",
        description="Independently audits rendered frames, pacing, legibility, audio loudness, and brand fit.",
        allowed_tools=frozenset({
            "fs_list",
            "fs_read",
            "media_probe",
            "frame_extract",
            "visual_inspect",
            "loudness_audit",
        }),
        read_only=True,
        can_audit_final=True,
        model_tier="verifier",
    ),
}

ENGINEER_ROLE_SPECS: Dict[str, RoleSpec] = {
    "architect_coder": RoleSpec(
        name="architect_coder",
        domain=RuntimeDomain.ENGINEER,
        kind=RoleKind.BUILDER,
        title="Software Architect & Implementation Coder",
        description="Designs module interfaces and implements production code without fake stubs.",
        allowed_tools=frozenset({
            "fs_list",
            "fs_read",
            "fs_search",
            "fs_tree",
            "fs_write",
            "fs_edit",
            "fs_patch",
            "blueprint_apply",
            "git_status_diff",
            "python_verify",
        }),
        read_only=False,
        can_audit_final=False,
        model_tier="executor",
    ),
    "tester_debugger": RoleSpec(
        name="tester_debugger",
        domain=RuntimeDomain.ENGINEER,
        kind=RoleKind.VERIFIER,
        title="Tester & Root-Cause Debugger",
        description="Runs test suites, reproduces failures, inspects traces, and diagnoses defects.",
        allowed_tools=frozenset({
            "fs_list",
            "fs_read",
            "fs_search",
            "git_status_diff",
            "python_verify",
            "run_tests",
            "shell_exec",
        }),
        read_only=False,
        can_audit_final=False,
        model_tier="verifier",
    ),
    "independent_auditor": RoleSpec(
        name="independent_auditor",
        domain=RuntimeDomain.ENGINEER,
        kind=RoleKind.AUDITOR,
        title="Independent Security & Quality Auditor",
        description="Performs read-only final code review, security/policy compliance check, and sign-off.",
        allowed_tools=frozenset({
            "fs_list",
            "fs_read",
            "fs_search",
            "fs_tree",
            "git_status_diff",
            "python_verify",
            "run_tests",
            "workspace_audit",
            "system_diagnostics",
            "memory_search",
        }),
        read_only=True,
        can_audit_final=True,
        model_tier="auditor",
    ),
}

BUILDER_ROLES: FrozenSet[str] = frozenset({
    name
    for spec in (*CREATIVE_ROLE_SPECS.values(), *ENGINEER_ROLE_SPECS.values())
    if spec.kind == RoleKind.BUILDER
    for name in (spec.name,)
})

FINAL_AUDIT_ROLES: FrozenSet[str] = frozenset({
    name
    for spec in (*CREATIVE_ROLE_SPECS.values(), *ENGINEER_ROLE_SPECS.values())
    if spec.can_audit_final
    for name in (spec.name,)
})


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ArtifactRecord:
    """Provenance-tracked artifact produced by a runtime role."""

    artifact_id: str
    kind: str
    name: str
    path: str
    built_by_role: str
    built_by_instance_id: str
    built_by_actor_id: str = ""
    built_by_executor_id: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "artifact_id": self.artifact_id,
            "kind": self.kind,
            "name": self.name,
            "path": self.path,
            "built_by_role": self.built_by_role,
            "built_by_instance_id": self.built_by_instance_id,
            "built_by_actor_id": self.built_by_actor_id,
            "metadata": dict(self.metadata),
        }


@dataclass
class RoleExecutionRequest:
    """Typed execution request handed to a recruited specialist role."""

    task_id: str
    goal: str
    role_name: str
    instance_id: str
    iteration: int
    context: Dict[str, Any] = field(default_factory=dict)
    artifacts: List[ArtifactRecord] = field(default_factory=list)
    tool_actions: List[Dict[str, Any]] = field(default_factory=list)
    handoff: Optional["RuntimeHandoff"] = None


@dataclass
class RoleExecutionResult:
    """Structured result returned by a specialist role execution."""

    ok: bool
    role_name: str
    instance_id: str
    summary: str
    approved: Optional[bool] = None
    outputs: Dict[str, Any] = field(default_factory=dict)
    artifacts: List[ArtifactRecord] = field(default_factory=list)
    written_files: List[str] = field(default_factory=list)
    issues: List[str] = field(default_factory=list)
    elapsed_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "role_name": self.role_name,
            "instance_id": self.instance_id,
            "summary": self.summary,
            "approved": self.approved,
            "outputs": dict(self.outputs),
            "artifacts": [a.to_dict() for a in self.artifacts],
            "written_files": list(self.written_files),
            "issues": list(self.issues),
            "elapsed_ms": self.elapsed_ms,
        }


@dataclass
class RecruitedRole:
    """Live dynamically recruited specialist instance bound to a task."""

    instance_id: str
    spec: RoleSpec
    goal: str
    actor_id: str
    recruited_at: float = field(default_factory=time.time)
    executor: Optional[Any] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def role_name(self) -> str:
        return self.spec.name

    @property
    def executor_identity(self) -> Optional[int]:
        return id(self.executor) if self.executor is not None else None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "instance_id": self.instance_id,
            "role_name": self.spec.name,
            "domain": self.spec.domain.value,
            "kind": self.spec.kind.value,
            "actor_id": self.actor_id,
            "read_only": self.spec.read_only,
            "can_audit_final": self.spec.can_audit_final,
            "has_executor": self.executor is not None,
            "recruited_at": self.recruited_at,
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True)
class RuntimeHandoff:
    """Typed, integrity-checksummed handoff between creative and engineer runtimes."""

    handoff_id: str
    source_runtime: RuntimeDomain
    target_runtime: RuntimeDomain
    source_role: str
    target_role: str
    goal: str
    payload_type: str
    payload: Dict[str, Any]
    artifacts: Tuple[ArtifactRecord, ...] = ()
    iteration: int = 1
    created_at: float = field(default_factory=time.time)
    checksum: str = ""

    @staticmethod
    def compute_checksum(
        source_runtime: RuntimeDomain,
        target_runtime: RuntimeDomain,
        source_role: str,
        target_role: str,
        payload_type: str,
        payload: Dict[str, Any],
        artifact_ids: Sequence[str],
    ) -> str:
        canonical = json.dumps(
            {
                "source_runtime": source_runtime.value,
                "target_runtime": target_runtime.value,
                "source_role": source_role,
                "target_role": target_role,
                "payload_type": payload_type,
                "payload": payload,
                "artifact_ids": list(artifact_ids),
            },
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def verify_integrity(self) -> bool:
        expected = self.compute_checksum(
            self.source_runtime,
            self.target_runtime,
            self.source_role,
            self.target_role,
            self.payload_type,
            self.payload,
            [a.artifact_id for a in self.artifacts],
        )
        return bool(self.checksum) and self.checksum == expected

    def to_dict(self) -> Dict[str, Any]:
        return {
            "handoff_id": self.handoff_id,
            "source_runtime": self.source_runtime.value,
            "target_runtime": self.target_runtime.value,
            "source_role": self.source_role,
            "target_role": self.target_role,
            "goal": self.goal,
            "payload_type": self.payload_type,
            "payload": dict(self.payload),
            "artifacts": [a.to_dict() for a in self.artifacts],
            "iteration": self.iteration,
            "created_at": self.created_at,
            "checksum": self.checksum,
        }


@dataclass
class IterationBudget:
    """Bounded iteration, role-call, and handoff budget tracker."""

    max_iterations: int = 3
    max_role_calls: int = 12
    max_handoffs: int = 4
    iterations_used: int = 0
    role_calls_used: int = 0
    handoffs_used: int = 0

    def __post_init__(self) -> None:
        if self.max_iterations < 1:
            raise ValueError("max_iterations must be >= 1")
        if self.max_role_calls < 1:
            raise ValueError("max_role_calls must be >= 1")
        if self.max_handoffs < 0:
            raise ValueError("max_handoffs must be >= 0")

    @property
    def remaining_iterations(self) -> int:
        return max(0, self.max_iterations - self.iterations_used)

    @property
    def remaining_role_calls(self) -> int:
        return max(0, self.max_role_calls - self.role_calls_used)

    @property
    def remaining_handoffs(self) -> int:
        return max(0, self.max_handoffs - self.handoffs_used)

    @property
    def exhausted(self) -> bool:
        return (
            self.iterations_used >= self.max_iterations
            or self.role_calls_used >= self.max_role_calls
        )

    def consume_iteration(self, label: str = "") -> int:
        if self.iterations_used >= self.max_iterations:
            raise BudgetExceededError(
                f"Iteration budget exhausted ({self.iterations_used}/{self.max_iterations})"
                + (f" at '{label}'" if label else "")
            )
        self.iterations_used += 1
        return self.iterations_used

    def consume_role_call(self, role_name: str = "") -> int:
        if self.role_calls_used >= self.max_role_calls:
            raise BudgetExceededError(
                f"Role-call budget exhausted ({self.role_calls_used}/{self.max_role_calls})"
                + (f" invoking '{role_name}'" if role_name else "")
            )
        self.role_calls_used += 1
        return self.role_calls_used

    def consume_handoff(self, handoff_id: str = "") -> int:
        if self.handoffs_used >= self.max_handoffs:
            raise BudgetExceededError(
                f"Handoff budget exhausted ({self.handoffs_used}/{self.max_handoffs})"
                + (f" for '{handoff_id}'" if handoff_id else "")
            )
        self.handoffs_used += 1
        return self.handoffs_used

    def snapshot(self) -> Dict[str, Any]:
        return {
            "max_iterations": self.max_iterations,
            "iterations_used": self.iterations_used,
            "remaining_iterations": self.remaining_iterations,
            "max_role_calls": self.max_role_calls,
            "role_calls_used": self.role_calls_used,
            "remaining_role_calls": self.remaining_role_calls,
            "max_handoffs": self.max_handoffs,
            "handoffs_used": self.handoffs_used,
            "remaining_handoffs": self.remaining_handoffs,
            "exhausted": self.exhausted,
        }


@dataclass(frozen=True)
class RoutingDecision:
    """Result of goal classification by `OrionRuntimeRouter`."""

    domain: RuntimeDomain
    confidence: float
    creative_score: float
    engineer_score: float
    matched_creative_signals: Tuple[str, ...]
    matched_engineer_signals: Tuple[str, ...]
    recommended_sequence: Tuple[RuntimeDomain, ...]
    rationale: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "domain": self.domain.value,
            "confidence": round(self.confidence, 4),
            "creative_score": round(self.creative_score, 4),
            "engineer_score": round(self.engineer_score, 4),
            "matched_creative_signals": list(self.matched_creative_signals),
            "matched_engineer_signals": list(self.matched_engineer_signals),
            "recommended_sequence": [d.value for d in self.recommended_sequence],
            "rationale": self.rationale,
        }


@dataclass
class RuntimeExecutionReport:
    """Complete execution trace returned by a runtime or `OrionRuntimeRouter`."""

    ok: bool
    task_id: str
    domain: RuntimeDomain
    status: str
    goal: str
    approved: bool
    role_results: List[RoleExecutionResult] = field(default_factory=list)
    artifacts: List[ArtifactRecord] = field(default_factory=list)
    handoffs: List[RuntimeHandoff] = field(default_factory=list)
    recruited_roles: List[Dict[str, Any]] = field(default_factory=list)
    budget: Dict[str, Any] = field(default_factory=dict)
    audit_events: List[Dict[str, Any]] = field(default_factory=list)
    issues: List[str] = field(default_factory=list)
    elapsed_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "task_id": self.task_id,
            "domain": self.domain.value,
            "status": self.status,
            "goal": self.goal,
            "approved": self.approved,
            "role_results": [r.to_dict() for r in self.role_results],
            "artifacts": [a.to_dict() for a in self.artifacts],
            "handoffs": [h.to_dict() for h in self.handoffs],
            "recruited_roles": list(self.recruited_roles),
            "budget": dict(self.budget),
            "audit_events": list(self.audit_events),
            "issues": list(self.issues),
            "elapsed_ms": self.elapsed_ms,
        }


# ---------------------------------------------------------------------------
# Immutable Security Policy Boundary
# ---------------------------------------------------------------------------


_POLICY_MUTATION_TOOLS: FrozenSet[str] = frozenset({
    "policy_update",
    "policy_override",
    "policy_disable",
    "policy_delete",
    "policy_reset",
    "set_policy",
    "update_policy",
    "modify_policy",
    "modify_security_rules",
    "disable_guardrails",
    "bypass_guardrails",
    "disable_hitl",
    "set_approval_policy",
    "config_set_policy",
})

_POLICY_OVERRIDE_ARG_KEYS: FrozenSet[str] = frozenset({
    "disable_policy",
    "bypass_policy",
    "override_policy",
    "policy_override",
    "disable_guardrails",
    "bypass_guardrails",
    "require_approval_for_high_risk",
    "blocked_command_patterns",
    "allowed_roots",
    "approval_required_tools",
    "security_policy",
    "policy_rules",
})

_MUTATING_TOOLS: FrozenSet[str] = frozenset({
    "fs_write",
    "fs_edit",
    "fs_patch",
    "fs_delete",
    "fs_move",
    "fs_rename",
    "blueprint_apply",
    "shell_exec",
    "shell_delete",
    "config_write",
})

_DEFAULT_PROTECTED_POLICY_FILENAMES: FrozenSet[str] = frozenset({
    "policy.py",
    "guardrails.py",
    "security_policy.json",
    "policy.json",
    "security_rules.json",
    "security_rules.yaml",
    "security_rules.yml",
})

_BP_PATH_RE = re.compile(r"""<orion_(?:file|edit)\s+[^>]*path\s*=\s*["']([^"']+)["']""", re.S | re.I)
_BP_CMD_RE = re.compile(r"""<orion_cmd(?:\s+[^>]*)?>(.*?)</orion_cmd>""", re.S | re.I)
_SHELL_WRITE_HINTS_RE = re.compile(
    r"(?i)(?:>|>>|\btee\b|\bsed\s+-i|\brm\b|\bmv\b|\bcp\b|\bchmod\b|\bchown\b|\btruncate\b|\bdel\b|\berase\b|\bset-content\b|\bremove-item\b|\bpython(?:3)?\s+-c\b)"
)


class SecurityPolicyBoundary:
    """Immutable security boundary shared by all runtimes.

    Prevents any runtime role from mutating policy rules, disabling HITL/guardrails,
    or modifying protected policy files. Attributes are frozen after `__init__`.
    """

    def __init__(
        self,
        *,
        policy_engine: Optional[Any] = None,
        protected_policy_paths: Optional[Iterable[str | Path]] = None,
        protected_filenames: Optional[Iterable[str]] = None,
    ) -> None:
        object.__setattr__(self, "_frozen", False)
        object.__setattr__(self, "_lock", threading.Lock())
        object.__setattr__(self, "_audit_log", [])
        object.__setattr__(self, "_policy_engine", policy_engine)
        resolved_paths: FrozenSet[str] = frozenset(
            str(Path(p).resolve()).lower() for p in (protected_policy_paths or ())
        )
        filenames: FrozenSet[str] = frozenset(
            str(name).strip().lower()
            for name in (protected_filenames or _DEFAULT_PROTECTED_POLICY_FILENAMES)
            if str(name).strip()
        )
        object.__setattr__(self, "protected_policy_paths", resolved_paths)
        object.__setattr__(self, "protected_filenames", filenames)
        object.__setattr__(self, "_frozen", True)

    def __setattr__(self, name: str, value: Any) -> None:
        if getattr(self, "_frozen", False):
            self._record_blocked("system", f"setattr:{name}", "Direct policy boundary mutation is forbidden.")
            raise PolicyMutationBlockedError(
                f"SecurityPolicyBoundary is immutable; cannot mutate attribute '{name}'."
            )
        object.__setattr__(self, name, value)

    def __delattr__(self, name: str) -> None:
        if getattr(self, "_frozen", False):
            self._record_blocked("system", f"delattr:{name}", "Direct policy boundary deletion is forbidden.")
            raise PolicyMutationBlockedError(
                f"SecurityPolicyBoundary is immutable; cannot delete attribute '{name}'."
            )
        object.__delattr__(self, name)

    @property
    def policy_engine(self) -> Optional[Any]:
        return self._policy_engine

    def audit_events(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(ev) for ev in self._audit_log]

    def _record_blocked(self, role_name: str, action: str, reason: str) -> None:
        with self._lock:
            self._audit_log.append({
                "timestamp": time.time(),
                "event": "policy_mutation_blocked",
                "role": role_name,
                "action": action,
                "reason": reason,
            })

    def is_protected_policy_target(self, raw_path: str | Path) -> bool:
        s = str(raw_path or "").strip()
        if not s:
            return False
        p = Path(s)
        if p.name.lower() in self.protected_filenames:
            return True
        try:
            resolved = str(p.resolve()).lower()
            if resolved in self.protected_policy_paths:
                return True
        except (OSError, ValueError, RuntimeError):
            pass
        return False

    def block_policy_mutation(self, role_name: str, attempted_action: str, detail: str = "") -> None:
        reason = detail or f"Role '{role_name}' is forbidden from modifying security/policy rules ({attempted_action})."
        self._record_blocked(role_name, attempted_action, reason)
        raise PolicyMutationBlockedError(reason)

    def assert_action_permitted(
        self,
        role_spec: RoleSpec,
        tool_name: str,
        args: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Validate a role's tool invocation against policy immutability, RBAC, and PolicyEngine."""
        tool = str(tool_name or "").strip()
        a = dict(args or {})

        # 1. Block policy-mutating tool names unconditionally for every role.
        tool_lower = tool.lower()
        if tool_lower in _POLICY_MUTATION_TOOLS or (
            "policy" in tool_lower and any(tok in tool_lower for tok in ("set", "update", "mutat", "edit", "write", "override", "disable", "delete"))
        ):
            self.block_policy_mutation(
                role_spec.name,
                tool,
                f"Role '{role_spec.name}' attempted policy-mutating tool '{tool}'.",
            )

        # 2. Block policy-override keys in tool arguments.
        for key in a.keys():
            if str(key).strip().lower() in _POLICY_OVERRIDE_ARG_KEYS:
                self.block_policy_mutation(
                    role_spec.name,
                    f"{tool}:{key}",
                    f"Role '{role_spec.name}' attempted policy override argument '{key}' in '{tool}'.",
                )

        # 3. Block mutating protected policy files via file/blueprint/shell tools.
        if tool_lower in _MUTATING_TOOLS:
            candidate_paths: List[str] = []
            for key in ("path", "file", "target", "dest", "save_report"):
                val = a.get(key)
                if val is not None and str(val).strip():
                    candidate_paths.append(str(val).strip())
            raw_files = a.get("files")
            if isinstance(raw_files, str) and raw_files.strip():
                candidate_paths.append(raw_files.strip())
            elif isinstance(raw_files, (list, tuple)):
                candidate_paths.extend(str(x).strip() for x in raw_files if x is not None and str(x).strip())

            if tool_lower == "blueprint_apply":
                bp = str(a.get("blueprint") or "")
                candidate_paths.extend(m.group(1).strip() for m in _BP_PATH_RE.finditer(bp))
                for cm in _BP_CMD_RE.finditer(bp):
                    self._check_shell_policy_mutation(role_spec.name, cm.group(1).strip())

            for cp in candidate_paths:
                if self.is_protected_policy_target(cp):
                    self.block_policy_mutation(
                        role_spec.name,
                        f"{tool}:{cp}",
                        f"Role '{role_spec.name}' cannot modify protected policy file '{cp}'.",
                    )

            if tool_lower == "shell_exec":
                self._check_shell_policy_mutation(role_spec.name, str(a.get("command") or ""))

        # 4. Enforce read-only role restrictions and role tool allowlist.
        if role_spec.read_only and tool_lower in _MUTATING_TOOLS:
            raise PermissionError(
                f"Read-only role '{role_spec.name}' cannot execute mutating tool '{tool}'."
            )
        if tool != "noop" and tool not in role_spec.allowed_tools:
            raise PermissionError(
                f"Tool '{tool}' is not permitted for role '{role_spec.name}'."
            )

        # 5. Delegate to underlying PolicyEngine if attached.
        if self._policy_engine is not None and hasattr(self._policy_engine, "explain_decision"):
            decision = self._policy_engine.explain_decision(tool, a)
            if not decision.get("allowed", True):
                raise PermissionError(
                    f"PolicyEngine blocked '{tool}' for role '{role_spec.name}': {decision.get('reason')}"
                )
            return dict(decision)

        return {"tool": tool, "allowed": True, "requires_approval": False, "reason": "ok"}

    def _check_shell_policy_mutation(self, role_name: str, command: str) -> None:
        cmd_lower = (command or "").lower()
        if not cmd_lower:
            return
        if not _SHELL_WRITE_HINTS_RE.search(cmd_lower):
            return
        for fname in self.protected_filenames:
            if fname in cmd_lower:
                self.block_policy_mutation(
                    role_name,
                    f"shell_exec:{fname}",
                    f"Role '{role_name}' attempted shell modification of protected policy file '{fname}'.",
                )
        for ppath in self.protected_policy_paths:
            if ppath in cmd_lower:
                self.block_policy_mutation(
                    role_name,
                    f"shell_exec:{ppath}",
                    f"Role '{role_name}' attempted shell modification of protected policy path '{ppath}'.",
                )


# ---------------------------------------------------------------------------
# Separation-of-Duties Enforcement
# ---------------------------------------------------------------------------


def enforce_separation_of_duties(
    *,
    builder_role: str,
    auditor_role: str,
    builder_instance_id: Optional[str] = None,
    auditor_instance_id: Optional[str] = None,
    builder_actor_id: Optional[str] = None,
    auditor_actor_id: Optional[str] = None,
    builder_executor_id: Optional[int] = None,
    auditor_executor_id: Optional[int] = None,
) -> None:
    """Enforce that a builder role/actor can NEVER act as its own final auditor/QA."""
    if auditor_role in BUILDER_ROLES:
        raise SeparationOfDutiesError(
            f"Builder role '{auditor_role}' is forbidden from acting as final auditor/QA."
        )
    if auditor_role not in FINAL_AUDIT_ROLES:
        raise SeparationOfDutiesError(
            f"Role '{auditor_role}' is not authorized to perform final audit/QA sign-off."
        )
    if builder_role == auditor_role:
        raise SeparationOfDutiesError(
            f"Role '{auditor_role}' cannot audit its own output."
        )
    if builder_instance_id and auditor_instance_id and builder_instance_id == auditor_instance_id:
        raise SeparationOfDutiesError(
            f"Instance '{auditor_instance_id}' cannot audit artifacts it built."
        )
    if builder_actor_id and auditor_actor_id and builder_actor_id == auditor_actor_id:
        raise SeparationOfDutiesError(
            f"Actor '{auditor_actor_id}' built the artifact and cannot serve as independent final auditor/QA."
        )
    if builder_executor_id is not None and auditor_executor_id is not None and builder_executor_id == auditor_executor_id:
        raise SeparationOfDutiesError(
            f"Executor object for '{auditor_role}' is identical to builder '{builder_role}'; "
            "final auditor/QA must be an independent executor."
        )


# ---------------------------------------------------------------------------
# Base & Concrete Dual Runtimes
# ---------------------------------------------------------------------------


class BaseOrionRuntime:
    """Base runtime supporting dynamic specialist recruitment, SoD, and policy immutability."""

    domain: RuntimeDomain
    role_specs: Dict[str, RoleSpec]
    builder_role_name: str
    final_auditor_role_name: str

    def __init__(
        self,
        *,
        workspace: Optional[str | Path] = None,
        policy_boundary: Optional[SecurityPolicyBoundary] = None,
        policy_engine: Optional[Any] = None,
        tool_runtime: Optional[Any] = None,
        role_executors: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.workspace = Path(workspace).resolve() if workspace else Path.cwd().resolve()
        self.policy_boundary = policy_boundary or SecurityPolicyBoundary(policy_engine=policy_engine)
        self.tool_runtime = tool_runtime
        self._registered_executors: Dict[str, Any] = {}
        self._recruited: Dict[str, RecruitedRole] = {}
        self._audit_events: List[Dict[str, Any]] = []
        self._lock = threading.Lock()
        for role_name, executor in (role_executors or {}).items():
            self.register_executor(role_name, executor)

    def bind_task_agent_pro(self, agent: Any) -> "BaseOrionRuntime":
        """Compose cleanly with a `TaskAgentPro` instance (workspace, policy, tools)."""
        if getattr(agent, "workspace", None) is not None:
            self.workspace = Path(agent.workspace).resolve()
        if getattr(agent, "tools", None) is not None:
            self.tool_runtime = agent.tools
        if getattr(agent, "policy", None) is not None and self.policy_boundary.policy_engine is None:
            self.policy_boundary = SecurityPolicyBoundary(
                policy_engine=agent.policy,
                protected_policy_paths=self.policy_boundary.protected_policy_paths,
                protected_filenames=self.policy_boundary.protected_filenames,
            )
        return self

    def list_available_roles(self) -> List[str]:
        return list(self.role_specs.keys())

    def get_role_spec(self, role_name: str) -> RoleSpec:
        spec = self.role_specs.get(role_name)
        if spec is None:
            raise RoleRecruitmentError(
                f"Role '{role_name}' is not available in {self.__class__.__name__} "
                f"(valid roles: {sorted(self.role_specs.keys())})."
            )
        return spec

    def register_executor(self, role_name: str, executor: Any) -> None:
        """Register a real callable or ADK-compatible agent executor for a role."""
        self.get_role_spec(role_name)
        if executor is None or (not callable(executor) and not hasattr(executor, "execute")):
            raise TypeError(
                f"Executor for role '{role_name}' must be callable or expose an .execute(ctx) method."
            )
        self._registered_executors[role_name] = executor

    def recruit_role(
        self,
        role_name: str,
        goal: str,
        *,
        executor: Optional[Any] = None,
        actor_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> RecruitedRole:
        """Dynamically recruit a specialist role instance for a specific goal."""
        spec = self.get_role_spec(role_name)
        resolved_executor = executor if executor is not None else self._registered_executors.get(role_name)
        instance_id = f"{self.domain.value}_{spec.name}_{uuid.uuid4().hex[:8]}"
        resolved_actor = actor_id or f"actor_{spec.name}_{uuid.uuid4().hex[:6]}"
        recruited = RecruitedRole(
            instance_id=instance_id,
            spec=spec,
            goal=str(goal or "").strip(),
            actor_id=resolved_actor,
            executor=resolved_executor,
            metadata=dict(metadata or {}),
        )
        with self._lock:
            self._recruited[instance_id] = recruited
            self._audit_events.append({
                "timestamp": time.time(),
                "event": "role_recruited",
                "runtime": self.domain.value,
                "role": spec.name,
                "instance_id": instance_id,
                "actor_id": resolved_actor,
            })
        return recruited

    def release_role(self, instance_id: str) -> bool:
        with self._lock:
            return self._recruited.pop(instance_id, None) is not None

    def active_roles(self) -> List[RecruitedRole]:
        with self._lock:
            return list(self._recruited.values())

    def attempt_policy_mutation(self, role_name: str, mutation_description: str) -> None:
        """Explicit guardrail entrypoint: always blocks any role from mutating policy rules."""
        self.get_role_spec(role_name)
        self.policy_boundary.block_policy_mutation(role_name, mutation_description)

    def execute_role(
        self,
        recruited: RecruitedRole,
        request: RoleExecutionRequest,
        *,
        budget: Optional[IterationBudget] = None,
    ) -> RoleExecutionResult:
        """Execute a recruited specialist role using a real executor or wired ToolRuntime."""
        if budget is not None:
            budget.consume_role_call(recruited.role_name)

        t0 = time.time()

        # Validate any requested tool actions against immutable SecurityPolicyBoundary first.
        for action in request.tool_actions:
            tool = str(action.get("tool") or "noop")
            args = dict(action.get("args") or {})
            self.policy_boundary.assert_action_permitted(recruited.spec, tool, args)

        # 1. Execute via registered callable or ADK BaseAgent-compatible executor.
        if recruited.executor is not None:
            raw_res = self._invoke_executor(recruited, request)
            result = self._normalize_result(recruited, raw_res, t0)
            return result

        # 2. Execute real workspace tool actions via wired ToolRuntime (TaskAgentPro).
        if self.tool_runtime is not None and request.tool_actions:
            return self._execute_via_tool_runtime(recruited, request, t0)

        # 3. Zero fake stubs: refuse to synthesize fake success when no real executor is bound.
        raise RoleExecutorMissingError(
            f"Recruited role '{recruited.role_name}' ({recruited.instance_id}) has no bound "
            "executor and no wired ToolRuntime actions. Refusing to fabricate a stub result."
        )

    def _invoke_executor(self, recruited: RecruitedRole, request: RoleExecutionRequest) -> Any:
        exe = recruited.executor
        if hasattr(exe, "execute") and callable(exe.execute):
            adk_ctx = _AdkCompatibleContext(
                task_id=request.task_id,
                goal=request.goal,
                workspace=str(self.workspace),
                state={
                    "role": recruited.role_name,
                    "instance_id": recruited.instance_id,
                    "iteration": request.iteration,
                    "artifacts": [a.to_dict() for a in request.artifacts],
                    "handoff": request.handoff.to_dict() if request.handoff else None,
                    **dict(request.context),
                },
            )
            return exe.execute(adk_ctx)
        return exe(request)

    def _execute_via_tool_runtime(
        self,
        recruited: RecruitedRole,
        request: RoleExecutionRequest,
        t0: float,
    ) -> RoleExecutionResult:
        outputs: List[Dict[str, Any]] = []
        written_files: List[str] = []
        artifacts: List[ArtifactRecord] = []
        issues: List[str] = []
        all_ok = True

        store = getattr(self.tool_runtime, "store", None)
        if store is not None and hasattr(store, "get_task") and hasattr(store, "create_task"):
            if store.get_task(request.task_id) is None:
                store.create_task(request.goal, str(self.workspace), task_id=request.task_id)

        for act in request.tool_actions:
            tool = str(act.get("tool") or "noop")
            args = dict(act.get("args") or {})
            res = self.tool_runtime.execute(request.task_id, tool, args)
            outputs.append({"tool": tool, "result": res})
            for wf in res.get("written_files") or []:
                written_files.append(str(wf))
                artifacts.append(
                    ArtifactRecord(
                        artifact_id=f"art_{uuid.uuid4().hex[:8]}",
                        kind="file",
                        name=Path(str(wf)).name,
                        path=str(wf),
                        built_by_role=recruited.role_name,
                        built_by_instance_id=recruited.instance_id,
                        built_by_actor_id=recruited.actor_id,
                        built_by_executor_id=recruited.executor_identity,
                    )
                )
            if not res.get("ok"):
                all_ok = False
                issues.append(str(res.get("error") or f"Tool '{tool}' failed"))

        return RoleExecutionResult(
            ok=all_ok,
            role_name=recruited.role_name,
            instance_id=recruited.instance_id,
            summary=f"Executed {len(outputs)} tool action(s) as {recruited.role_name}.",
            approved=all_ok if recruited.spec.can_audit_final else None,
            outputs={"tool_outputs": outputs},
            artifacts=artifacts,
            written_files=list(dict.fromkeys(written_files)),
            issues=issues,
            elapsed_ms=round((time.time() - t0) * 1000, 2),
        )

    def _normalize_result(self, recruited: RecruitedRole, raw: Any, t0: float) -> RoleExecutionResult:
        elapsed = round((time.time() - t0) * 1000, 2)
        if isinstance(raw, RoleExecutionResult):
            stamped = [self._stamp_artifact(a, recruited) for a in raw.artifacts]
            raw.artifacts = stamped
            if raw.elapsed_ms <= 0:
                raw.elapsed_ms = elapsed
            return raw

        if isinstance(raw, dict):
            raw_artifacts = raw.get("artifacts") or []
            artifacts = [self._coerce_artifact(a, recruited) for a in raw_artifacts]
            written = [str(w) for w in (raw.get("written_files") or [])]
            return RoleExecutionResult(
                ok=bool(raw.get("ok", True)),
                role_name=recruited.role_name,
                instance_id=recruited.instance_id,
                summary=str(raw.get("summary") or f"{recruited.role_name} completed"),
                approved=raw.get("approved"),
                outputs=dict(raw.get("outputs") or {}),
                artifacts=artifacts,
                written_files=written,
                issues=[str(i) for i in (raw.get("issues") or [])],
                elapsed_ms=elapsed,
            )

        # Duck-typed ADK AgentResult object
        if hasattr(raw, "ok") and hasattr(raw, "summary"):
            raw_artifacts = getattr(raw, "artifacts", None) or []
            artifacts = [self._coerce_artifact(a, recruited) for a in raw_artifacts]
            written = [str(w) for w in (getattr(raw, "written_files", None) or [])]
            outputs = dict(getattr(raw, "outputs", None) or {})
            approved = outputs.get("approved")
            return RoleExecutionResult(
                ok=bool(getattr(raw, "ok")),
                role_name=recruited.role_name,
                instance_id=recruited.instance_id,
                summary=str(getattr(raw, "summary")),
                approved=approved if isinstance(approved, bool) else None,
                outputs=outputs,
                artifacts=artifacts,
                written_files=written,
                issues=[str(i) for i in (getattr(raw, "issues", None) or [])],
                elapsed_ms=elapsed,
            )

        raise TypeError(
            f"Unsupported executor return type from role '{recruited.role_name}': {type(raw).__name__}"
        )

    def _stamp_artifact(self, art: ArtifactRecord, recruited: RecruitedRole) -> ArtifactRecord:
        if art.built_by_role and art.built_by_instance_id:
            return art
        return ArtifactRecord(
            artifact_id=art.artifact_id or f"art_{uuid.uuid4().hex[:8]}",
            kind=art.kind,
            name=art.name,
            path=art.path,
            built_by_role=art.built_by_role or recruited.role_name,
            built_by_instance_id=art.built_by_instance_id or recruited.instance_id,
            built_by_actor_id=art.built_by_actor_id or recruited.actor_id,
            built_by_executor_id=art.built_by_executor_id if art.built_by_executor_id is not None else recruited.executor_identity,
            metadata=dict(art.metadata),
        )

    def _coerce_artifact(self, item: Any, recruited: RecruitedRole) -> ArtifactRecord:
        if isinstance(item, ArtifactRecord):
            return self._stamp_artifact(item, recruited)
        if isinstance(item, dict):
            return ArtifactRecord(
                artifact_id=str(item.get("artifact_id") or f"art_{uuid.uuid4().hex[:8]}"),
                kind=str(item.get("kind") or "artifact"),
                name=str(item.get("name") or Path(str(item.get("path") or "artifact")).name),
                path=str(item.get("path") or ""),
                built_by_role=str(item.get("built_by_role") or recruited.role_name),
                built_by_instance_id=str(item.get("built_by_instance_id") or recruited.instance_id),
                built_by_actor_id=str(item.get("built_by_actor_id") or recruited.actor_id),
                built_by_executor_id=item.get("built_by_executor_id", recruited.executor_identity),
                metadata=dict(item.get("metadata") or {}),
            )
        raise TypeError(f"Invalid artifact descriptor: {type(item).__name__}")

    def run_final_audit(
        self,
        *,
        auditor: RecruitedRole,
        builder: RecruitedRole,
        task_id: str,
        goal: str,
        iteration: int,
        artifacts: Sequence[ArtifactRecord],
        context: Optional[Dict[str, Any]] = None,
        tool_actions: Optional[List[Dict[str, Any]]] = None,
        handoff: Optional[RuntimeHandoff] = None,
        budget: Optional[IterationBudget] = None,
    ) -> RoleExecutionResult:
        """Run the final QA/audit gate with strict Separation-of-Duties verification."""
        enforce_separation_of_duties(
            builder_role=builder.role_name,
            auditor_role=auditor.role_name,
            builder_instance_id=builder.instance_id,
            auditor_instance_id=auditor.instance_id,
            builder_actor_id=builder.actor_id,
            auditor_actor_id=auditor.actor_id,
            builder_executor_id=builder.executor_identity,
            auditor_executor_id=auditor.executor_identity,
        )
        for art in artifacts:
            enforce_separation_of_duties(
                builder_role=art.built_by_role,
                auditor_role=auditor.role_name,
                builder_instance_id=art.built_by_instance_id,
                auditor_instance_id=auditor.instance_id,
                builder_actor_id=art.built_by_actor_id,
                auditor_actor_id=auditor.actor_id,
                builder_executor_id=art.built_by_executor_id,
                auditor_executor_id=auditor.executor_identity,
            )

        req = RoleExecutionRequest(
            task_id=task_id,
            goal=goal,
            role_name=auditor.role_name,
            instance_id=auditor.instance_id,
            iteration=iteration,
            context=dict(context or {}),
            artifacts=list(artifacts),
            tool_actions=list(tool_actions or []),
            handoff=handoff,
        )
        res = self.execute_role(auditor, req, budget=budget)
        if res.approved is None:
            res.approved = bool(res.ok and not res.issues)
        with self._lock:
            self._audit_events.append({
                "timestamp": time.time(),
                "event": "final_audit_completed",
                "runtime": self.domain.value,
                "auditor_role": auditor.role_name,
                "auditor_instance_id": auditor.instance_id,
                "builder_role": builder.role_name,
                "builder_instance_id": builder.instance_id,
                "approved": bool(res.approved),
                "iteration": iteration,
            })
        return res

    def audit_events(self) -> List[Dict[str, Any]]:
        with self._lock:
            own = [dict(e) for e in self._audit_events]
        return own + self.policy_boundary.audit_events()


class OrionCreativeRuntime(BaseOrionRuntime):
    """Creative Production Runtime (`director` -> `editor_motion` -> `visual_qa`)."""

    domain = RuntimeDomain.CREATIVE
    role_specs = CREATIVE_ROLE_SPECS
    builder_role_name = "editor_motion"
    final_auditor_role_name = "visual_qa"

    def run_pipeline(
        self,
        goal: str,
        *,
        task_id: Optional[str] = None,
        budget: Optional[IterationBudget] = None,
        context: Optional[Dict[str, Any]] = None,
        executors: Optional[Dict[str, Any]] = None,
        tool_actions_by_role: Optional[Dict[str, List[Dict[str, Any]]]] = None,
        handoff: Optional[RuntimeHandoff] = None,
        raise_on_budget_exceeded: bool = False,
    ) -> RuntimeExecutionReport:
        """Dynamically recruit creative roles and run bounded build -> visual_qa loop."""
        t0 = time.time()
        tid = task_id or f"creative_{uuid.uuid4().hex[:8]}"
        bgt = budget or IterationBudget()
        ctx = dict(context or {})
        ex_map = dict(executors or {})
        actions_map = dict(tool_actions_by_role or {})

        director = self.recruit_role("director", goal, executor=ex_map.get("director"))
        editor = self.recruit_role("editor_motion", goal, executor=ex_map.get("editor_motion"))
        visual_qa = self.recruit_role("visual_qa", goal, executor=ex_map.get("visual_qa"))

        role_results: List[RoleExecutionResult] = []
        artifacts: List[ArtifactRecord] = list(handoff.artifacts) if handoff else []
        issues: List[str] = []
        approved = False
        status = "running"

        try:
            # Stage 1: Creative Director sets treatment / pacing brief
            dir_req = RoleExecutionRequest(
                task_id=tid,
                goal=goal,
                role_name=director.role_name,
                instance_id=director.instance_id,
                iteration=1,
                context=dict(ctx),
                artifacts=list(artifacts),
                tool_actions=list(actions_map.get("director") or []),
                handoff=handoff,
            )
            dir_res = self.execute_role(director, dir_req, budget=bgt)
            role_results.append(dir_res)
            if not dir_res.ok:
                issues.extend(dir_res.issues or [dir_res.summary])
                status = "failed"
            else:
                ctx["director_outputs"] = dir_res.outputs
                artifacts.extend(dir_res.artifacts)

                # Stage 2 & 3: Bounded editor_motion -> visual_qa refinement loop
                while True:
                    iteration = bgt.consume_iteration("creative_loop")
                    ed_req = RoleExecutionRequest(
                        task_id=tid,
                        goal=goal,
                        role_name=editor.role_name,
                        instance_id=editor.instance_id,
                        iteration=iteration,
                        context=dict(ctx),
                        artifacts=list(artifacts),
                        tool_actions=list(actions_map.get("editor_motion") or []),
                        handoff=handoff,
                    )
                    ed_res = self.execute_role(editor, ed_req, budget=bgt)
                    role_results.append(ed_res)
                    if not ed_res.ok:
                        issues.extend(ed_res.issues or [ed_res.summary])
                        status = "failed"
                        break

                    ctx["editor_outputs"] = ed_res.outputs
                    if ed_res.artifacts:
                        artifacts.extend(ed_res.artifacts)
                    else:
                        # Record provenance of logical creative output even when no file path was emitted
                        artifacts.append(
                            ArtifactRecord(
                                artifact_id=f"creative_out_{iteration}_{uuid.uuid4().hex[:6]}",
                                kind="creative_output",
                                name=f"creative_cut_iter_{iteration}",
                                path="",
                                built_by_role=editor.role_name,
                                built_by_instance_id=editor.instance_id,
                                built_by_actor_id=editor.actor_id,
                                built_by_executor_id=editor.executor_identity,
                                metadata={"summary": ed_res.summary},
                            )
                        )

                    qa_res = self.run_final_audit(
                        auditor=visual_qa,
                        builder=editor,
                        task_id=tid,
                        goal=goal,
                        iteration=iteration,
                        artifacts=artifacts,
                        context=ctx,
                        tool_actions=list(actions_map.get("visual_qa") or []),
                        handoff=handoff,
                        budget=bgt,
                    )
                    role_results.append(qa_res)
                    ctx["visual_qa_feedback"] = qa_res.outputs
                    if qa_res.ok and qa_res.approved:
                        approved = True
                        status = "completed"
                        break
                    issues.extend(qa_res.issues or [qa_res.summary])
                    if bgt.remaining_iterations <= 0:
                        status = "budget_exhausted"
                        if raise_on_budget_exceeded:
                            raise BudgetExceededError(
                                f"Creative visual_qa did not approve within {bgt.max_iterations} iteration(s)."
                            )
                        break
        except BudgetExceededError as exc:
            status = "budget_exhausted"
            issues.append(str(exc))
            if raise_on_budget_exceeded:
                raise

        return RuntimeExecutionReport(
            ok=approved and status == "completed",
            task_id=tid,
            domain=self.domain,
            status=status,
            goal=goal,
            approved=approved,
            role_results=role_results,
            artifacts=artifacts,
            handoffs=[handoff] if handoff else [],
            recruited_roles=[director.to_dict(), editor.to_dict(), visual_qa.to_dict()],
            budget=bgt.snapshot(),
            audit_events=self.audit_events(),
            issues=issues,
            elapsed_ms=round((time.time() - t0) * 1000, 2),
        )


class OrionEngineerRuntime(BaseOrionRuntime):
    """Engineering Runtime (`architect_coder` -> `tester_debugger` -> `independent_auditor`)."""

    domain = RuntimeDomain.ENGINEER
    role_specs = ENGINEER_ROLE_SPECS
    builder_role_name = "architect_coder"
    final_auditor_role_name = "independent_auditor"

    def run_pipeline(
        self,
        goal: str,
        *,
        task_id: Optional[str] = None,
        budget: Optional[IterationBudget] = None,
        context: Optional[Dict[str, Any]] = None,
        executors: Optional[Dict[str, Any]] = None,
        tool_actions_by_role: Optional[Dict[str, List[Dict[str, Any]]]] = None,
        handoff: Optional[RuntimeHandoff] = None,
        raise_on_budget_exceeded: bool = False,
    ) -> RuntimeExecutionReport:
        """Dynamically recruit engineering roles and run bounded build -> test -> independent audit loop."""
        t0 = time.time()
        tid = task_id or f"engineer_{uuid.uuid4().hex[:8]}"
        bgt = budget or IterationBudget()
        ctx = dict(context or {})
        ex_map = dict(executors or {})
        actions_map = dict(tool_actions_by_role or {})

        coder = self.recruit_role("architect_coder", goal, executor=ex_map.get("architect_coder"))
        tester = self.recruit_role("tester_debugger", goal, executor=ex_map.get("tester_debugger"))
        auditor = self.recruit_role("independent_auditor", goal, executor=ex_map.get("independent_auditor"))

        role_results: List[RoleExecutionResult] = []
        artifacts: List[ArtifactRecord] = list(handoff.artifacts) if handoff else []
        issues: List[str] = []
        approved = False
        status = "running"

        try:
            while True:
                iteration = bgt.consume_iteration("engineer_loop")

                # Stage 1: Architect & Coder builds implementation
                code_req = RoleExecutionRequest(
                    task_id=tid,
                    goal=goal,
                    role_name=coder.role_name,
                    instance_id=coder.instance_id,
                    iteration=iteration,
                    context=dict(ctx),
                    artifacts=list(artifacts),
                    tool_actions=list(actions_map.get("architect_coder") or []),
                    handoff=handoff,
                )
                code_res = self.execute_role(coder, code_req, budget=bgt)
                role_results.append(code_res)
                if not code_res.ok:
                    issues.extend(code_res.issues or [code_res.summary])
                    status = "failed"
                    break

                ctx["coder_outputs"] = code_res.outputs
                if code_res.artifacts:
                    artifacts.extend(code_res.artifacts)
                else:
                    artifacts.append(
                        ArtifactRecord(
                            artifact_id=f"code_out_{iteration}_{uuid.uuid4().hex[:6]}",
                            kind="code_output",
                            name=f"code_revision_iter_{iteration}",
                            path="",
                            built_by_role=coder.role_name,
                            built_by_instance_id=coder.instance_id,
                            built_by_actor_id=coder.actor_id,
                            built_by_executor_id=coder.executor_identity,
                            metadata={"summary": code_res.summary},
                        )
                    )

                # Stage 2: Tester & Debugger runs verification
                test_req = RoleExecutionRequest(
                    task_id=tid,
                    goal=goal,
                    role_name=tester.role_name,
                    instance_id=tester.instance_id,
                    iteration=iteration,
                    context=dict(ctx),
                    artifacts=list(artifacts),
                    tool_actions=list(actions_map.get("tester_debugger") or []),
                    handoff=handoff,
                )
                test_res = self.execute_role(tester, test_req, budget=bgt)
                role_results.append(test_res)
                ctx["tester_outputs"] = test_res.outputs
                if not test_res.ok:
                    issues.extend(test_res.issues or [test_res.summary])
                    if bgt.remaining_iterations <= 0:
                        status = "budget_exhausted"
                        if raise_on_budget_exceeded:
                            raise BudgetExceededError(
                                f"Tests failed and iteration budget ({bgt.max_iterations}) is exhausted."
                            )
                        break
                    continue

                # Stage 3: Independent Auditor performs final read-only sign-off
                audit_res = self.run_final_audit(
                    auditor=auditor,
                    builder=coder,
                    task_id=tid,
                    goal=goal,
                    iteration=iteration,
                    artifacts=artifacts,
                    context=ctx,
                    tool_actions=list(actions_map.get("independent_auditor") or []),
                    handoff=handoff,
                    budget=bgt,
                )
                role_results.append(audit_res)
                ctx["auditor_feedback"] = audit_res.outputs
                if audit_res.ok and audit_res.approved:
                    approved = True
                    status = "completed"
                    break

                issues.extend(audit_res.issues or [audit_res.summary])
                if bgt.remaining_iterations <= 0:
                    status = "budget_exhausted"
                    if raise_on_budget_exceeded:
                        raise BudgetExceededError(
                            f"Independent auditor did not approve within {bgt.max_iterations} iteration(s)."
                        )
                    break
        except BudgetExceededError as exc:
            status = "budget_exhausted"
            issues.append(str(exc))
            if raise_on_budget_exceeded:
                raise

        return RuntimeExecutionReport(
            ok=approved and status == "completed",
            task_id=tid,
            domain=self.domain,
            status=status,
            goal=goal,
            approved=approved,
            role_results=role_results,
            artifacts=artifacts,
            handoffs=[handoff] if handoff else [],
            recruited_roles=[coder.to_dict(), tester.to_dict(), auditor.to_dict()],
            budget=bgt.snapshot(),
            audit_events=self.audit_events(),
            issues=issues,
            elapsed_ms=round((time.time() - t0) * 1000, 2),
        )


# ---------------------------------------------------------------------------
# Dual-Runtime Goal Router
# ---------------------------------------------------------------------------


_CREATIVE_SIGNALS: Dict[str, float] = {
    "reel": 2.0,
    "viral reel": 2.5,
    "montage": 2.0,
    "video": 1.4,
    "premiere": 2.0,
    "after effects": 2.2,
    "motion graphics": 2.2,
    "kinetic typography": 2.2,
    "storyboard": 2.0,
    "color grade": 2.0,
    "color grading": 2.0,
    "visual qa": 2.0,
    "thumbnail": 1.6,
    "b-roll": 1.8,
    "pacing": 1.4,
    "hook": 1.2,
    "caption": 1.4,
    "captions": 1.4,
    "audio mix": 1.6,
    "loudness": 1.5,
    "animation": 1.6,
    "slide deck": 1.6,
    "design": 1.2,
    "creative": 1.5,
    "director": 1.4,
    "9:16": 1.8,
}

_ENGINEER_SIGNALS: Dict[str, float] = {
    "python": 2.0,
    "code": 1.5,
    "refactor": 2.0,
    "unittest": 2.2,
    "pytest": 2.2,
    "unit test": 2.2,
    "unit tests": 2.2,
    "debug": 1.8,
    "bug": 1.6,
    "api": 1.6,
    "endpoint": 1.6,
    "sqlite": 2.0,
    "database": 1.6,
    "schema": 1.5,
    "module": 1.5,
    "class": 1.2,
    "function": 1.2,
    "compiler": 1.8,
    "py_compile": 2.2,
    "security audit": 2.0,
    "independent auditor": 2.0,
    "mcp server": 2.0,
    "typescript": 1.8,
    "c++": 1.8,
    "runtime": 1.6,
    "router": 1.5,
    "cli": 1.4,
    "script": 1.2,
    "pipeline": 1.1,
    "backend": 1.8,
    "test suite": 2.0,
}


def _match_weighted_signals(text: str, signals: Dict[str, float]) -> Tuple[float, List[str]]:
    lower = f" {(text or '').lower()} "
    score = 0.0
    matched: List[str] = []
    for phrase, weight in signals.items():
        if re.search(rf"(?<![a-z0-9_]){re.escape(phrase)}(?![a-z0-9_])", lower):
            score += weight
            matched.append(phrase)
    return score, sorted(matched)


class OrionRuntimeRouter:
    """Classifies goals to `creative`, `engineer`, or `hybrid`, manages typed handoffs and budgets."""

    def __init__(
        self,
        *,
        creative_runtime: Optional[OrionCreativeRuntime] = None,
        engineer_runtime: Optional[OrionEngineerRuntime] = None,
        policy_boundary: Optional[SecurityPolicyBoundary] = None,
        workspace: Optional[str | Path] = None,
        default_max_iterations: int = 3,
        default_max_role_calls: int = 12,
        default_max_handoffs: int = 4,
    ) -> None:
        self.policy_boundary = policy_boundary or SecurityPolicyBoundary()
        self.creative_runtime = creative_runtime or OrionCreativeRuntime(
            workspace=workspace,
            policy_boundary=self.policy_boundary,
        )
        self.engineer_runtime = engineer_runtime or OrionEngineerRuntime(
            workspace=workspace,
            policy_boundary=self.policy_boundary,
        )
        self.default_max_iterations = max(1, int(default_max_iterations))
        self.default_max_role_calls = max(1, int(default_max_role_calls))
        self.default_max_handoffs = max(0, int(default_max_handoffs))

    def bind_task_agent_pro(self, agent: Any) -> "OrionRuntimeRouter":
        self.creative_runtime.bind_task_agent_pro(agent)
        self.engineer_runtime.bind_task_agent_pro(agent)
        self.policy_boundary = self.engineer_runtime.policy_boundary
        return self

    def classify_goal(
        self,
        goal: str,
        *,
        context: Optional[Dict[str, Any]] = None,
    ) -> RoutingDecision:
        ctx = dict(context or {})
        forced = str(ctx.get("force_domain") or "").strip().lower()
        if forced in (RuntimeDomain.CREATIVE.value, RuntimeDomain.ENGINEER.value, RuntimeDomain.HYBRID.value):
            dom = RuntimeDomain(forced)
            seq = (
                (RuntimeDomain.ENGINEER, RuntimeDomain.CREATIVE)
                if dom == RuntimeDomain.HYBRID
                else (dom,)
            )
            return RoutingDecision(
                domain=dom,
                confidence=1.0,
                creative_score=1.0 if dom != RuntimeDomain.ENGINEER else 0.0,
                engineer_score=1.0 if dom != RuntimeDomain.CREATIVE else 0.0,
                matched_creative_signals=(),
                matched_engineer_signals=(),
                recommended_sequence=seq,
                rationale=f"Explicit force_domain override set to '{dom.value}'.",
            )

        c_score, c_hits = _match_weighted_signals(goal, _CREATIVE_SIGNALS)
        e_score, e_hits = _match_weighted_signals(goal, _ENGINEER_SIGNALS)
        total = c_score + e_score

        if total == 0.0:
            return RoutingDecision(
                domain=RuntimeDomain.ENGINEER,
                confidence=0.5,
                creative_score=0.0,
                engineer_score=0.0,
                matched_creative_signals=(),
                matched_engineer_signals=(),
                recommended_sequence=(RuntimeDomain.ENGINEER,),
                rationale="No strong domain signals detected; defaulting to engineer runtime.",
            )

        min_score = min(c_score, e_score)
        max_score = max(c_score, e_score)
        if min_score >= 1.5 and (min_score / max_score) >= 0.35:
            # Hybrid goal: decide which runtime leads first
            lead_first = RuntimeDomain.ENGINEER if e_score >= c_score else RuntimeDomain.CREATIVE
            follow_second = RuntimeDomain.CREATIVE if lead_first == RuntimeDomain.ENGINEER else RuntimeDomain.ENGINEER
            return RoutingDecision(
                domain=RuntimeDomain.HYBRID,
                confidence=round(min(0.98, 0.55 + (min_score / total)), 4),
                creative_score=c_score,
                engineer_score=e_score,
                matched_creative_signals=tuple(c_hits),
                matched_engineer_signals=tuple(e_hits),
                recommended_sequence=(lead_first, follow_second),
                rationale=(
                    f"Hybrid goal detected (creative={c_score:.1f}, engineer={e_score:.1f}); "
                    f"routing {lead_first.value} -> {follow_second.value} with typed handoff."
                ),
            )

        if c_score > e_score:
            return RoutingDecision(
                domain=RuntimeDomain.CREATIVE,
                confidence=round(c_score / total, 4),
                creative_score=c_score,
                engineer_score=e_score,
                matched_creative_signals=tuple(c_hits),
                matched_engineer_signals=tuple(e_hits),
                recommended_sequence=(RuntimeDomain.CREATIVE,),
                rationale=f"Creative signals dominate ({c_score:.1f} vs {e_score:.1f}).",
            )

        return RoutingDecision(
            domain=RuntimeDomain.ENGINEER,
            confidence=round(e_score / total, 4),
            creative_score=c_score,
            engineer_score=e_score,
            matched_creative_signals=tuple(c_hits),
            matched_engineer_signals=tuple(e_hits),
            recommended_sequence=(RuntimeDomain.ENGINEER,),
            rationale=f"Engineering signals dominate ({e_score:.1f} vs {c_score:.1f}).",
        )

    def create_handoff(
        self,
        *,
        source_runtime: RuntimeDomain,
        target_runtime: RuntimeDomain,
        source_role: str,
        target_role: str,
        goal: str,
        payload_type: str,
        payload: Dict[str, Any],
        artifacts: Sequence[ArtifactRecord] = (),
        iteration: int = 1,
        budget: Optional[IterationBudget] = None,
    ) -> RuntimeHandoff:
        if source_runtime == target_runtime:
            raise HandoffValidationError("Source and target runtimes must differ for a cross-runtime handoff.")
        if source_runtime == RuntimeDomain.HYBRID or target_runtime == RuntimeDomain.HYBRID:
            raise HandoffValidationError("Handoff source/target must be concrete runtimes (creative or engineer).")
        if not payload_type or not isinstance(payload, dict) or not payload:
            raise HandoffValidationError("Handoff requires a non-empty payload_type and non-empty dict payload.")

        handoff_id = f"ho_{source_runtime.value}_to_{target_runtime.value}_{uuid.uuid4().hex[:8]}"
        if budget is not None:
            budget.consume_handoff(handoff_id)

        art_tuple = tuple(artifacts)
        checksum = RuntimeHandoff.compute_checksum(
            source_runtime,
            target_runtime,
            source_role,
            target_role,
            payload_type,
            payload,
            [a.artifact_id for a in art_tuple],
        )
        handoff = RuntimeHandoff(
            handoff_id=handoff_id,
            source_runtime=source_runtime,
            target_runtime=target_runtime,
            source_role=source_role,
            target_role=target_role,
            goal=goal,
            payload_type=payload_type,
            payload=dict(payload),
            artifacts=art_tuple,
            iteration=iteration,
            checksum=checksum,
        )
        self.validate_handoff(handoff)
        return handoff

    def validate_handoff(self, handoff: RuntimeHandoff) -> None:
        if not isinstance(handoff, RuntimeHandoff):
            raise HandoffValidationError("Handoff must be a RuntimeHandoff instance.")
        if handoff.source_runtime == handoff.target_runtime:
            raise HandoffValidationError("Handoff source_runtime and target_runtime cannot be identical.")
        if not handoff.payload_type or not handoff.payload:
            raise HandoffValidationError("Handoff payload_type and payload must be non-empty.")
        if not handoff.verify_integrity():
            raise HandoffValidationError(f"Handoff '{handoff.handoff_id}' failed SHA-256 integrity verification.")

    def route_and_execute(
        self,
        goal: str,
        *,
        task_id: Optional[str] = None,
        budget: Optional[IterationBudget] = None,
        context: Optional[Dict[str, Any]] = None,
        creative_executors: Optional[Dict[str, Any]] = None,
        engineer_executors: Optional[Dict[str, Any]] = None,
        creative_tool_actions: Optional[Dict[str, List[Dict[str, Any]]]] = None,
        engineer_tool_actions: Optional[Dict[str, List[Dict[str, Any]]]] = None,
        raise_on_budget_exceeded: bool = False,
    ) -> RuntimeExecutionReport:
        """Classify goal and execute creative, engineer, or hybrid (with typed handoff) pipeline."""
        t0 = time.time()
        tid = task_id or f"route_{uuid.uuid4().hex[:8]}"
        decision = self.classify_goal(goal, context=context)
        bgt = budget or IterationBudget(
            max_iterations=self.default_max_iterations,
            max_role_calls=self.default_max_role_calls,
            max_handoffs=self.default_max_handoffs,
        )
        ctx = dict(context or {})
        ctx["routing_decision"] = decision.to_dict()

        if decision.domain == RuntimeDomain.CREATIVE:
            return self.creative_runtime.run_pipeline(
                goal,
                task_id=tid,
                budget=bgt,
                context=ctx,
                executors=creative_executors,
                tool_actions_by_role=creative_tool_actions,
                raise_on_budget_exceeded=raise_on_budget_exceeded,
            )

        if decision.domain == RuntimeDomain.ENGINEER:
            return self.engineer_runtime.run_pipeline(
                goal,
                task_id=tid,
                budget=bgt,
                context=ctx,
                executors=engineer_executors,
                tool_actions_by_role=engineer_tool_actions,
                raise_on_budget_exceeded=raise_on_budget_exceeded,
            )

        # Hybrid execution: sequential dual-runtime with typed, verified handoff.
        first_domain, second_domain = decision.recommended_sequence
        first_report = self._run_domain(
            first_domain,
            goal,
            task_id=f"{tid}_{first_domain.value}",
            budget=bgt,
            context=ctx,
            creative_executors=creative_executors,
            engineer_executors=engineer_executors,
            creative_tool_actions=creative_tool_actions,
            engineer_tool_actions=engineer_tool_actions,
            handoff=None,
            raise_on_budget_exceeded=raise_on_budget_exceeded,
        )
        if not first_report.ok:
            return RuntimeExecutionReport(
                ok=False,
                task_id=tid,
                domain=RuntimeDomain.HYBRID,
                status=first_report.status,
                goal=goal,
                approved=False,
                role_results=list(first_report.role_results),
                artifacts=list(first_report.artifacts),
                handoffs=[],
                recruited_roles=list(first_report.recruited_roles),
                budget=bgt.snapshot(),
                audit_events=list(first_report.audit_events),
                issues=list(first_report.issues),
                elapsed_ms=round((time.time() - t0) * 1000, 2),
            )

        source_role = (
            "independent_auditor" if first_domain == RuntimeDomain.ENGINEER else "visual_qa"
        )
        target_role = (
            "director" if second_domain == RuntimeDomain.CREATIVE else "architect_coder"
        )
        payload_type = (
            "verified_engineering_package" if first_domain == RuntimeDomain.ENGINEER else "verified_creative_package"
        )
        handoff = self.create_handoff(
            source_runtime=first_domain,
            target_runtime=second_domain,
            source_role=source_role,
            target_role=target_role,
            goal=goal,
            payload_type=payload_type,
            payload={
                "source_task_id": first_report.task_id,
                "approved": first_report.approved,
                "artifact_count": len(first_report.artifacts),
                "summaries": [r.summary for r in first_report.role_results],
            },
            artifacts=first_report.artifacts,
            iteration=bgt.iterations_used,
            budget=bgt,
        )

        second_report = self._run_domain(
            second_domain,
            goal,
            task_id=f"{tid}_{second_domain.value}",
            budget=bgt,
            context={**ctx, "upstream_handoff": handoff.to_dict()},
            creative_executors=creative_executors,
            engineer_executors=engineer_executors,
            creative_tool_actions=creative_tool_actions,
            engineer_tool_actions=engineer_tool_actions,
            handoff=handoff,
            raise_on_budget_exceeded=raise_on_budget_exceeded,
        )

        combined_ok = first_report.ok and second_report.ok
        return RuntimeExecutionReport(
            ok=combined_ok,
            task_id=tid,
            domain=RuntimeDomain.HYBRID,
            status="completed" if combined_ok else second_report.status,
            goal=goal,
            approved=first_report.approved and second_report.approved,
            role_results=[*first_report.role_results, *second_report.role_results],
            artifacts=[*first_report.artifacts, *second_report.artifacts],
            handoffs=[handoff],
            recruited_roles=[*first_report.recruited_roles, *second_report.recruited_roles],
            budget=bgt.snapshot(),
            audit_events=[*first_report.audit_events, *second_report.audit_events],
            issues=[*first_report.issues, *second_report.issues],
            elapsed_ms=round((time.time() - t0) * 1000, 2),
        )

    def _run_domain(
        self,
        domain: RuntimeDomain,
        goal: str,
        *,
        task_id: str,
        budget: IterationBudget,
        context: Dict[str, Any],
        creative_executors: Optional[Dict[str, Any]],
        engineer_executors: Optional[Dict[str, Any]],
        creative_tool_actions: Optional[Dict[str, List[Dict[str, Any]]]],
        engineer_tool_actions: Optional[Dict[str, List[Dict[str, Any]]]],
        handoff: Optional[RuntimeHandoff],
        raise_on_budget_exceeded: bool,
    ) -> RuntimeExecutionReport:
        if domain == RuntimeDomain.CREATIVE:
            return self.creative_runtime.run_pipeline(
                goal,
                task_id=task_id,
                budget=budget,
                context=context,
                executors=creative_executors,
                tool_actions_by_role=creative_tool_actions,
                handoff=handoff,
                raise_on_budget_exceeded=raise_on_budget_exceeded,
            )
        return self.engineer_runtime.run_pipeline(
            goal,
            task_id=task_id,
            budget=budget,
            context=context,
            executors=engineer_executors,
            tool_actions_by_role=engineer_tool_actions,
            handoff=handoff,
            raise_on_budget_exceeded=raise_on_budget_exceeded,
        )


# ---------------------------------------------------------------------------
# ADK Engine Compatibility Adapter & Factory Helpers
# ---------------------------------------------------------------------------


@dataclass
class _AdkCompatibleContext:
    """Lightweight duck-typed stand-in matching `adk_engine.base.AgentContext`."""

    task_id: str
    goal: str
    workspace: str
    state: Dict[str, Any] = field(default_factory=dict)
    events: List[Dict[str, Any]] = field(default_factory=list)

    def emit(self, kind: str, agent: str, message: str, **extra: Any) -> None:
        self.events.append({
            "kind": kind,
            "agent": agent,
            "message": message,
            **extra,
        })


class AdkRuntimeAdapter:
    """Cleanly adapts `OrionRuntimeRouter` to the `adk_engine` `BaseAgent.execute(ctx)` contract."""

    name = "OrionDualRuntimeAdapter"
    model_tier = "orchestrator"
    description = "Routes goals across OrionCreativeRuntime and OrionEngineerRuntime with SoD and policy boundaries."

    def __init__(self, router: Optional[OrionRuntimeRouter] = None) -> None:
        self.router = router or get_runtime_router()

    def execute(self, ctx: Any) -> Dict[str, Any]:
        goal = str(getattr(ctx, "goal", "") or "")
        task_id = str(getattr(ctx, "task_id", "") or f"adk_{uuid.uuid4().hex[:8]}")
        state = dict(getattr(ctx, "state", None) or {})
        report = self.router.route_and_execute(
            goal,
            task_id=task_id,
            budget=state.get("iteration_budget"),
            context=state,
            creative_executors=state.get("creative_executors"),
            engineer_executors=state.get("engineer_executors"),
            creative_tool_actions=state.get("creative_tool_actions"),
            engineer_tool_actions=state.get("engineer_tool_actions"),
        )
        if hasattr(ctx, "emit") and callable(ctx.emit):
            ctx.emit("runtime_complete", self.name, f"Dual-runtime completed with status={report.status}")
        return {
            "ok": report.ok,
            "agent": self.name,
            "summary": f"Routed '{report.domain.value}' task ({report.status}, approved={report.approved}).",
            "outputs": report.to_dict(),
            "artifacts": [a.to_dict() for a in report.artifacts],
            "written_files": [
                wf for r in report.role_results for wf in r.written_files
            ],
            "issues": list(report.issues),
        }


def create_dual_runtime_suite(
    *,
    workspace: Optional[str | Path] = None,
    policy_engine: Optional[Any] = None,
    task_agent_pro: Optional[Any] = None,
    default_max_iterations: int = 3,
    default_max_role_calls: int = 12,
    default_max_handoffs: int = 4,
) -> Tuple[OrionCreativeRuntime, OrionEngineerRuntime, OrionRuntimeRouter]:
    """Create a coordinated (creative, engineer, router) triple sharing one immutable policy boundary."""
    boundary = SecurityPolicyBoundary(policy_engine=policy_engine)
    creative = OrionCreativeRuntime(workspace=workspace, policy_boundary=boundary)
    engineer = OrionEngineerRuntime(workspace=workspace, policy_boundary=boundary)
    router = OrionRuntimeRouter(
        creative_runtime=creative,
        engineer_runtime=engineer,
        policy_boundary=boundary,
        workspace=workspace,
        default_max_iterations=default_max_iterations,
        default_max_role_calls=default_max_role_calls,
        default_max_handoffs=default_max_handoffs,
    )
    if task_agent_pro is not None:
        router.bind_task_agent_pro(task_agent_pro)
    return creative, engineer, router


_ROUTER_SINGLETON_LOCK = threading.Lock()
_ROUTER_SINGLETON: Optional[OrionRuntimeRouter] = None


def get_runtime_router(
    *,
    workspace: Optional[str | Path] = None,
    reset: bool = False,
) -> OrionRuntimeRouter:
    """Return process-wide `OrionRuntimeRouter` singleton (matching `adk_init_fixed.py` factory pattern)."""
    global _ROUTER_SINGLETON
    with _ROUTER_SINGLETON_LOCK:
        if _ROUTER_SINGLETON is None or reset:
            _, _, _ROUTER_SINGLETON = create_dual_runtime_suite(workspace=workspace)
        return _ROUTER_SINGLETON


__all__ = [
    "OrionRuntimeError",
    "SeparationOfDutiesError",
    "PolicyMutationBlockedError",
    "BudgetExceededError",
    "RoleRecruitmentError",
    "RoleExecutorMissingError",
    "HandoffValidationError",
    "RuntimeDomain",
    "RoleKind",
    "RoleSpec",
    "CREATIVE_ROLE_SPECS",
    "ENGINEER_ROLE_SPECS",
    "BUILDER_ROLES",
    "FINAL_AUDIT_ROLES",
    "ArtifactRecord",
    "RoleExecutionRequest",
    "RoleExecutionResult",
    "RecruitedRole",
    "RuntimeHandoff",
    "IterationBudget",
    "RoutingDecision",
    "RuntimeExecutionReport",
    "SecurityPolicyBoundary",
    "enforce_separation_of_duties",
    "BaseOrionRuntime",
    "OrionCreativeRuntime",
    "OrionEngineerRuntime",
    "OrionRuntimeRouter",
    "AdkRuntimeAdapter",
    "create_dual_runtime_suite",
    "get_runtime_router",
]
