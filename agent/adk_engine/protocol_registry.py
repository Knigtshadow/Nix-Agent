"""A2A (Agent2Agent) & MCP (Model Context Protocol) Agent Registry for Orion.

Implements Pillar 6 (Protocol Stack & Ecosystem Integrations):
  - MCP Tool & Resource Discovery Manifest (structured JSON Schema declarations)
  - A2A Agent Card & Inter-Agent Delegation Contracts (resumable task routing)
  - PolicyGuardian & ActionSafetyAgent risk metadata attached to every capability
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class MCPToolSpec:
    name: str
    module: str
    description: str
    risk_level: str                # "safe" | "mutating" | "high_risk"
    requires_hitl: bool = False
    input_schema: Dict[str, Any] = field(default_factory=dict)


@dataclass
class A2AAgentCard:
    agent_id: str
    name: str
    version: str
    description: str
    capabilities: List[str]
    protocols: List[str] = field(default_factory=lambda: ["A2A/1.0", "MCP/1.0"])
    default_thinking_level: str = "high"
    endpoint_uri: str = "local://orion/adk"
    security_policies: List[str] = field(default_factory=lambda: [
        "PolicyGuardian",
        "ActionSafetyAgent-3Way",
        "ZeroCredentialIsolation",
        "IndirectPromptInjectionFilter",
    ])


def build_orion_mcp_registry() -> List[MCPToolSpec]:
    """Return all registered Orion video, studio, montage, SFX, and QA MCP tool contracts."""
    return [
        MCPToolSpec(
            name="orion.montage.analyze",
            module="agent.adk_engine.montage_engine",
            description="Two-pass hybrid acoustic + word-level Faster-Whisper montage analyzer (zero mid-sentence cuts, director-prompt stripping, SAR=1:1).",
            risk_level="safe",
            input_schema={"type": "object", "properties": {"video_path": {"type": "string"}, "language": {"type": "string"}}, "required": ["video_path"]},
        ),
        MCPToolSpec(
            name="orion.camera.subpixel_render",
            module="agent.adk_engine.scene_autofill",
            description="Flicker-free float32 cv2.warpAffine virtual studio camera (eased dolly push-in, lateral pan, crash-zoom, progressive-bokeh step-back autofill).",
            risk_level="mutating",
            input_schema={"type": "object", "properties": {"zoom_scale": {"type": "number"}, "dx": {"type": "number"}, "dy": {"type": "number"}}, "required": ["zoom_scale"]},
        ),
        MCPToolSpec(
            name="orion.sound.plan_and_synthesize",
            module="agent.adk_engine.sound_engine",
            description="14-feature x 8-emotion retention SFX planner + 12 pure-NumPy 48 kHz stereo DSP synthesizers + EBU R128 broadcast stem mixer.",
            risk_level="mutating",
            input_schema={"type": "object", "properties": {"events": {"type": "array"}, "niche": {"type": "string"}}, "required": ["events"]},
        ),
        MCPToolSpec(
            name="orion.critic.forensic_audit",
            module="agent.adk_engine.agents.critic",
            description="Forensic MP4 QA: SAR=1:1, EBU R128 LUFS/True Peak, black/freeze frames, second-derivative temporal screen-flicker audit, and SFX anti-spam.",
            risk_level="safe",
            input_schema={"type": "object", "properties": {"video_path": {"type": "string"}}, "required": ["video_path"]},
        ),
        MCPToolSpec(
            name="orion.security.verify_external",
            module="agent.adk_engine.guardrails",
            description="ActionSafetyAgent 3-way intent verification (original goal + session steps + pending payload) overriding Always Allow on high-risk drift.",
            risk_level="high_risk",
            requires_hitl=True,
            input_schema={"type": "object", "properties": {"tool_name": {"type": "string"}, "pending_payload": {"type": "object"}}, "required": ["tool_name", "pending_payload"]},
        ),
    ]


def build_orion_a2a_cards() -> List[A2AAgentCard]:
    """Return A2A Agent Cards for Coordinator + specialist worker subagents."""
    return [
        A2AAgentCard(
            agent_id="orion-orchestrator-v2",
            name="Orion OrchestratorAgent",
            version="2.0.0",
            description="Coordinator agent running the 5-stage ReAct loop, dynamic thinking_level, DAG planning, Context Caching, and Quota Economics.",
            capabilities=["dag_planning", "ambiguity_gate", "multi_agent_routing", "self_repair_loop"],
            default_thinking_level="high",
        ),
        A2AAgentCard(
            agent_id="orion-video-director-v2",
            name="Orion VideoSubagent",
            version="2.0.0",
            description="Autonomous cinema director for word-locked montage, sub-pixel studio camera choreography, progressive-bokeh autofill, Kodak 2383 grading, and emotion-driven SFX.",
            capabilities=["script_aware_montage", "virtual_studio_camera", "scene_autofill", "retention_sfx", "kodak_2383_grade"],
            default_thinking_level="high",
        ),
        A2AAgentCard(
            agent_id="orion-forensic-critic-v2",
            name="Orion CriticSubagent",
            version="2.0.0",
            description="Adversarial QA verifier enforcing SAR=1:1, EBU R128 broadcast audio, zero black/freeze frames, temporal flicker stability, and complete script delivery.",
            capabilities=["mp4_forensic_qa", "temporal_flicker_detection", "script_completeness_audit", "sfx_anti_spam_check"],
            default_thinking_level="xhigh",
        ),
    ]


def export_protocol_manifest(out_path: str | Path) -> Path:
    """Export unified A2A + MCP Agent Registry JSON manifest."""
    p = Path(out_path).resolve()
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "registry": "Orion Protocol Registry",
        "schema_version": "2026.1",
        "protocols_supported": ["MCP/1.0", "A2A/1.0", "AP2-HITL-Gate"],
        "a2a_agents": [asdict(c) for c in build_orion_a2a_cards()],
        "mcp_tools": [asdict(t) for t in build_orion_mcp_registry()],
    }
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return p
