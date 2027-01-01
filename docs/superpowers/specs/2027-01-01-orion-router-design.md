# Orion Router: design

Date: 2027-01-01. Status: waiting for approval. Nothing here is built.

## Intent

Orion's own models coordinate; the models in the picker do the work at two levels, moderate and advanced. Orion Alpha
(video and design) and Orion Coder (code) read each request. Ordinary code turns their labels into a level, a model and
a check. Strong models are then used only where they are needed.

## Goals

- A picker entry, **Orion Router**, where the user chooses a Moderate and an Advanced model.
- Each turn shows one line: the level, the model and why. For example: `Advanced · Gemini · high risk`.
- A failed check moves the turn up to Advanced once. If that fails too, Orion says what failed and stops.
- A record of every decision and its outcome, to train from later.

## Not goals

- No training of a generative planner.
- No per-step switching inside one turn. One turn has one lead model.
- No change to a model the user picked by hand: the router runs only when Orion Router is picked.
- No new paid providers.

## Approaches

| Approach | Trade-off | Decision |
|---|---|---|
| Router in code | Small, offline, testable; plans come from Alpha and Coder's templates | **Picked by the user** |
| Train a generative Orion brain | Writes real plans; needs data and GPU training | Not now |
| Router, then train from its logs | Router first, training later | The log keeps this open |

Where the router plugs in:

| Hook | Trade-off | Decision |
|---|---|---|
| A new picker entry beside Orchestrator | Opt-in, reuses its two-model picker and its run path | **My call** |
| Silently on every chat | Changes what the user's chosen model means | Rejected |
| Inside the model bridge, per request | Could switch mid-turn, but cannot see the turn's checks | Rejected |

## Parts

**1. `tools/orion_router.py` (new, no server imports).**
`decide(message, files) -> {level, reasons, brains}`, deterministic, built on `unified_brain_router.route`.

Advanced when any of these holds, otherwise Moderate:

| Rule | Source |
|---|---|
| Risk is high | Coder `risk` |
| A coding request with job or risk below 45% confidence | Coder |
| A new moving video | Alpha `job = create`, not a still |
| Both code and video | the existing route |
| 3 or more attached files | the request |

A follow-up in the same chat never goes below that chat's last level. If a brain cannot be read, the level is Advanced
and the reason says so.

**2. Picking the model.** Level Moderate: Moderate model leads. Level Advanced: Advanced model leads and the Moderate model
runs the subagents. The choices are the models Orchestrator offers today (free, local, Gemini); Antigravity models can
only be asked for advice. Both default to Automatic (today's free model).

**3. Checking and moving up.** A turn has failed when the run ends in an error, the loop guard stops it, the video finish
check still refuses after its limit, or the last `verify_change` or test command failed. A failed Moderate turn is run
once more on Advanced, in the same session, told what failed. Stop by the user, or a question to the user, is not a
failure.

**4. Log.** `data/router/log.jsonl`: time, message, level, reasons, model, outcome, moved up. Kept on this PC. A message
that holds a secret (`coder_brain.holds_secret`) is logged without its text.

**5. Server and picker.** `orion-router` is handled in `tools/server.py` next to `orion-orchestrator`, and
`Frontend/js/modelpicker.js` shows the two choices as Moderate and Advanced.

## Done when

- `decide` is tested for each rule above, in English and Arabic.
- On the 108 held-out coding requests, the share sent to Advanced is reported. Above half means the rules are too eager,
  and they are tuned before release.
- Every held-out request labelled high risk goes to Advanced, and the miss count is reported.
- A forced failure moves up exactly once.
- Tried in the running app: pick Orion Router, send a small and a hard request, see the line for each.

## After this, as a separate design

Improving the two brains: remove near-duplicate training rows, fix the leaked and wrong labels, add Arabic and Arabizi
examples, build larger test sets from real requests, and add a trained difficulty label that can replace the rules
above. This uses the router's log.

## Left to the builder

Wording of the level line, log rotation, and the order of the parts in the code.

## As built (2027-01-01)

What differs from the design above, and why:

- **Seeing code.** The word router missed 64 of the 108 held-out coding requests, so `coder_brain.about_code` is asked too. 91 of 108 are now seen.
- **Danger has its own detector** (`tools/coder_danger.py`), because the Coder's risk label never said "high" for the held-out high-risk requests.
  It reads the Coder's own embedding and leaves the Coder's seven labels untouched. The word list names the reason and is the fallback.
  A second writer (the free model, each row kept only when a blind second labelling agreed) wrote 183 exam rows and 196 lessons: `tools/coder_danger_exam.py`.

  | | Exam by the free model: danger caught | safe left alone | First 40 rows: danger caught | safe left alone |
  |---|---|---|---|---|
  | Word list alone | 21 of 84 | 88 of 99 | 8 of 20 | 16 of 20 |
  | First detector | 68 of 84 | 83 of 99 | 16 of 20 | 18 of 20 |
  | In use now | 80 of 84 | 90 of 99 | 20 of 20 | 17 of 20 |

  The exam and the new lessons come from the same free model in two different voices, so requests from real people may score lower.
- **Report:** 49 of 108 go to Advanced (45%, limit 50%), 0 of 7 high-risk missed, 14 low-risk sent up.
- **Events are always held** until the turn is judged, and `stopped` too: otherwise the chat would end before the retry.
- **The picker's Orion section** also shows Orion Alpha, Orion Coder and Orion Blender. They read a message and answer with their reading; they do no work.

Not seen live yet: a turn that really fails on Moderate and is run again on Advanced. It is covered by tests only.
