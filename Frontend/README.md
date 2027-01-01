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
| `js/beam.js` | The light on the message box: a neon line whose colour and movement follow the running activity, and call for you when a question waits. |
| `js/modelpicker.js` | Model rows, thinking-level flyout, the Orchestrator's Lead and Partner, and usage. |
| `js/localmodels.js`, `css/local.css` | Settings > Local Models: runtime, installed models, Hugging Face search and downloads. |
| `js/videostudio.js`, `css/videostudio.css` | Video studio: the window turns into an editor for video requests (or the film button). Timeline in `video/timeline.json`, shared with the agent; export uses FFmpeg (or records in the browser without it); captions use the local speech model. |
| `js/omni-engine.js`, `omni/effects.glsl` | Omni Studio's renderer (three.js) and its effects. |
| `js/omni-basic.js` | The same renderer without a graphics card (2D canvas and a small triangle painter). A new built-in effect needs a copy here too. |
| `../tools/blender/omni_scene.py`, `omni_parts.py`, `omni_shapes.py` | Blender side: product parts, reveals (cubes, blocks, scan, noise), exploded view, light waves, and live models with their own surfaces, hinges and exploded positions. |
| `../tools/omni_sound.py` | Scores a video from its own cuts and moves, with the user's sound folders (`.orion/studio/sound.json`). |
| `../tools/omni_swarm.py` | The Swarm button: one worker per shot on free or local models, scored before and after. |
| `js/omni-store.js` | Shared composition: the user's edits, the agents' actions played one effect and one keyframe at a time, the storyboard, undo, ideas. |
| `js/live.js`, `js/live-stream.js`, `js/live-worklet.js`, `css/live.css` | Orion Live: the voice card and its agent tools, streaming sound both ways, the microphone. Backend: `../tools/gemini_live.py`; `../tools/live_engine.py` with `live_parts.py` is Orion's own engine and `live_local.py` starts and stops it; `../tools/fake_live.py` stands in for Google in tests. |
| `js/omni.js`, `js/omni-live.js`, `css/omni.css` | Omni Studio's window, and the small live window above the chat while it is closed. |
| `js/imagestudio.js` | Image studio: layers on a canvas in `image/project.json`, shared with the agent; exports PNG. Styles in `css/videostudio.css`. |
| `js/turn.js` | One agent reply: thoughts, step groups, task list, subagents, answer, closing cards. |
| `js/chat.js` | Conversation view, SSE streaming, approvals and questions. |
| `js/composer.js` | Permission menu, attachments, `@` and `/` suggestions, voice. |
| `js/panel.js` | Overview, review, files, terminal and browser panel. |
| `js/pages.js` | Automations, plugins, settings, search and sign-in. |
| `js/main.js` | Routing, shortcuts and boot. |
| `js/connection.js` | Notices when the server stops answering, shows the reconnecting bar and picks up again. |
| `css/access.css` | Text direction, touch sizes, phone settings and screen-reader text. Loads last. |
| `bootstrap.js` | Native WebView2 bridge and title bar. |
| `swarm_board/`, `narrator_bootstrap.js`, `assets/` | Standalone extras and static assets. |

Scripts load in the order listed in `index.html` and share one `N` namespace.

## Shortcuts

`Ctrl+B` sidebar, `Ctrl+Alt+B` side panel, `Ctrl+K` search, `Ctrl+Shift+O` new conversation, `Ctrl+/` model picker, `Esc` stop or close.

## Notes

- All backend calls are same-origin `/api/...` requests.
- `/api/live-reload` watches top-level files only, so reload manually after editing `css/` or `js/`.
- The desktop shell lives in `desktop/` (Tauri). `docs/ANTIGRAVITY_UX_NOTES.md` records the UX reference.
