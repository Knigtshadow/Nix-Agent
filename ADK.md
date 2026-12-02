# Nix Agent 2 — High-Tier ADK Multi-Agent Engine Plan
> **Target Repository:** `D:\AI projects\Nix-Agent-2\`  
> **Scope:** Autonomous **Coding / App & Plugin Development**, **Video Editing & Motion Graphics**, and **Graphic Design & Presentations** — powered by an ADK-style multi-agent engine with full **Chat / Tasks** parity and shared backend support for **Nix Studio**.

---

## 1. Model Strategy (Antigravity / Nix Model Lineup)

Instead of routing every step to one model, Nix Agent 2 separates **Orchestration (thinking & planning)** from **Execution (fast tool calls & parallel work)**:

| Role | Recommended Model | Effort | Responsibilities |
| :--- | :--- | :--- | :--- |
| **Primary Orchestrator & Planner** | **Gemini 4 Carbon** *(or **Gemini 4 Neon**)* | Medium / High | Breaks user goals into phased checklists, makes architecture & creative direction decisions, reviews subagent outputs, and enforces quality gates. |
| **Generalist Coder & Designer** | **Gemini 4 Neon** | Medium / High | Best all-around balance of reasoning, coding precision, UI/UX layout, and creative media scripting. Ideal default for `Chat` and single-agent `Tasks`. |
| **Fast Parallel Executor** | **Gemini 4 Hydrogen** | Medium / High | High-speed subagent worker for surgical file edits, parallel module generation, FFmpeg/Remotion script runs, and syntax/test verification loops. |
| **Fallback / Legacy** | **Gemini 4 Argon** | Medium | Backup reasoning model when primary quotas are conserving limits. |

> **Why this works:** The **Model** is the reasoning & knowledge engine; the **Agent** is the system wrapping it with planning, tools, memory, and self-correction loops. Pairing a top-tier Orchestrator (`Carbon`/`Neon`) with a fast Executor (`Hydrogen`) produces higher quality at lower latency and token cost.

---

## 2. Core ADK-Inspired Engine Architecture

Model the Nix Agent 2 backend (`tools/server.py` + `tools/adk_engine/`) on Google's **Agent Development Kit (ADK)** patterns:

```mermaid
flowchart TD
    UI["Nix Agent 2 UI & Nix Studio\n(Chat Mode | Tasks Mode | Live Voice)"]
    API["JSON-RPC / SSE Gateway\n(tools/server.py)"]
    ORCH["OrchestratorAgent\n(Gemini 4 Carbon / Neon)"]
    SEQ["SequentialAgent\n(Plan -> Build -> Verify -> Deliver)"]
    PAR["ParallelAgent\n(Fan-Out Subagents)"]
    LOOP["LoopAgent\n(Verify & Self-Heal Gate)"]

    CODE["Code & App Subagent\n(Gemini 4 Hydrogen)"]
    VIDEO["Video & Motion Subagent\n(FFmpeg / Remotion / ae-ppro MCP)"]
    DESIGN["Graphic & Deck Subagent\n(SVG/PNG / python-pptx / UI)"]

    MEM["CoALA 4-Tier Memory Bank\n(Working | Episodic | Semantic | Skills)"]
    MCP["Typed Tool & MCP Layer\n(FS, Shell, Browser, ae-ppro, Media)"]

    UI <--> API
    API <--> ORCH
    ORCH --> SEQ
    SEQ --> PAR
    PAR --> CODE & VIDEO & DESIGN
    CODE & VIDEO & DESIGN --> LOOP
    LOOP -->|"Issues found"| PAR
    LOOP -->|"Verified PASS"| API
    ORCH <--> MEM
    CODE & VIDEO & DESIGN <--> MCP
