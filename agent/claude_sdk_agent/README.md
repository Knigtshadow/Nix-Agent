# Nix Agent 2 — Official Claude Agent SDK Module

Drop-in copy of Aether v3.0's **Official Anthropic Claude Agent SDK** universal agent & multi-provider Anthropic `/v1/messages` gateway, installed inside `D:\AI projects\Nix-Agent-2\agent\claude_sdk_agent\` without touching `Frontend/`.

## Quick Usage

```python
from agent.claude_sdk_agent import NixClaudeSDKAgent, is_sdk_installed

agent = NixClaudeSDKAgent(
    provider="antigravity_cli",   # or "hermes_cli", "local_runtime", "claude_sdk"
    model="gemini-4-neon-medium",
)
result = agent.run_sync("Build a modern gallery pavilion in Blender and run Spatial QA")
```

## Components
- `universal_claude_agent.py`: Connects Nix Agent 2 directly to the isolated `claude-agent-sdk` venv (`ClaudeSDKClient`, `AgentDefinition` Swarm, `create_sdk_mcp_server`).
- `gateway.py`: Standalone Anthropic `/v1/messages` gateway (`127.0.0.1:18443`) routing to Google CLI (`agy`), Nous Portal OAuth (`hermes`), or local `E:\Model` (`llama-server` on RTX 5050 `Vulkan1`).
