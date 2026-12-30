"""Orion — ADK-Inspired Multi-Agent Engine.

Provides Google ADK architectural primitives tailored to Orion and Orion Studio:
- BaseAgent, AgentContext, AgentEvent, AgentResult, ToolRegistry
- Deterministic Workflow Agents: SequentialAgent, ParallelAgent, LoopAgent
- Central OrchestratorAgent with Gemini 4 Carbon / Neon / Hydrogen / Argon routing
- Unified Brain Router (`brain_router`) and AG-UI `MultiEngineRouter` for multi-engine dispatch
"""

from __future__ import annotations

import importlib

from .base import (
    MODEL_ROUTING,
    AgentContext,
    AgentEvent,
    AgentResult,
    BaseAgent,
    ToolSpec,
    ToolRegistry,
)
from .workflows import LoopAgent, ParallelAgent, SequentialAgent
from .orchestrator import OrchestratorAgent, classify_goal_domains
from .auto_selector import AutoSelection, auto_select_plan
from .device_executor import detect_device_profile, execute_device_command
from .llm_bridge import (
    GOOGLE_PERSISTENT_AGENT_MODELS,
    NOUS_PORTAL_MODELS,
    NousPortalClient,
    PersistentGoogleAgentClient,
    adk_brain_status,
    call_adk_llm,
    execute_tool_calls_parallel,
)
from .guardrails import assert_path_in_workspace, evaluate_action_risk, sanitize_untrusted_text
from .memory_bridge import AdkMemoryBridge
from .model_downloader import MEDIA_MODEL_CATALOG, OfflineModelManager
from .studio_protocol import STUDIO_PROTOCOL_SPEC, format_sse_event
from .task_manager import AdkTaskManager, BackgroundTaskSession, get_task_manager
from .durable_store import DurableInterrupt, DurableStepRecord, SqliteDurableStore
from .codeact_worker import CodeActWorker, audit_python_ast
from .claude_sdk_worker import ClaudeSdkWorker
from .harness_runner import HarnessRunner, SprintSpec
from .ag_ui_adapter import (
    AG_UI_PROTOCOL_SPEC,
    AgUiStreamAdapter,
    MultiEngineRouter,
    compute_rfc6902_patch,
    format_ag_ui_sse,
)
from .prompt_enhancer import EnhancedPromptPlan, LocalPromptEnhancer
from .drive_bus import DriveBus, get_drive_bus
from .gemini_tasks_gateway import (
    GEMINI_API_VERSION,
    GeminiTaskStore,
    GeminiTasksClient,
    GeminiTasksGateway,
    build_document_slice_block,
    build_sandbox_hooks,
    denormalize_computer_use_coords,
    evaluate_computer_use_action,
    get_gemini_tasks_gateway,
    preserve_stateless_signatures,
    requires_human_approval,
    sanitize_untrusted_text_chunked,
    select_model_and_config,
    validate_gemini4_generation_config,
)
from .viral_reel_engine import (
    build_viral_reel_plan,
    generate_ae_viral_reel_jsx,
    generate_lab_cutout_renderer_py,
    generate_premiere_assembly_jsx,
    package_montage_bundle,
    probe_media_environment,
)

# Lazy submodule map to avoid circular imports with orchestrator / llm_bridge.
_LAZY_SUBMODULES = {
    "brain_router": ".brain_router",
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
    "MODEL_ROUTING",
    "AgentContext",
    "AgentEvent",
    "AgentResult",
    "BaseAgent",
    "ToolSpec",
    "ToolRegistry",
    "SequentialAgent",
    "ParallelAgent",
    "LoopAgent",
    "OrchestratorAgent",
    "classify_goal_domains",
    "AutoSelection",
    "auto_select_plan",
    "brain_router",
    "detect_device_profile",
    "execute_device_command",
    "adk_brain_status",
    "call_adk_llm",
    "assert_path_in_workspace",
    "evaluate_action_risk",
    "sanitize_untrusted_text",
    "AdkMemoryBridge",
    "MEDIA_MODEL_CATALOG",
    "OfflineModelManager",
    "STUDIO_PROTOCOL_SPEC",
    "format_sse_event",
    "AdkTaskManager",
    "BackgroundTaskSession",
    "get_task_manager",
    "DurableInterrupt",
    "DurableStepRecord",
    "SqliteDurableStore",
    "CodeActWorker",
    "audit_python_ast",
    "ClaudeSdkWorker",
    "HarnessRunner",
    "SprintSpec",
    "AG_UI_PROTOCOL_SPEC",
    "AgUiStreamAdapter",
    "MultiEngineRouter",
    "compute_rfc6902_patch",
    "format_ag_ui_sse",
    "build_viral_reel_plan",
    "generate_ae_viral_reel_jsx",
    "generate_premiere_assembly_jsx",
    "generate_lab_cutout_renderer_py",
    "package_montage_bundle",
    "probe_media_environment",
    "GEMINI_API_VERSION",
    "GeminiTaskStore",
    "GeminiTasksClient",
    "GeminiTasksGateway",
    "get_gemini_tasks_gateway",
    "select_model_and_config",
    "validate_gemini4_generation_config",
    "build_document_slice_block",
    "build_sandbox_hooks",
    "sanitize_untrusted_text_chunked",
    "requires_human_approval",
    "denormalize_computer_use_coords",
    "evaluate_computer_use_action",
    "preserve_stateless_signatures",
    "EnhancedPromptPlan",
    "LocalPromptEnhancer",
    "DriveBus",
    "get_drive_bus",
]

