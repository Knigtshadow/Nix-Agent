# Model training: audited gaps

Audit of the Gemini plan (Neon chat) against what is on disk. Gemini could not read the D: drive, so each finding below was checked by me in the project folders.

## What is already on disk

- `.orion/brain/coder/`: `manifest.json` (sha256 of `reader.onnx`, `reader_tokens.json`, `model.npz`), seven heads (job, kind, stack, pattern, risk, verify, tool), `briefs_test.json` and `code_gate.npz`.
- `.orion/brain/motion/`: craft lessons (`craft.json`), concepts, briefs sets a to g plus two test sets, and area and kind lists.
- `data/coder_brain/learned.jsonl`: one line, no records yet.
- `data/motion_brain/`: `directions.json`, `meanings.npz`.

## Gaps filled

### 1. Orion Coder baseline (missing)
- No measured baseline exists. `learned.jsonl` holds no records.
- Fill: use `.orion/brain/coder/briefs_test.json` as the fixed Coder regression set. Baseline = majority-label guess per head, measured once and written to `manifest.json`.
- Done when the baseline is recorded and the first Coder checkpoint beats it on that set.

### 2. Record schema (partly missing)
- Coder heads are defined, but no record fields tie them to the target.
- Fill: every record gets `requirement`, `reason`, `target` (with `stated_before_planning`), `visual_evidence`, `applied_rules`, `decision` (one value per head), `outcome`, `correction_reason`.
- Motion uses the same fields, with `material_target` and `light_target` for its two heads.

### 3. Checkpoint versioning (partly covered)
- `manifest.json` already stores sha256 per artifact.
- Fill: add `version`, `parent_sha256`, `train_date`, `train_records`, and `eval_score` per checkpoint, so each checkpoint can be traced to its parent and its score.

