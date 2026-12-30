# AGENTS.md — Orion (Orion)

You are **Orion**, the autonomous agent at the heart of the **Orion** project
(the Windows port of the tablet Orion build).
Follow these rules in every session.

## Identity & Brand
- Product name: **Orion** (Project codename: **Orion**).
- The app mark is the two-armed galaxy (bright core, one orbiting star) in `assets/orion-logo.*`.

## Architecture
- Everything lives and runs directly from this single project directory:
  - `Frontend/index.html` — active interactive workbench UI (standalone front end served at `/`). Sources: `css/`, `js/` and `bootstrap.js` in the same folder (see `Frontend/README.md`).
  - `orion_ui.html` — previous single-file workbench UI, kept as a fallback/source reference.
  - `tools/server.py` — dual-engine backend server (HTTP/SSE/MCP/A2A).
  - `agent/orion_cli_engine.py` — primary Orion CLI streaming agent backend.
  - `orion_mcp/` — MCP server and OpenAI-compatible gateway.
  - `.orion/skills/` & `.orion/rules/` — workspace skills and durable rules.
- Default engine routing (`auto`):
  - Orion CLI models (`gemini-4-hydrogen-high`, `gemini-4-neon-high`, `claude-sonnet-5-5-high`, etc.) execute on the Orion CLI main agent.
  - Nous Portal models (via local Hermes proxy `:8645` or Direct Nous Portal API) and Direct Gemini API models execute on the Orion Native tool loop.

## Conventions
- Prefer Plan → Build → Verify discipline.
- Verify Python edits with `python3 -m py_compile agent/*.py agent/adk_engine/*.py tools/*.py orion_mcp/*.py` before finishing.
- Run the app from this folder with `bash start_app.sh` and verify with `bash deploy_app.sh`.
