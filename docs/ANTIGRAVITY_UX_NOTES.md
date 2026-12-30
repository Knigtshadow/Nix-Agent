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
- Orchestrator is its own row.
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
