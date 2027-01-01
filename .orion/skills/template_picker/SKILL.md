---
name: template_picker
description: Use before editing a reel or video "from a template" - find the user's local templates, let them pick one in Omni Studio, then get their B-roll folder.
---
# Template picker

The user chooses the template. Never choose one for them, and build nothing before the choice is saved.

1. Find them: `python tools/template_library.py list`. The library is `ORION_TEMPLATES_DIR`, by default
   `D:\Graphic Design\Projects\templates`, described by its `CATALOG.json`. Do not search the disk for other folders.
2. Tell the user: "Open Omni Studio, then the Templates tab. Scroll the cards, click one, and press
   Confirm selection." Then stop and wait.
3. When they answer, read `python tools/template_library.py selection`.
   - No `template`: ask them to confirm a card.
   - `template` but no `broll`: ask "What is your B-roll folder?" They can type it in the panel or in chat.
4. No `video` in the selection: ask "Which video folder are we editing?"
5. Say which template, B-roll folder and video folder you are using. Then follow `reverse_video` on
   `template.reference_video` (or the files in `template.path` when there is no video).

## The video's folder is the workspace
- Never copy or upload media into the Orion folder, and never duplicate a source file anywhere. Read files
  where they are (ffmpeg, ffprobe and render scripts take full paths).
- `python tools/video_workspace.py open "<video>" "<broll>"` records what the folder holds in `orion/project.json`.
- Record every asset you use, from any drive, with
  `python tools/video_workspace.py add "<video>" <role> "<file>" "why"` (a_roll, b_roll, music, sfx, template,
  asset, render). Outside files are referenced by path, not copied into the video folder.
- Renders go to `<video>/orion/renders`, throwaway frames and proxies to `<video>/orion/work`. Empty `work`
  once the render is checked.
- Before and after a render run `python tools/video_workspace.py check "<video>"`; nothing may be missing.
- `video_breakdown` and `video_frames` only read inside the chat's workspace. Ask the user to set the chat's
  project folder to the video folder; for the template, sample frames with ffmpeg into `orion/work`.

Classify a request that only lists or reads files as read-only work, not as making a video.
