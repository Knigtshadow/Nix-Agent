# Orion Studio Agent Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Steps use checkboxes.

**Goal:** Orion becomes a creative production agent (motion graphics, 3D, cinematic film, code, web) that understands a short prompt, runs it as a task with tools, skills and plugins, learns from it, and shows what it is doing.

**Architecture:** One classifier decides the kind of work for every message. That kind drives three things: the glass task card in the UI, the Gemini app mode (Task or Chat), and the brain notes given to the model. The models stay replaceable; the craft knowledge lives in `.orion/brain/`.

**Tech Stack:** Python stdlib server, no-build frontend (CSS 3D, inline SVG), UI Automation for the Gemini app.

## Global Constraints
- Keep all uncommitted work; commit only when asked.
- Orion's own code and icons. No Google source, logos or assets copied into the repo.
- Test on the spare server (8095). Restarting the user's app (8082) needs their yes.
- Never answer a permission prompt inside Gemini; show the window so the user can.

## Review Focus
- A greeting or question must not start a Gemini Task.
- A killed Gemini worker must never leave the window see-through.
- Arabic and mixed-language prompts classify like English ones.
- A missing or empty brain folder must not stop a chat.
- "Stop" in Orion stops Gemini too.

## Tasks

### 1. Gemini app in the background
- [x] Driver: send, stream, stop, model and thinking level.
- [ ] Keep focus with the user; restore the window on every exit path.
- [ ] Task mode for work, Chat mode for research and questions.

### 2. Kind of work (`tools/task_kind.py`)
- [ ] `classify(prompt) -> {"kind", "label", "title", "gemini": "task"|"chat"}` for code, web, video, motion, three_d, image, design, files, research, chat; with tests.
- [ ] Server emits `task_kind` after `start` for every engine.

### 3. Task cards (`Frontend/js/taskcard.js`, `css/taskcard.css`)
- [ ] Glass slab rising from behind the composer: 3D tilt, per-kind glow colour and icon, label and task title; settles on done, fades after.
- [ ] Respects reduced motion.

### 4. Brain (`.orion/brain/`, `tools/brain.py`)
- [ ] Notes: how to read a request, motion graphics, 3D, cinematography, film pipeline, web and code.
- [ ] `lessons/` that the agent appends to with `brain_learn`; `brain_search` reads all of it.
- [ ] The notes for the current kind are added to the system prompt and to Gemini tasks.

### 5. Tools, skills, plugins
- [ ] Live check of file, command, skill, memory, plan and video tools.
- [ ] Register swarm as a plugin; Plugins page grouped like the desktop app (Installed / Marketplace; plugins, skills, MCP servers, hooks).

### 6. Verify
- [ ] Unit tests, existing suites, browser check of cards and a Gemini task.
