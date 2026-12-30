# Orion frontend (`Frontend/`)

The workbench UI served by `tools/server.py` at `/`. Plain HTML, CSS and JavaScript with no build step. Its layout and styling follow the Antigravity desktop app as a visual reference.

The previous frontend is kept locally in `archive/NABackup1/` (gitignored).

## Files

| File | Purpose |
| --- | --- |
| `index.html` | Application shell: sidebar, top bar, chat, composer, page view, side panel. |
| `css/theme.css` | Dark and light tokens. |
| `css/app.css` | Layout and components. |
| `css/picker.css` | Model picker popover and flyouts. |
| `css/motion.css` | Entrances, exits and control feedback. |
| `css/holiday-frost.css`, `js/holiday-frost.js` | Snow and frost on the composer. |
| `js/starfield.js` | Starfield backdrop (toggle in Settings). |
| `js/icons.js` | Icon set. |
| `js/core.js` | DOM helpers, API client, state, menus and dialogs. |
| `js/markdown.js` | Escape-first markdown renderer and code highlighter. |
| `js/sidebar.js` | Projects (Create Project: choose a folder or open a recent one) and conversations. |
| `js/mentions.js` | `@` plugins, files, rules and chats; `/` commands and skills. |
| `js/beam.js` | The light on the message box: colour, speed and ripples follow the running activity and the pointer. |
| `js/modelpicker.js` | Model rows, thinking-level flyout, the Orchestrator's Lead and Partner, and usage. |
| `js/localmodels.js`, `css/local.css` | Settings > Local Models: runtime, installed models, Hugging Face search and downloads. |
| `js/videostudio.js`, `css/videostudio.css` | Video studio: the window turns into an editor for video requests (or the film button). Timeline in `video/timeline.json`, shared with the agent; export uses FFmpeg (or records in the browser without it); captions use the local speech model. |
| `js/imagestudio.js` | Image studio: layers on a canvas in `image/project.json`, shared with the agent; exports PNG. Styles in `css/videostudio.css`. |
| `js/turn.js` | One agent reply: thoughts, step groups, task list, subagents, answer, closing cards. |
| `js/chat.js` | Conversation view, SSE streaming, approvals and questions. |
| `js/composer.js` | Permission menu, attachments, `@` and `/` suggestions, voice. |
| `js/panel.js` | Overview, review, files, terminal and browser panel. |
| `js/pages.js` | Automations, plugins, settings, search and sign-in. |
| `js/main.js` | Routing, shortcuts and boot. |
| `bootstrap.js` | Native WebView2 bridge and title bar. |
| `swarm_board/`, `narrator_bootstrap.js`, `assets/` | Standalone extras and static assets. |

Scripts load in the order listed in `index.html` and share one `N` namespace.

## Shortcuts

`Ctrl+B` sidebar, `Ctrl+Alt+B` side panel, `Ctrl+K` search, `Ctrl+Shift+O` new conversation, `Ctrl+/` model picker, `Esc` stop or close.

## Notes

- All backend calls are same-origin `/api/...` requests.
- `/api/live-reload` watches top-level files only, so reload manually after editing `css/` or `js/`.
- The desktop shell lives in `desktop/` (Tauri). `docs/ANTIGRAVITY_UX_NOTES.md` records the UX reference.
