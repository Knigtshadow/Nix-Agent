# Nix-Agent-2 (Cosmic Nix)

**Nix-Agent-2** is the PC port of the tablet build of **Nix Agent**, an autonomous,
dual-engine AI agent workbench running entirely from a single self-contained project
directory. The source was pulled over ADB from the tablet and adapted for Windows.

## Run on PC (Windows)

```cmd
start_nix2.cmd
```

Then open http://127.0.0.1:8081 (port 8081 keeps this build separate from the
original PC project on 8080). To run on a different port, set `NIX_PORT` first.

## Providers & sign-in

Settings opens as a categorized modal (Themes / Workspace / Agents / Providers /
Models). Clicking outside the box closes it.

| Provider | Sign-in | Credential | Real model source |
| :-- | :-- | :-- | :-- |
| **Nous Portal** | Browser redirect (Hermes OAuth) | `~/.hermes` | local proxy `127.0.0.1:8645/v1/models` — **free models only** |
| **Antigravity** | Settings → Providers → **Sign in** | `~/.nix-mcp/auth.json` + `data/auth/antigravity.json` | `agy models` — **every model on your signed-in account** |

Antigravity models are **not** loaded by default. Click **Sign in** in Settings;
only after that does the app read the model list attached to your account
(Orchestrator prototypes are excluded). Signing out clears the models again.

The home visualization is now a simple calm waveform (five gradient lines that
react to commands) instead of the particle/star scene. Themes → **Waveform
animation** toggles it on/off.

`NIX_ENGINE_PROXY=http://127.0.0.1:8645` in `start_nix2.cmd` routes native turns
through the already-authenticated local Nous proxy.

## Update, Maintenance, custom providers, adaptive visuals

- **Update** (Settings → Workspace): version, check/build package, source,
  available packages & scripts, install, rollback, restart.
- **Maintenance**: `Quick check`, `Deep check` and `Apply safe fixes`, backed by
  `tools/maintenance.py`. The deep check follows the researched Windows order —
  DISM component-store health → SFC verify-only → disk/SMART → 24h event-log
  errors → stopped auto-services → device errors → network → temp usage →
  project compile/health. Repairs that need elevation are reported as exact
  commands; safe fixes only clear project `__pycache__` and flush DNS.
- **Providers → +**: choose API key / authentication / local, name the provider;
  `tools/custom_providers.py` researches it from a catalog of real endpoints,
  probes `/v1/models`, and registers it so its models appear in the picker.
- **Adaptive waveform**: `tools/animation_ai.py` is a small online learner that
  maps task/phase/source events to speed, amplitude, hue and line count. The
  Three.js hero only renders the learned state; Themes → Waveform animation
  toggles it. A live mood chip sits under the home greeting.
- Agent research (Agents section left intact): `research/agents_research.md`.

## MCP servers

`mcp_config.json` registers one stdio MCP server, loaded through
`tools/mcp_bridge.py`:

- **antigravity** — `python -m nix_mcp run` (6 tools: auth, sign-in, models, call, health, sync)

The **Sync MCP** button writes it into `~/.gemini/config/mcp_config.json`.
Gemini has been removed as a provider and from the MCP catalog.

## Architecture

- **`nix_ui.html`**: Full interactive workbench UI featuring:
  - Live **Stop** button right in the chatbox composer (plus `Esc` shortcut) with `AbortController` + backend process termination.
  - Interactive **Three.js 3D AI Animation Engine** (`assets/vendor/three.min.js`) dynamically driven by **Build (task type) × Process (phase) × Agent (profile/role) × Model (model family)** with pointer parallax and click/command shockwaves.
  - Split conversation canvas, Artifacts, Editor, Terminal, Browser, Swarm, and Nix Cognitive Core drawer.
- **`tools/server.py`**: Pure-stdlib HTTP/SSE/MCP/A2A server serving `nix_ui.html` and dual-engine agent orchestration.
- **`tools/nix_cli_engine.py`**: Primary Nix CLI streaming NDJSON main agent with native multi-turn session resumption (`cli_conv_id`).
- **`tools/agent_engine.py`, `tools/cognitive_core.py`, `tools/core_agents.py`, `tools/ki_engine.py`, `tools/hooks_engine.py`, `tools/auto_researcher.py`, `tools/updater.py`**: CoALA 4-tier memory, Knowledge Items, Core Agents, Policy Reference Monitor, Nous Portal (Hermes proxy `:8645` + direct Nous Portal API), and Direct Gemini API support.
- **`nix_mcp/`**: Nix Agent MCP server and OpenAI-compatible HTTP gateway.
- **`.nix/`**: Workspace skills (`.nix/skills/`) and durable rules (`.nix/rules/`).

## Run Directly From This Folder

```cmd
start_nix2.cmd
```

Then open http://127.0.0.1:8081. The active front end served at `/` is the
standalone workbench in `frontend/` (see `frontend/README.md`); the single-file
`nix_ui.html` is kept as a fallback/source reference.

## Android tablet

The Android client is wired to the workbench server — it loads the UI from
`http://192.168.100.114:8081/` so every change to the core files in this project
is reflected on the tablet after a reload.

- Server must listen on the LAN: `NIX_HOST=0.0.0.0` with port `8081`.
- Rebuild the APK after UI changes: `python android/build_apk.py`.
- Install over wireless ADB: `powershell -File android\install_tablet.ps1`.
  The script discovers the tablet through ADB mDNS (serial `R5GYB13J4YE`) and
  handles a signing-key mismatch by uninstalling the previous package first.
- In-app self-update downloads `/Nix-Agent.apk` from the same server.

The server compiles cleanly at launch (`python3 -m py_compile tools/*.py`).
