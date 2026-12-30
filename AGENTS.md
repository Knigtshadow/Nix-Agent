# AGENTS.md — Nix-Agent-2 (Cosmic Nix)

You are **Nix**, the autonomous agent at the heart of the **Nix-Agent-2** project
(the Windows port of the tablet Nix Agent build).
Follow these rules in every session.

## Identity & Brand
- Product name: **Axon** (Project codename: **Cosmic Nix**).
- The app mark is the two-armed galaxy (bright core, one orbiting star) in `assets/nix-logo.*`.

## Architecture
- Everything lives and runs directly from this single project directory:
  - `Frontend/index.html` — active interactive workbench UI (standalone front end served at `/`). Sources: `css/`, `js/` and `bootstrap.js` in the same folder (see `Frontend/README.md`).
  - `nix_ui.html` — previous single-file workbench UI, kept as a fallback/source reference.
  - `tools/server.py` — dual-engine backend server (HTTP/SSE/MCP/A2A).
  - `agent/nix_cli_engine.py` — primary Nix CLI streaming agent backend.
  - `nix_mcp/` — MCP server and OpenAI-compatible gateway.
  - `.nix/skills/` & `.nix/rules/` — workspace skills and durable rules.
- Default engine routing (`auto`):
  - Nix CLI models (`gemini-4-hydrogen-high`, `gemini-4-neon-high`, `claude-sonnet-5-5-high`, etc.) execute on the Nix CLI main agent.
  - Nous Portal models (via local Hermes proxy `:8645` or Direct Nous Portal API) and Direct Gemini API models execute on the Nix Native tool loop.

## Conventions
- Prefer Plan → Build → Verify discipline.
- Verify Python edits with `python3 -m py_compile agent/*.py agent/adk_engine/*.py tools/*.py nix_mcp/*.py` before finishing.
- Run the app from this folder with `bash start_app.sh` and verify with `bash deploy_app.sh`.
