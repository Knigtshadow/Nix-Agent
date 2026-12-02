# Nix Agent — Workbench UI

A complete, self-contained front end for the Nix Agent workbench. It is the full
workbench interface split into separate source files: no framework, no remote
scripts, no CDN assets and no external stylesheet. The only third-party runtime
asset is the bundled 3D library in `assets/vendor/`.

## Files

| File | Origin / purpose |
| --- | --- |
| `index.html` | Full application shell: sidebar, title bar, home, conversation, settings, automations, customizations, workspace panel, boot overlay, toast and modal roots. |
| `styles.css` | Complete design system: tokens, dark/light schemes, layout, every component, all keyframes and responsive rules. |
| `platform.css` | Design tokens and motion primitives lifted from the renderer front end: theme palettes, easing curves, chart colors and real keyframes. |
| `platform.js` | Binds the extracted motion primitives to live UI elements. |
| `tabs.js` | Multi-tab chrome: open/close/switch conversation tabs and the new-tab button. |
| `composer.css` | Chat composer surface rebuilt from the captured renderer markup: two-layer card, exact control geometry and icon set. |
| `popover.css` | Compact scale for the model, model-effort and usage menus. |
| `bootstrap.js` | Runtime configuration: product name, version, CSRF token and environment flags. |
| `app.js` | The full chat UI and orchestration: state, backend client, SSE streaming, tool calls, approvals, questions, history rendering, sidebar, composer, 3D animation hooks and all event wiring. |
| `extras.js` | Additional workbench behaviors layered on the main application. |
| `theme.js` | Backdrop theme manager: default workspace, waveform and starfield canvases with persistence. |
| `components.js` | Extended UI modules: live checklist, activity timeline, action bars, settings views, customizations, automations and account state. |
| `assets/` | Nix logos, workspace fonts and the bundled 3D library. |

The chat orchestration in `app.js` and the module layer in `components.js` are the
complete implementations used by the workbench — not a reduced mock. All backend
calls are same-origin `/api/...` requests handled by `tools/server.py`.

## Features

- **Workspace shell** — collapsible sidebar, project and conversation lists,
  search, title bar, resizable right-hand overview panel.
- **Home** — animated mark, greeting, quick actions, composer with model and
  permission controls.
- **Conversation** — streamed markdown, thinking blocks, collapsible activity
  rows with file diffs, sticky live checklist driven by plan updates, approval
  and question cards, action bar, stop control and stream recovery.
- **Composer** — Enter to send, Shift+Enter for newline, model picker,
  permission preset, attach and voice hooks, send/stop morph.
- **Turbo permission** — selecting Turbo auto-approves gated tools for that
  chat session (shown as an "Auto-approved" line); Review/Default still prompt.
- **Settings** — General, Providers & Bridge, MCP Servers, Memory Bank,
  LoopAgent & Verification, Customizations and Automations views.
- **Automations & customizations** — scheduled task management and durable
  workspace rules, skills and agent definitions.
- **Overview panel** — review, files, terminal, plugins, subagents, background
  tasks, modified files and memory sections.
- **Backdrops** — Default clean workspace, animated waveform, cosmic starfield;
  persisted in `localStorage`.
- **3D animation** — interactive particle scenes driven by agent activity,
  with toggles in Settings.

## Integration

The workbench server serves this folder directly:

- `/` serves `New UI/index.html` directly; its CSS/JS files are also aliased at the root.
- `/newui/<file>` resolves to `<project>/New UI/<file>`.

No changes are needed when the folder is served from another root: keep all
files together and open `index.html` from any static server.

## Optional URL parameters

- `?noboot=1` — skip the opening animation.
- `?theme=waveform|cosmic|default` — force a backdrop for the session.
- `?conv=<id>` — open a conversation directly.
- `?intro=1` — replay the opening animation.

## Browser support

Modern Chromium/Firefox/Safari. Uses CSS custom properties, `fetch` streaming,
`AbortController`, `URLSearchParams`, canvas 2D and WebGL. Honors
`prefers-reduced-motion`.
