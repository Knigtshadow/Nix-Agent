# Nix Agent Desktop & Clean-Room Android Parity Architecture

## 1. Thin-Shell & Shared Hub Pattern
- **Desktop**: Thin launcher + shared hub over ConnectRPC, SSE, and WebSockets.
- **Wire Race Mitigations**: Guard against premature EOFs with monotonic `seq_id` cursor replay.

## 2. Four-Zone BREAKPOINTS_V2 Adaptive Layout
- **Zone 1**: Left Navigation Sidebar (Projects, Worktree Mode, Inbox, Customizations).
- **Zone 2**: Central Conversation Canvas (Split Right/Down, A2UI & Inline Generative UI, Three.js AI Scene).
- **Zone 3**: Per-Conversation Overview Panel (Review +added/-deleted, Files, Terminal, Plugins).
- **Zone 4**: Tabbed Side Panel (Preview vs. Pinned tabs, Diff Review, Swarm Board, Built-in Browser).

## 3. Pluggable Dual-Engine Backend
- **Nix CLI Main Agent**: Streaming NDJSON autonomous runtime with native session resume.
- **Nix Native Agent**: Full tool-calling loop powered by Nous Portal (Hermes proxy :8645 or direct API) and Direct Gemini API.