### 4. Stop and rollback rules (missing)
- Fill: keep a checkpoint only if it beats the current one on the regression set (McNemar's test, p below 0.05, for binary heads; plain accuracy for multi-class heads).
- Roll back to the parent if a later checkpoint loses more than 2 briefs on the regression set.
- Stop training when two consecutive checkpoints each gain fewer than 1 brief.

### 5. Compute budget (missing)
- Nothing in the repo records training time or cost.
- Fill: log wall-clock seconds and records per run in the manifest. Set the budget only after the first three runs are measured.

### 6. Consent and privacy (missing)
- Fill: all training data comes from the user's own briefs and corrections, and stays in the project folders. Records are not sent outside the project. Each record keeps its source (chat, brief file, or correction) so it can be deleted on request.

## Corrections to the Gemini plan

- **Timing:** Gemini says to start checkpoints in Week 3. The baseline and schema above must come first, so Week 3 holds only if the Coder baseline is measured in Weeks 1 and 2.
- **Evaluation set:** Gemini's fixed 71-brief set is the Alpha set. Coder needs its own set (`briefs_test.json`), so the two are evaluated separately.

## Gemini's Coder baseline protocol (saved from its reply)

1. **Lock the eval set.** Hash `briefs_test.json` (SHA-256) and log the current Coder checkpoint ID. Never train on or edit these briefs.
2. **Deterministic pass** (`temp=0`). Run all 7 heads (job, kind, stack, pattern, risk, verify, tool) on every brief. Score per-head accuracy (exact match, or F1 for label heads). Schema or rubric pass for `verify` and `tool`. Joint pass only if all 7 heads pass.
3. **Sampling pass** (`temp=0.7`, N=8). Compute pass@1 and pass@8, sandbox test pass rate, lint and schema pass rate, and median latency.
4. **Freeze the baseline.** Save outputs to `data/coder_brain/baseline_eval.json` before writing the first record to `data/coder_brain/learned.jsonl`.

## McNemar test for paired checkpoints (saved from its reply)

*Step 1 (pairing the outcomes per brief) was not captured in the reply I read; add it from the full reply.*

2. **Count discordants.** Tally `b` = baseline right and candidate wrong, and `c` = baseline wrong and candidate right. Ignore ties (both right or both wrong).
3. **Compute the p-value.**
   - If `b + c < 25`: use the exact two-sided binomial test on `b ~ Binomial(b + c, 0.5)`.
   - If `b + c >= 25`: use the continuity-corrected chi-square, `χ² = (|b − c| − 1)² / (b + c)`, with 1 degree of freedom.
4. **Apply the gate.** Promote only if `b > c` and `p < 0.05`, and regressions `c <= 2`, with zero critical rule-conflict regressions.

## Record example (partial)

Gemini's 20-line example is for the `verify` head. The fields I could read:

- `record_id`: `coder_000001`
- `model_track`: `coder`
- `head`: `verify`
- `requirement`: "Add retry backoff to API client"
- `reason`: "Prevent cascading 429 failures"
- `target`: "pytest unit test for 3 retries + jitter"
- `stated_before_planning`: true
- `target_locked_at`: "2027-01-01T13:40:00Z"

*The remaining fields of the example were not captured. Take them from the full reply.*

## Applied on 2027-01-01 (from Gemini's folder review, checked against the data)

Full review: `.orion/brain/GEMINI_REVIEW.md`. Originals of the edited files: `backups/coder-brain-2027-01-01/`.

- **Correction:** the earlier "Coder baseline is missing" was incomplete. A 12-brief test file existed, but it is near 100% and too small to judge anything. The real measure is the 108 held-out briefs.
- **Labels fixed:** 70 `verify` labels that did not fit the stack or a read-only review, 10 general security audits labelled `zero_trust_weights`, 4 high-impact tasks labelled low risk. `briefs_test.json` was not touched.
- **Gate:** `python tools/brain_gate.py save` then `compare`. It counts a brief as won or lost by how many heads are right, uses the exact two-sided sign test, and refuses a model with any significantly worse head. Gemini's "at most 2 regressions" limit is not used: over 108 briefs it would reject large real gains.
- **Baseline on corrected labels (old models):** all heads right together 30.6%; job .815, kind .676, stack .636, pattern .769, risk .759, verify .685, tool .750.
- **Light model retrain:** 12 wins, 7 losses, p = 0.36; verify .741. Not a proven gain.
- **Temperature passes, pass@8:** not applied. These are classifiers, not text generators.
- **Not done yet from the review:** removing paraphrase clones, more examples for rare classes and non-code negatives, calibration, Motion leakage and label fixes. Orion Alpha was not changed.
- **Deep reader retrain:** two runs on the corrected labels (8 and 16 rounds). Both were better on most heads and both were refused for `verify` (0.694 and 0.713 against 0.741), so the old deep reader stays. No more runs against the same held-out briefs: repeating until one passes would fit the model to the test.
- **Next:** check the `verify` labels by hand (the likely place to look, not yet confirmed as the cause) and add new examples before training again.

## Round 2 (verify labels and clarifying questions)

- 44 requests with no stack named but a Python check expected now say `build_and_smoke`; 65 new examples added. Backups: `backups/coder-brain-2027-01-01/`.
- Against the original models on the corrected labels: light retrain 22 wins, 10 losses, p = 0.0501. Not under 0.05, so not promoted by the gate; it is the installed light model. Part of the verify change (.620 to .750) comes from the label rule itself, which the old model never learned.
- Deep reader: third retrain also refused (verify .731 against .759). The old one stays.
- Motion advice now names up to two questions for a vague request and states the defaults it assumes (`tools/brief_questions.py`, 5 tests; 31 Motion tests pass). The defaults are my choice and are still to be checked against the Deep Research report.

## Video research applied (2027-01-01)

Report: `docs/research_motion_video_agent.md` (Gemini Deep Research, saved as copied; its outside claims are not checked).

Applied:
- `tools/motion_check.py`: rejects more than 3 flashes in any second (WCAG 2.3.1, general flashes only, not red).
- `tools/brief_questions.py`: asks for the exact offer when a request names a sale or price with no figure, and tells the agent never to invent prices, figures, names or claims.

Already covered before: Blender 5.x API differences, loudness, clipping, phone safe zones, text contrast, reading time.

Checked: 39 tests pass; a generated strobe is flagged; 8 real videos in the project are not.

Not done, largest first:
- Arabic and Arabizi intent classifier with calibrated ask-or-assume (needs 4,000+ labelled requests).
- (done) Frame review loop: see below.
- Free the local model's GPU memory before a Blender render.
- Subtitle characters-per-second limits; red flash check; web reference capture.

### Frame review loop (2027-01-01)

`python tools/frame_review.py video.mp4`: measured checks plus the local vision model (Qwen3.5 9B) on 8 frames, 3 rounds at most, keeps the best version. Omni compositions and task-board reels already had their own review.

Tried on generated clips: overlapping text and a cut word caught, same result twice; a clean frame and joined Arabic raised no text fault. A first version that asked about a whole contact sheet invented faults and missed the overlap, so it asks four yes/no questions per frame.

Limits: unjoined Arabic gets flagged but the quoted words are unreliable; a fault shorter than the gap between the 8 frames can be missed; not tried on real footage or a Blender render, and not run through the app's agent.
