# Antigravity 2.0 Desktop & Clean-Room Android Parity Architecture

## 1. Thin-Shell & Shared Hub Pattern
- **Desktop**: Thin launcher + monolithic shared Go hub (`--subclient_type hub`) over ConnectRPC (`exa.language_server_pb.LanguageServerService/*`), SSE, and JSON-Protobuf WebSockets with `x-codeium-csrf-token`.
- **Wire Race Mitigations**: Guard against `STATE_IDLE` arriving ~1ms before `STATE_DONE` (50ms drain grace) and premature WebSocket `1000 OK` EOFs without terminal `StopReason` (monotonic `seq_id` cursor replay).

## 2. Four-Zone BREAKPOINTS_V2 Adaptive Layout
- **Zone 1**: Left Navigation Sidebar (Projects, Worktree Mode, Playground, Inbox, Customizations).
- **Zone 2**: Central Conversation Canvas (Split Right/Down, A2UI & Inline Generative UI <=500px, Voice Mode Dock).
- **Zone 3**: Per-Conversation Overview Panel (Review +added/-deleted, Files, Terminal, Plugins + 8 sections).
- **Zone 4**: Tabbed Side Panel (Preview vs. Pinned tabs, Diff Review scopes, Swarm Board/Members/Graph, Built-in Browser, MCP Apps).
- **Breakpoints**: Compact (<600dp), Medium (600-839dp), Expanded (840-1199dp), Large (1200-1599dp), Extra-Large (>=1600dp).

## 3. Pluggable Four-Backend HarnessTransport
- **Mode A (Cloud)**: Google Managed Sandbox (`antigravity-preview-09-2026`) via Interactions API + `seq_id` replay.
- **Mode B (Remote/SSH)**: Workstation relay via Remote Control tunnel or SSH TCP forwarding.
- **Mode C (On-Device Edge)**: In-process ADK for Android + JGit + Gemini Nano + Android 17 AppFunctions.
- **Mode D (Local Linux VM / Termux)**: Loopback 127.0.0.1 / vsock ConnectRPC or ACP stdio bridge.

## 4. Security, Backpressure & Persistence Invariants
- **33.33ms Frame Coalescer**: Batches 700 events/sec (5-agent Swarm) into 30 UI flushes/sec (23.3x reduction), flushing `ToolApprovalRequested` and `DONE` immediately.
- **Reference Monitor**: Blocks Lethal Trifecta exfiltration (`cat .env`, webhook sinks), Groundfall flag injection (`-Xsh`), and unauthorized tablet screen control.
- **Persistence**: Atomic WAL SQLite summaries (preventing Bug #13 zero-fill) and verbatim unbounded storage of Gemini 3/4 `thought_signature` blobs.
