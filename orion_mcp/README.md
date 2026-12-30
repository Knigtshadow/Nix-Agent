# orion-mcp

Orion MCP server and OpenAI-compatible HTTP gateway.

Connects **any MCP client or OpenAI-compatible app** (Orion, OpenCode,
Hermes, etc.) to all models available on your signed-in **Orion CLI** account
(`Gemini 4 Neon`, `Gemini 4 Hydrogen`, `Claude Opus 5.5`, `Claude Sonnet 5.5`,
`GPT-OSS 120B`, `Gemini 3.8 Flash`, etc.).

## Quick Start

```bash
# Check current account & CLI status
python3 -m orion_mcp info

# Sign in via browser
python3 -m orion_mcp login

# List available models
python3 -m orion_mcp models

# Run stdio MCP server
python3 -m orion_mcp run

# Run OpenAI-compatible HTTP gateway on 127.0.0.1:8765
python3 -m orion_mcp proxy
```
