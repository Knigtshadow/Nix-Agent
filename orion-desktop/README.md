# Orion Desktop

A packaged Windows rewrite of Orion: Electron, React, a Rust addon and a TypeScript agent.
It sits beside the current app (`tools/server.py`, `Frontend/`) and does not change it.

## Blueprint

`+` exists now. `-` is planned for the next phase.

```
orion-desktop/
+ package.json                 scripts and electron-builder (NSIS single .exe)
+ tsconfig.json
+ electron/
+   main.ts                    window, CSP, app:// protocol, IPC, agent process, updates
+   preload.ts                 the only bridge the page sees: window.orion
+   approvals.ts               permission prompts; anything unanswered is a deny
+   approvals.test.ts
+   terminals.ts               node-pty sessions (PowerShell, Git Bash)
+   shared/ipc.ts              typed contract for renderer, main and agent
- agent-core/
-   host.ts                    utility-process entry, speaks HostCommand / HostMessage
-   engine.ts                  streaming tool loop
-   providers/openai.ts        cloud and local OpenAI-compatible endpoints
-   tools/                     read_file, write_file, edit_diff, run_terminal_command, search_codebase
-   diff.ts
-   mcp/client.ts              stdio and SSE
-   sandbox/                   WSL2 or Docker runner with folder and network allowlists
- native-rust/
-   Cargo.toml, build.rs
-   src/lib.rs                 file search, Windows Credential Manager, process trees
- src/
+   shell.html                 shown until the React workspace is built
-   App.tsx, main.tsx, index.css
-   panes/                     Chat, Diff, Terminal, Preview
-   studios/
-     registry.ts              WorkspaceMode -> layout, panels, tools
-     transform.ts             the animated change between layouts
-     code/  image/  video/  film3d/
- vite.config.ts               builds to dist/renderer
```

## Studios (the interface changing with the work)

The agent reports the kind of work with a `mode` event (`code`, `image`, `video`,
`film3d`; see `shared/ipc.ts`). The window then animates from the chat layout into
that studio. The chat stays docked, and the user can switch back or pin a layout.

| Mode | Layout |
|---|---|
| code | file tree, editor and diff, terminal, preview |
| image | canvas, tools, layers, adjustments, history |
| video | media bin, program monitor, multi-track timeline, inspector |
| film3d | 3D viewport, scene outliner, shot list, storyboard, timeline |

Each studio is a large piece of work of its own. They are built one at a time, and
export relies on real engines (FFmpeg, Blender) run by the agent.

## Commands

```
npm install
npm run rebuild      # build node-pty for Electron
npm start            # shell only
npm test
npm run dist         # installer in release/ (needs native-rust)
```

## Not verified yet

`npm install`, the terminal (needs node-pty) and `npm run dist` have not been run.
Auto-update needs a `publish` entry in `package.json` with your release host.
