# Nix-Agent-2 Project Structure

Organized layout of `D:\AI projects\Nix-Agent-2`:

## Core Runtime
- `tools/` — Local HTTP/SSE server (`server.py`), sole background agent (`claude_agent_engine.py` v2.0.0), local Anthropic↔OpenAI bridge (`local_anthropic_bridge.py`), heavy task queue (`heavy_tasks.py`), and test suites (`test_claude_agent_brain.py`, `test_smoke.py`).
- `agent/` — Core cognitive modules:
  - `cognitive_core.py` — Policy reference monitor, autonomy gates (Turbo/L5 auto-approve + hard safety denies), circuit breaker.
  - `llamacpp_engine.py` — Local GPU GGUF runtime (synced with `data/aether_models_config.json` and `E:\Model`).
  - `memory_fts.py` — Unified CoALA FTS5 memory bank with recency decay.
  - `mcp_pool.py` — Secret-scrubbed MCP stdio pool.
  - `aether_brain/` — Copied Aether Blender Agent brain modules (13 Python modules).
  - `aether_knowledge/skills/` — Copied Aether Blender skills & procedural knowledge.
  - `adk_engine/`, `nix_sdk/`, `Task Agent pro/` — Specialized agent submodules.
- `nix_mcp/` — OAuth credential store (Windows DPAPI encrypted) and streaming MCP proxy.

## Desktop & Frontend
- `electron/` — Electron desktop shell (`main.js`) with recursive live hot-reload watchers for `Frontend/`, `tools/`, and `agent/`.
- `Frontend/` — Compact dark onyx UI (`index.html`, `app.js`, `components.js`, `styles.css`, `platform.css`, `composer.css`, `popover.css`).
- `android/` — Android companion WebView app (`MainActivity.java`).

## Configuration, Data & Archives
- `data/` — Runtime config and databases (`aether_models_config.json`, `local_models_config.json`, `aether_memory.db`, `aether_memory_export.json`).
- `scripts/` — Windows launch scripts (`start_nix2.cmd`, `start_nix2_electron.cmd`).
- `logs/` — Runtime logs.
- `archive/scratch/` — Archived one-off inspection and probe scripts (`_aether_inspect.py`, `_aether_report.json`, `_read_wiring.py`, `_wiring_dump.json`).