```

### Key Agent Primitives
1. **LLM Agents** — Specialized agents with focused system prompts, domain skills, and restricted toolsets (`CodeAgent`, `VideoAgent`, `DesignAgent`, `ReviewerAgent`).
2. **Deterministic Workflow Agents**:
   - `SequentialAgent`: Guarantees strict stage order (`Index -> Plan -> Execute -> Verify -> Package`).
   - `ParallelAgent`: Runs independent workstreams simultaneously (e.g., generating video script + rendering title cards + building companion web UI in parallel).
   - `LoopAgent`: Runs automated verification (`node --check`, `py_compile`, `pytest`, FFprobe/frame inspection, slide visual check) and loops back to self-heal until all checks pass or `max_iterations` is reached.
3. **Dynamic Checkpointing & State Store**:
   - Every task persists a structured checkpoint (`plan`, `steps`, `artifacts`, `modified_files`, `verification_log`) so long video renders or multi-file app builds can pause, resume, or fork cleanly.

---

## 3. Dual-Mode Experience: `Chat` vs. `Tasks`

| Capability | `Chat` Mode | `Tasks` Mode (Gemini Tasks Parity) |
| :--- | :--- | :--- |
| **Intent** | Fast Q&A, brainstorming, live voice, quick single-file edits | End-to-end autonomous deliverable creation (apps, plugins, videos, decks, design packs) |
| **Execution** | Direct single-agent streaming turn | Full `Orchestrator -> Sequential -> Parallel -> LoopAgent` pipeline |
| **UI Feedback** | Minimalist thought/tool timeline | Live sticky checklist, subagent progress, artifact cards, diff review, downloadable outputs |
| **Output** | Inline answer / quick patch | Verified project folder, rendered `.mp4`, `.pptx` deck, icon/design pack, or installable plugin |

---

## 4. Specialized Subagent Domains

### A. Coding, Applications & Plugins Subagent
- **Capabilities**: Full-stack web apps, Python backends, Android/Capacitor apps, Antigravity/Nix plugins & MCP servers.
- **Tools**: Filesystem read/write/edit, sandboxed terminal, Git diff/review, internal Browser visual verification.
- **Verification Loop**: Automatic syntax checks (`node --check`, `py_compile`), unit tests, and live headless UI verification before marking complete.

### B. Video Editing & Motion Graphics Subagent
- **Capabilities**: Promotional videos, motion-graphics reels, kinetic typography, automated cuts/retimes, captions, and audio/voiceover syncing.
- **Tool Stack**:
  - **Adobe After Effects & Premiere Pro MCP (`ae-ppro`)**: Project inspection, JSX execution, kinetic expressions, text/footage replacement, timeline cuts/retimes, and render queue triggers.
  - **Headless Media Pipeline**: `ffmpeg` / `ffprobe` for compositing, trimming, audio ducking, and encoding; Remotion or Python `moviepy`/Pillow for programmatic motion graphics when Adobe apps aren't open.
- **Verification Loop**: Validates duration, resolution, audio streams (`ffprobe`), and extracts keyframe contact sheets for visual QA.

### C. Graphic Design & Presentations Subagent
- **Capabilities**: PowerPoint presentations (`.pptx`), brand kits, app icon packs (512px/192px/SVG/favicon), social graphics, and interactive UI mockups.
- **Tool Stack**: `python-pptx` for editable slide decks, SVG/HTML-to-PNG rendering for crisp vector graphics, and image generation tools for hero artwork.
- **Verification Loop**: Checks text overflow, contrast, asset dimensions, and renders preview thumbnails into the Artifacts & Overview panels.

---

## 5. Memory, Reliability & Shared Nix Studio Protocol

- **CoALA 4-Tier Memory Bank**:
  - *Working*: Active task state, selected project folder, open files.
  - *Episodic*: Past task run traces (what succeeded or failed).
  - *Semantic*: User preferences, brand colors, typography, coding conventions.
  - *Procedural*: Reusable skills & templates (e.g., "YouTube Short Template", "Nix Plugin Scaffold").
- **Unified JSON-RPC / SSE Contract**:
  - Both **Nix Agent 2** (full local dev workbench) and **Nix Studio** (streamlined creative/media workspace) connect to the same backend engine endpoints (`/api/agent/tasks/run`, `/api/agent/stream`, `/api/mcp/*`, `/api/memories`), emitting unified events (`plan`, `step`, `thought`, `tool`, `artifact`, `diff`, `verify`).

---

## 6. Phased Implementation Roadmap (in `D:\AI projects\Nix-Agent-2\`)

### Phase 1 — Core ADK Engine, Auto-Selector & Orchestrator (`tools/adk_engine/`)
- [x] Create `tools/adk_engine/base.py` (`AgentContext`, `AgentEvent`, `BaseAgent`, `ToolRegistry`).
- [x] Create `tools/adk_engine/auto_selector.py` (`AutoSelection`, `auto_select_plan` — automatically picks optimal model tier, thinking effort, workflow topology, subagents, and LoopAgent budget).
- [x] Create `tools/adk_engine/workflows.py` (`SequentialAgent`, `ParallelAgent`, `LoopAgent` with checkpointing).
- [x] Create `tools/adk_engine/orchestrator.py` with auto-selection and model routing (`Gemini 4 Carbon`/`Neon` Orchestrator + `Gemini 4 Hydrogen` Executor).

### Phase 2 — Domain Subagents & Real Execution Bridges
- [x] Build `tools/adk_engine/llm_bridge.py` connecting subagents to `nix_cli_engine` (with clean local fallback).
- [x] Build `tools/adk_engine/agents/coder.py` (coding, app & plugin scaffolding + syntax verification).
- [x] Build `tools/adk_engine/agents/video.py` (FFmpeg real 1080p `.mp4` preview renderer + After Effects `ae_render.jsx` + `ae-ppro` MCP).
- [x] Build `tools/adk_engine/agents/design.py` (real 3-slide `python-pptx` `.pptx` deck + interactive `deck_preview.html` + vector `.svg`).
- [x] Build `tools/adk_engine/agents/research.py` (workspace architecture & language audit -> `research_report.md`).

### Phase 3 — Live SSE Streaming & Tasks Mode Wiring (`tools/server.py`, `frontend/`)
- [x] Expose `GET /api/adk/status`, `POST /api/adk/auto-select`, `POST /api/adk/run`, `POST /api/adk/stream` (live SSE), `GET /api/adk/checkpoints`, and `GET /api/adk/checkpoints/<task_id>` in `tools/server.py`.
- [x] Wire **Tasks** mode in `frontend/components.js` directly to live SSE streaming (`/api/adk/stream` with fallback to `/api/adk/run`) and sync ADK checkpoints into the right **Overview** panel (`frontend/app.js`).

### Phase 4 — Memory & Skill Learning
- [x] Connect CoALA memory recall (`tools/adk_engine/memory_bridge.py`) before planning and record episodic runs after completion.
- [x] Add one-click **"Save as Reusable Skill"** (`POST /api/adk/skills/save`, `GET /api/adk/skills`) in the Tasks UI.

### Phase 5 — Verification & Nix Studio Bridge
- [x] Run end-to-end automated tests across all 4 verticals (`code`, `video`, `design`, `research`) including real `.mp4` + `.pptx` generation, AutoSelector, memory, guardrails, async task sessions, and Viral Reel Engine in `tools/test_adk_engine.py` + `tools/test_strong_agent.py` (**16/16 pytest passing**).
- [x] Expose the shared JSON-RPC/SSE client spec (`tools/adk_engine/studio_protocol.py`) for **Nix Studio**.

### Phase 6 — Gemini Desktop Parity, Viral Reel Engine & Offline Media Models
- [x] **Async Background Task Sessions & Guardrails** (`tools/adk_engine/task_manager.py`, `guardrails.py`): Independent task lifecycles (`queued/in_progress/requires_action/paused/completed/cancelled`), HITL approval gates, strict workspace sandboxing, and adversarial `CriticSubagent` + ACE reflection lessons.
- [x] **Gemini Task UI Parity** (`frontend/components.js`, `frontend/app.js`): Sandboxed `/api/adk/artifact` preview server, inline interactive preview card (`.nw-inline-preview` with prev/next/Export/Fullscreen), vertical wrench-icon timeline (`.nw-spark-steps`), and top-right `Computer` / `Complete` pills.
- [x] **Viral Reel & Video Montage Engine** (`tools/adk_engine/viral_reel_engine.py`, `agents/video.py`): Automated 9:16 high-retention montage blueprints (A-roll vs B-roll rules, 4-layer character cutout z-stack for text-behind-subject, kinetic captions, and After Effects `ae_render.jsx` generation).
- [x] **Offline Media & Vision Model Downloader** (`tools/adk_engine/model_downloader.py`, `GET/POST /api/adk/media-models`, Settings → Models UI): Local management and download of `rvm-mobilenetv3`, `birefnet-lite`, `sam2-tiny`, `faster-whisper-small`, and `realesrgan-x2`.
- [x] **Electron Desktop Wrapper** (`electron/main.js`, `scripts/start_nix2_electron.cmd`): Organized desktop launch entry point with archived legacy backups/logs.