try:
    from .creative_director_brain import (
        ELITE_CREATIVE_HUBS,
        MURCH_RULE_OF_SIX,
        VIRAL_STYLE_ARCHETYPES,
        compute_retention_energy_curve,
        extract_visual_metaphors,
        generate_creative_treatments,
        seed_creative_knowledge_to_memory,
    )
except ImportError:
    pass

try:
    from .cognitive_creativity_loop import (
        CROSS_DOMAIN_ANALOGIES,
        DualProcessBrain,
        VisualFeederEngine,
        VisualGenome,
        extract_visual_genome,
        sanitize_arabic_display_text,
    )
except ImportError:
    pass

try:
    from .auto_visual_feeder import (
        CREATIVE_SOURCE_CATALOG,
        VIRAL_REEL_ANATOMY_2026,
        AutomatedVisualFeeder,
    )
except ImportError:
    pass


# --- ADK 2.0 Statistical & Multi-Provider Engines (Google Persistent Agent + Nous Portal + OTel + Evals) ---
from .telemetry_otel import (
    OrionTelemetryExporter,
    OTelSpanRecord,
    estimate_span_cost_usd,
    get_telemetry_exporter,
)
from .adk_eval_suite import (
    AgentEvaluator,
    EvalCase,
    EvalCaseResult,
    score_informational_efficiency,
    score_tool_trajectory,
)
try:
    from .autonomous_reel_pipeline import render_autonomous_viral_reel
except Exception:
    render_autonomous_viral_reel = None  # type: ignore

try:
    from .media_compressor import (
        CompressionPolicy,
        CompressionResult,
        MediaCompressorEngine,
        get_media_compressor,
    )
except Exception:
    CompressionPolicy = None  # type: ignore
    CompressionResult = None  # type: ignore
    MediaCompressorEngine = None  # type: ignore
    get_media_compressor = None  # type: ignore

for _opt_sym in (
    "ELITE_CREATIVE_HUBS",
    "MURCH_RULE_OF_SIX",
    "VIRAL_STYLE_ARCHETYPES",
    "compute_retention_energy_curve",
    "extract_visual_metaphors",
    "generate_creative_treatments",
    "seed_creative_knowledge_to_memory",
    "CROSS_DOMAIN_ANALOGIES",
    "DualProcessBrain",
    "VisualFeederEngine",
    "VisualGenome",
    "extract_visual_genome",
    "sanitize_arabic_display_text",
    "CREATIVE_SOURCE_CATALOG",
    "VIRAL_REEL_ANATOMY_2026",
    "AutomatedVisualFeeder",
):
    if _opt_sym in globals() and _opt_sym not in __all__:
        __all__.append(_opt_sym)

try:
    from .visual_learning_engine import (
        BoundedRefinementGuard,
        VisualDecomposition,
        VisualLearningEngine,
        analyze_with_vision_model,
        critique_comparison_with_vision_model,
        decompose_video,
        evaluate_human_craft,
        get_visual_learning_engine,
        scan_lesson_policy,
    )
except Exception:
    BoundedRefinementGuard = None  # type: ignore
    VisualDecomposition = None  # type: ignore
    VisualLearningEngine = None  # type: ignore
    analyze_with_vision_model = None  # type: ignore
    critique_comparison_with_vision_model = None  # type: ignore
    decompose_video = None  # type: ignore
    evaluate_human_craft = None  # type: ignore
    get_visual_learning_engine = None  # type: ignore
    scan_lesson_policy = None  # type: ignore

try:
    from .orion_runtimes import (
        BUILDER_ROLES,
        CREATIVE_ROLE_SPECS,
        ENGINEER_ROLE_SPECS,
        FINAL_AUDIT_ROLES,
        AdkRuntimeAdapter,
        ArtifactRecord,
        BaseOrionRuntime,
        BudgetExceededError,
        HandoffValidationError,
        IterationBudget,
        OrionCreativeRuntime,
        OrionEngineerRuntime,
        OrionRuntimeError,
        OrionRuntimeRouter,
        PolicyMutationBlockedError,
        RecruitedRole,
        RoleExecutionRequest,
        RoleExecutionResult,
        RoleExecutorMissingError,
        RoleKind,
        RoleRecruitmentError,
        RoleSpec,
        RoutingDecision,
        RuntimeDomain,
        RuntimeExecutionReport,
        RuntimeHandoff,
        SecurityPolicyBoundary,
        SeparationOfDutiesError,
        create_dual_runtime_suite,
        enforce_separation_of_duties,
        get_runtime_router,
    )
except Exception:
    pass

for _sym in (
    "OrionTelemetryExporter",
    "OTelSpanRecord",
    "estimate_span_cost_usd",
    "get_telemetry_exporter",
    "AgentEvaluator",
    "EvalCase",
    "EvalCaseResult",
    "score_informational_efficiency",
    "score_tool_trajectory",
    "GOOGLE_PERSISTENT_AGENT_MODELS",
    "NOUS_PORTAL_MODELS",
    "NousPortalClient",
    "PersistentGoogleAgentClient",
    "execute_tool_calls_parallel",
    "render_autonomous_viral_reel",
    "CompressionPolicy",
    "CompressionResult",
    "MediaCompressorEngine",
    "get_media_compressor",
    "VisualDecomposition",
    "VisualLearningEngine",
    "analyze_with_vision_model",
    "decompose_video",
    "get_visual_learning_engine",
    "BoundedRefinementGuard",
    "evaluate_human_craft",
    "critique_comparison_with_vision_model",
    "scan_lesson_policy",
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
):
    if _sym not in __all__:
        __all__.append(_sym)
