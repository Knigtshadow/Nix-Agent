# Orion — Windows Desktop App

The agentic Orion workbench packaged as a **native Windows application** built from
five languages, each doing what it is best at:

| Layer | Language | Artifact | Role |
| :--- | :--- | :--- | :--- |
| Shell | **C++17** (Win32 + WebView2) | `OrionAgent.exe` (~1 MB) | borderless dark window, rounded corners, tray residency, single instance, job-object process lifetime, native bridge |
| Supervisor | **Go** | `orion-supervisor.exe` (~6 MB) | free-port allocation, hidden Python launch, health gating, watchdog restarts, graceful shutdown |
| Agent backend | **Python** (stdlib only) | `app/tools/server.py` | ReAct + Plan-Build-Verify agent loop, SSE streaming, tools, approvals, subagents, scheduler, SQLite |
| Desktop bridge | **TypeScript** | `native.ts` → `native.js` | native titlebar (drag region + window controls), title sync, turn-done notifications; no-op in plain browsers |
| Workbench UI | **JavaScript** (Three.js) | `orion_ui.html` | animated particle-ribbon hero mark, phase-reactive ambient background, dotted-wave dock, animated step rows |

## Build

```powershell
powershell -ExecutionPolicy Bypass -File tools\native\build_windows.ps1
```

The script is self-bootstrapping: it fetches the Go toolchain (local, no admin)
and the WebView2 SDK NuGet package if missing, compiles the TypeScript bridge
(`npx tsc`), renders the UI (`make_app.py` injects `native.js`), builds the Go
supervisor and the C++ shell (LLVM-MinGW `g++` + `windres` for the icon/manifest),
and packages everything into `dist\OrionAgent\`:

```
dist\OrionAgent\
  OrionAgent.exe            C++ shell
  orion-supervisor.exe      Go supervisor
  WebView2Loader.dll      Microsoft loader (x64)
  workspace.txt           agent working directory (one line; edit to redirect)
  README.txt              end-user notes
  app\
    orion_ui.html   rendered workbench (with native bridge)
    assets\               logo, fonts, three.min.js
    tools\server.py       agent backend
```

Requirements: Windows 10/11 with the **Edge WebView2 Runtime** (preinstalled),
**Python 3.10+** on PATH (or `ORION_PYTHON`), and the Hermes model proxy on
`127.0.0.1:8645` for model calls. Build-time only: LLVM-MinGW `g++`, Node (npx).

## Run

Double-click `dist\OrionAgent\OrionAgent.exe`, or `start_orion_desktop.cmd` from the
project root. The web version still works unchanged: `python tools/server.py`.

## Runtime behavior

- **Startup:** the shell shows an animated splash (drawing the ribbon N), starts
  the supervisor in a **Job Object** (`KILL_ON_JOB_CLOSE`), and navigates to the
  backend once `/api/health` is green. If the app URL arrives while the splash
  navigation is still in flight, it is retried on `NavigationCompleted`.
- **Close = residency:** the X button hides to the tray so scheduled tasks keep
  running; tray → *Quit* exits. The Job Object guarantees the supervisor, the
  Python backend and every child die with the app — no orphan processes.
- **Watchdog:** if the backend crashes, the supervisor restarts it with backoff
  on the same port and re-reports `READY`; the shell re-navigates automatically.
- **Window:** borderless with 8px resize borders, work-area-correct maximize,
  PerMonitorV2 DPI, Win11 rounded corners + dark frame, bounds persisted in
  `%LOCALAPPDATA%\OrionAgent\window.txt`. Titlebar drag/maximize/restore use
  Chromium draggable regions (`-webkit-app-region`) driven by `native.ts`.
- **Native bridge:** `window.chrome.webview.postMessage` ↔ C++ handles window
  commands, taskbar title, taskbar flash + tray balloon on finished turns while
  hidden, external links (opened in the default browser), and backend restart.
- **Keys:** F5 / Ctrl+R reload, F12 DevTools. A loopback CDP channel on port 9222
  is enabled for diagnostics (`tools/native/verify_desktop.mjs`,
  `verify_turn.mjs`, `verify_tray.mjs`).
- **Desktop-only API:** `POST /api/shutdown` (guarded by `ORION_DESKTOP=1`) lets the
  supervisor stop the backend gracefully; `ORION_WORKSPACE` redirects the agent's
  sandbox while static UI serving stays rooted at the app directory.

## Maintainer notes (WebView2 + MinGW)

Two toolchain/hosting traps cost real debugging time; both are fixed in
`orion_shell.cpp` and must be preserved:

1. **IIDs:** MinGW's `MIDL_INTERFACE` drops GUIDs and `__uuidof` is macro-emulated
   via `__mingw_uuidof<T>()`. Every interface used in `QueryInterface` needs an
   explicit `__CRT_UUID_DECL(...)` with the GUID from `WebView2.h`.
2. **Borrowed references:** WebView2 callback out-params (and `get_CoreWebView2`)
   are *borrowed* — the host must `AddRef()` before storing them. Attaching them
   without `AddRef` leaves dangling pointers: the browser process then exits
   cleanly (code 0) seconds after startup and the host AVs in `put_Bounds`.
   Also call `put_IsVisible(TRUE)` on the controller explicitly.

`tools/native/sdk/` holds the vendored WebView2 SDK headers/loader; the build
script re-downloads it if absent.
