# Antigravity desktop UX: what was observed

Recorded before the Nix Agent frontend changes. Sources: the installed Antigravity app
(Electron shell, app version from its `version` file 44.9.1 is the Electron version),
read through screenshots and the accessibility tree, plus
[antigravity.google/docs/features](https://antigravity.google/docs/features/) and
[antigravity.google/docs/models](https://antigravity.google/docs/models/).

## Layout
- Three columns on a dark shell: sidebar (~250px), a rounded conversation card, a rounded side panel.
- The title bar is part of the UI: app menu, sidebar toggle, back, forward, search on the left;
  breadcrumb (project / title) in the middle; more, Open IDE, Overview, panel tabs, window buttons on the right.

## Sidebar
- "New Conversation" (outlined), Automations, Plugins; then Projects with their conversations, then Conversations; Settings pinned at the bottom.
- A conversation row shows title and age. On hover the age gives way to Archive and More.
- A project row shows Project options and "New Conversation in Project" on hover. The Projects header has Create and Customize Sidebar.
- The open conversation has a filled, hairline-bordered row.

## Conversation
- Centred column. User messages are bordered bubbles; agent replies are plain text.
- "Worked for 1m" collapses the thinking and tool steps.
- Response actions row: copy, fork, good, bad, relative time.
- Older turns load on demand. Tables have their own expand and options controls.

## Composer
- Rounded glass box, placeholder "Ask anything, @ to mention, / for actions".
- Bottom left: + and the model chip (icon, name, muted thinking level, chevron).
- Bottom right: permission preset, mic, and a round voice/send button.
- Seasonal effect: snow resting on the box and drifting around it.

## Model picker
- Opens above the model chip, left aligned with it, about 340px wide, 14-16px corner radius.
- Header "Model" with a refresh button.
- One compact row per model: vendor icon, name, muted current thinking level, optional "New" pill with an info glyph.
- Right edge: a tick on the selected model, a chevron on the others. The chevron opens that model's thinking levels (Low, Medium, High, Extra).
- Orchestrator is its own row. In Nix Agent it can carry two chosen models: Lead (runs the chat) and Partner (runs subagents and swarm workers).
- Below a divider: "View Usage"; below another: the plan name with an upgrade button.

## Panels
- Side panel is tabbed (files, review, terminal, browser), with +, maximize and hide.
- The file viewer has path breadcrumbs and a small toolbar.

## Motion
Only what is visible in stills (the snow) and documented behaviour could be observed; the docs
describe no animation timings. The timings used in Nix Agent are this project's own choice:
120-240ms ease-out, menus scaling from their anchor, content fading up, collapsibles sliding.

## Deliberately not copied
Google's logo, the Gemini sparkle and Claude marks, the Antigravity name, and the plan upsell footer.
Nix Agent keeps its own name, logo and neutral vendor dots.

## Measured from a running task (30 December 2026)

One real task, recorded at 15 frames a second in a 2560x1395 window. Sizes are converted to CSS pixels at
14px text (screen pixels / 1.519). The recording is kept outside the repo, in `D:\AI projects\nix-parity-test\recordings`.

| What | Value |
|---|---|
| Canvas background | `#050507` |
| Reply text / headings | `#eaebf1` / `#ffffff` |
| Steps, thoughts, folded lines | `#a8a9b2` |
| Card border (task list, artifact, files) | 1px `#202022`, radius 12, no fill |
| Reply column | 664 wide in Nix (704 with its padding), same as the message box |
| Task row pitch | 28 |
| Step pitch | 33.6 (21 line + 12 gap) |
| Step indent under its heading | 12, thoughts inside a group 12 more |
| Light on the live line | 1.85s cycle: 0.8s across, about 1s of rest, 150px band |

Order and behaviour of a reply:

1. A thought is its own line: "Thinking for 2s", open, words fading in; then "Thought for 7s", closed.
2. Steps sit in a group. Its heading is the current activity with a timer. The last line of the group is the live one, and only it has the moving light.
3. The task list is one card that is always directly above the group in progress, so it moves down as the reply grows.
4. A finished group folds to "Explored, ran command" or "Edited files".
5. Subagents: "Started 2 subagents", then "Waiting for subagent", then "Message from ..." for each.
6. When the reply settles, everything before the final answer folds into "Worked for 1m" with a ring and "2/7 steps".
7. Then the artifact card, "6 files changed +342 -0" with Review, "1 task running" while a background task lives, and the copy row.

Nix parts: `Frontend/js/turn.js` (reply), the last section of `Frontend/css/parity.css` (values above),
`Frontend/js/icons.js` (outline icons and file marks, drawn for Nix), `Frontend/js/panel.js` (resting Overview),
`Frontend/js/composer.js` (start screen pickers).

## Mentions, commands and projects (30 December 2026)

- `@` opens a menu as wide as the message box, resting above it: Browse (Rules, Conversation), Plugins, Files. Icon, bold name, grey description, match in blue, first row chosen. `/` is one flat list of commands and skills.
- Create Project: folder-plus button in the Projects header, then a dialog with This Computer / Remote, "Select Folder(s)", Add Folder (the system folder window) and Skip. The folder's name becomes the project's name.
- A finished file row is the file: a click opens it in the side panel, which shows line numbers and the folder path. Rows for commands and searches open in place.

In Nix: `Frontend/js/mentions.js` and `tools/mentions.py` (`\\` works like `/`); `Frontend/js/sidebar.js` and
`tools/project_folder.py` (one folder per project; Remote is shown but says it is not supported); `detail()` in
`Frontend/js/turn.js` (results in plain form, never the raw call). A project's folder is the workspace of its chats.
Only a folder chosen in the system window can become a project.

## Projects, pairs, swarm and local models (30 December 2026)
- **Create Project:** the folder is the first choice; the system folder window opens, the name is filled in from it, and only a folder picked there is accepted.
- **Orchestrator:** a Lead (plans and checks) and a Partner (does the parts). Antigravity models can only be the Partner. One local model is loaded at a time, so two different local models are not paired.
- **Swarm:** up to 8 workers, some waiting for others (`after`). A worker that writes passes the chat's own rules, its approval card names it, and two workers cannot write the same file. The pane reads each worker's `status` and `activity`.
- **Local models:** `agent/local_runtime.py` finds or installs llama.cpp, picks builds that fit the PC (never 1- or 2-bit) and checks downloads. A local model runs in the same agent loop with the same approvals. The model server ends with Nix, and a leftover one is cleared before a new start, because Windows lets two share a port.
- Only Nix's own tools are offered to the model: the user's personal Claude tools cost about 50,000 tokens on every request.
