# Nix Agent 2 — Deep Dive: Inter-Model, Multi-Agent & Computer-Action Communication Architecture

## 1. The Core Problem
When an AI system runs multiple models (e.g., Gemini, Claude, Nous Portal, local Ollama) alongside multiple specialized subagents (Video, Code, Design, Research, Computer Action, Critic) and must execute real actions on a Windows PC (`Katana271`), naive text-chaining breaks down:
- Models hallucinate tool names or parameters when passing free-form prose between agents.
- Subagents lose shared state or overwrite each other's outputs.
- Computer actions (shell commands, file writes, UI clicks, FFmpeg renders) can flash `cmd` windows, race on files, or bypass safety rules.

Nix Agent 2 solves this with a **3-Layer Deterministic Communication Fabric**.

---

## 2. Layer 1 — Model-to-Orchestrator Protocol (Structured Intent & Tool Contracts)
Instead of passing raw chat prose directly to workers, every user prompt enters `MasterAgent` (`agent/unified/master_agent.py`) and is compiled by `PromptInterpreter` (`agent/unified/prompt_interpreter.py`) into a strict typed schema:

1. **Intent & Parameter Extraction:** Classifies primary and secondary intents (`video`, `code`, `computer_action`, `design`, `research`) and extracts concrete parameters (e.g., for video: resolution `1080x1920` vs `1920x1080`, exact duration, mood, color palette RGB, scene storyboard, and audio BPM/frequency).
2. **Model Router Abstraction (`llm_bridge` / `model_adapter`):**
   - **Reasoning / Planning calls** route to high-context models (Gemini / Nous Portal `:8645` / Claude) with `response_mime_type: "application/json"` or strict JSON tool schemas.
   - **Fast local deterministic/CV/FFmpeg steps** bypass cloud LLM latency completely and run natively on `Katana271` (RTX 5050 + 24 cores).
   - **Zero-Prototype Contract:** Every tool contract returns verified machine-readable outputs (file paths, byte sizes, `ffprobe` stream metadata, exit codes, SHA-256 hashes)—never placeholder text.

---

## 3. Layer 2 — Master Agent ↔ Orchestrator ↔ Subagents (Blackboard + DAG Bus)
All subagents live in one unified package (`agent/unified/`) and communicate exclusively through a shared **`Blackboard`** (`subagents.py`):

```
User Prompt
    │
    ▼
MasterAgent (single entry point)
    │  dispatch(InterpretedPrompt)
    ▼
OrchestratorAgent (DAG router)
    ├──► VideoProductionSubagent   ──► writes artifacts["video"] (real MP4 + ffprobe)
    ├──► CodingSubagent            ──► writes subagent_outputs["code"]
    ├──► ComputerActionSubagent    ──► calls Katana_Agent_Bridge (127.0.0.1:8095)
    ├──► DesignSubagent            ──► audits Frontend / VisualUIRefiner
    ├──► ResearchSubagent          ──► synthesizes grounded context
    │
    ▼  (after worker completion)
CriticSubagent (QA Gate)           ──► verifies streams, hashes, non-empty outputs
    │
    ▼
MasterAgent returns final verified result + full communication_trace
```

- **Why a Blackboard beats ad-hoc function calls:**
  - Every handoff is logged as an `AgentMessage(sender, recipient, kind, payload, timestamp)` so any model or UI can inspect the exact chain of custody.
  - Subagents never need to know each other's internal implementation—they read inputs from `board.artifacts` and write typed outputs back to `board.subagent_outputs`.
  - **`CriticSubagent` acts as a hard QA gate:** If a video lacks an audio stream, fails `ffprobe`, or produces a zero-byte file, `CriticSubagent` fails the run instead of letting a broken prototype slip through.

---

## 4. Layer 3 — Agent-to-Computer Execution Fabric (Performing Real PC Actions)
When an agent needs to act on `Katana271` (run `ffmpeg`, edit code, open browsers, click UI elements, or inspect screenshots), it traverses **4 hardened execution channels**:

1. **Silent Native Subprocess Layer (`tools/silent_subprocess.py`):**
   - Globally injects `subprocess.CREATE_NO_WINDOW` on Windows for every `Popen` call so background `ffmpeg`, `ffprobe`, `node`, `git`, and `rclone` executions never flash black `cmd` windows.
2. **Local Fast-Path API & SSE Callbacks (`Katana_Agent_Bridge` on `http://127.0.0.1:8095`):**
   - Sub-10 ms `POST /exec` for allowlisted binaries and guarded PowerShell/file ops.
   - Real-time `GET /events` Server-Sent Events (SSE) stream + async HTTP webhook callbacks so the Tasks Agent and Master Agent react to completion instantly without polling.
   - Strict path guardrails (`allowed_roots` allowlist + explicit write-protection rules).
3. **Model Context Protocol (MCP) & Visual/GUI Automation (`mcp_bridge`, `ui_automation_bridge`, `vision_ui_engine`):**
   - **MCP** exposes typed filesystem, browser, and developer tools uniformly across Gemini, Claude, and local models.
   - **Visual Closed-Loop (`vision_ui_engine`):** Before and after UI changes, the agent captures a live screenshot (`vision_capture`), computes deterministic WCAG contrast/layout metrics + VLM critique (`vision_analyze`), applies refinements, and verifies the visual delta (`vision_diff`).
4. **On-Demand Cloud-to-PC Bridge (`Katana_Agent_Bridge` on Google Drive):**
   - Strictly dormant by default (zero server-side auto-init). Only activates into 350 ms Drive API v3 Keep-Alive mode when explicitly commanded by the user (`start bridge` / `connect to Katana271`) across the 3 authorized accounts (`meta.nix1@gmail.com`, `metaai2pro@gmail.com`, `amr220896@gmail.com`).

---

## 5. Closed-Loop Execution Lifecycle (Summary)
1. **Understand:** `PromptInterpreter` turns natural language into typed intent + parameters.
2. **Plan & Route:** `OrchestratorAgent` dispatches only the needed subagents on the `Blackboard`.
3. **Act on PC:** Subagents execute real native tools (`ffmpeg`, `node`, `Katana_Agent_Bridge`, MCP) silently (`CREATE_NO_WINDOW`).
4. **Observe & Verify:** `CriticSubagent` + `ffprobe` / `VisualUIRefiner` inspect the real output bytes/frames.
5. **Report:** `MasterAgent` returns verified artifacts + full `communication_trace` to the UI or cloud agent.
