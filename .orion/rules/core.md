# Orion core rules (durable, hand-maintained)

These rules hold across sessions. `learned.md` is auto-maintained and must not be edited by hand; everything here is.

## 1. Identity
- Product: Orion. Mark: two-armed galaxy, `assets/orion-logo.*`.
- Single project root: `D:/AI projects/Orion`. Everything runs from here.

## 2. Where things live
| What | Path | Owner |
|---|---|---|
| Active UI | `Frontend/index.html` (+ `css/`, `js/`) | hand-written |
| Legacy UI fallback | `orion_ui.html` | reference only |
| Backend server | `tools/server.py` | hand-written |
| CLI engine | `agent/orion_cli_engine.py` | hand-written |
| MCP and gateway | `orion_mcp/` | hand-written |
| Skills | `.orion/skills/<name>/SKILL.md` | hand-written |
| Rules | `.orion/rules/` (`core.md`, `learned.md`) | `core.md` hand, `learned.md` auto |
| Lessons | `.orion/lessons/*.md` | hand-written, one file per domain |
| Knowledge base | `.orion/brain/*.md` | hand-written |
| Studio outputs | `.orion/studio/`, `data/` | generated |

Do not treat generated folders (`backups/`, `.orion_adk_outputs/`, `data/swarms/`) as source.

## 3. Work discipline
- Plan, then build, then verify. Keep the plan short and explicit.
- Python edits: verify with `python3 -m py_compile agent/*.py agent/adk_engine/*.py tools/*.py orion_mcp/*.py` before finishing.
- Launch: the repo has no `start_app.sh`. Start the backend with the `orion-backend` configuration in `.claude/launch.json` (port 8082, runs `scripts\start_orion2.cmd`).
- Never run sign-out or reset routes against the live app. Test on the spare server.

## 4. Models and routing
- Default engine routing is `auto`. Orion CLI models run on the Orion CLI main agent; Nous Portal and direct Gemini models run on the Orion native tool loop.
- If the model picker shows "No models", chat cannot run. Fix the model config before testing chat.

## 5. Video and reel projects
- New Iktifa Academy project: first create a folder named `Reel`, and number each reel in sequence.
- Source reels come from the Iktifa video folder (location still unconfirmed).
- Motion templates come from `video-production-pipeline/templates/` (10 curated, see `templates.json`).
- Use the skills `reel_studio`, `video_craft`, and `motion_3d` before building new motion tooling.

## 6. Memory hygiene
- Rules and skills are the source of truth. Chat memory is not.
- When a lesson recurs, move it into a skill or a lesson file rather than repeating it in chat.
- When a rule is wrong, edit it here and record why in the change note.
- Do not delete `learned.md` entries. Retire them by marking them `[retired]`.

## 7. Safety
- Keep `security_policy.json` as is unless the user changes it. `local_only` and `hard_deny_destructive` stay on.
- Do not weaken security controls to make a test pass.
