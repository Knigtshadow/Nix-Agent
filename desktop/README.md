# Orion desktop app (Tauri)

A small Rust shell around the web frontend. All Orion windows share one server on
8082: the app attaches to it, or starts `tools/server.py` hidden when none is running.
That server keeps running after the window closes. `ORION_PORT` overrides the port and
`ORION_ROOT` the project folder. Needs Python on PATH and the Edge WebView2 runtime.

This is the main desktop app: `Orion.lnk` in the project root opens it. The
Electron shell stays as a fallback: `desktop/Orion.electron.exe` is the old launcher
(copy it over the root `Orion.exe` to go back). The launcher source is `launcher.cs`.

## Build

From this folder's `src-tauri`, with Rust (MSVC) installed:

    cargo build --release

The app is `src-tauri/target/release/OrionAgentDesktop.exe`.

## Compared with the Electron shell (`electron/main.js`)

Measured on the development PC with `scripts/measure_desktop_shell.mjs`, the server
already running, three runs each:

| | Tauri | Electron |
| --- | --- | --- |
| App / runtime size on disk | 3.2 MB (uses the system WebView2) | 358 MB (`node_modules/electron/dist`) |
| Private memory, all processes | 227-246 MB | 179-290 MB |
| Time to a loaded page | 0.8-2.6 s | 0.6-1.2 s |

Both render the UI with Chromium, so the interface itself is no faster or stronger.
Not ported from Electron: reloading the window when source files change.
