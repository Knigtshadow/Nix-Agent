# Next feature: reel quality loop

**Status (2026-12-30):** built and unit-tested, not yet run on a real reel. `tools/reel_check.py` (sheet and flags),
review and revision rounds in `tools/task_board.py` (`AUTO_ROUNDS = 2`), lessons appended, and the "Send back" box on
the Tasks page. Still open: the real-reel run and the "Other improvements" list below.

**Why:** the test reel needed three versions, and every problem was found by someone looking at frames by hand
(stray shapes, an empty frame, small type, overlapping text at cuts). Orion should find these itself.

## What it does
1. After the build phase, Orion cuts a contact sheet from `final.mp4`: regular frames plus several around each cut.
2. A plain script flags what a script can judge: near-empty frames, missing file, wrong size or length.
3. A reviewer agent on a cheap model reads the sheet with a fixed checklist (overlapping text, small type, weak
   hierarchy, off-template colors) and returns timestamped problems.
4. Problems become a revision task, rendered to a new file. At most two rounds, then it is handed to you.
5. The Tasks page shows template, final and the reviewer's notes; you can add your own note and send it back.
6. Each confirmed problem is appended to the lessons file.

## Build order
- `tools/reel_check.py`: `sheet(video, out, cuts)`, `flags(video) -> list[str]`, with tests on synthetic clips.
- `TaskBoard`: after phase 3, queue the review task; its problems queue one revision task (limit 2).
- Tasks page: notes box and "Send back".

## Other improvements, in order of value
1. **One approval for After Effects per chat** (18 prompts in the first 86 seconds today); delete, new project and
   script execution still ask.
2. **Run one real reel through the three phases.** Never done yet, so the flow is only unit-tested.
3. **Sound:** a folder of your music and effects that the build phase places on the storyboard cues.
4. **Usage per task** on the Tasks page, so token cost is visible.
5. **Commit the work.** A large amount of it exists only as uncommitted files.
