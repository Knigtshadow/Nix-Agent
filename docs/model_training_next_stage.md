# Orion model training: next stage (draft plan)

Scope: Orion Alpha (direction, visuals, rules) and Orion Coder (code). Draft for research in Gemini (Neon high).

## Baseline (from the blueprint, measured on 71 unseen briefs)

| Skill | First choice right | Within top two | Majority-guess baseline |
|---|---|---|---|
| Material (11 families) | 43 / 71 | 54 / 71 | 3 / 71 |
| Light (7 sets) | 40 / 71 | 55 / 71 | 10 / 71 |

The next stage must beat these numbers on a held-out set, not only on the training data.

## Core idea: target-first learning

Every training example is a decision record, not a bare input/output pair:

- **Requirement**: what the user asked for, in their words.
- **Reason**: why they want it (purpose, audience, constraint).
- **Target**: the measurable outcome the decision must serve.
- **Visual evidence**: reference images or a rendered frame, when relevant.
- **Applied rules**: which rule files apply (for example `.orion/rules/picture_to_3d.md`).
- **Decision**: the choice made (material, light, pace, code change).
- **Outcome**: accepted, corrected, or rejected, with the correction text.

A decision is good when it serves the target. The model learns the link from requirement and reason to target, and from target to decision.

## Stage 1: data capture (weeks 1-2)

1. Define the record schema above as JSON lines, one file per model: `data/training/alpha/` and `data/training/coder/`.
2. Log every accepted or corrected plan from Orion Alpha and every accepted or reverted code change from Orion Coder.
3. Add a short "why" field to each correction. Corrections without a reason are stored but weighted lower.
4. Keep raw chain-of-thought out of the dataset. Store structured reasoning: steps, rules checked, and the final judgement.

## Stage 2: human-in-the-loop reasoning (weeks 3-4)

"Human neural link thinking" is treated as structured human feedback, not brain data:

- Ask the user to state the target before the model plans (one line).
- After each output, the user rates target fit (1-5) and names the deciding factor.
- Disagreements become contrastive pairs: same requirement, two decisions, the one the user chose and why.

## Stage 3: visual and rule decisions (weeks 5-6)

- Pair each visual brief with its rule set, so the model learns when a rule overrides a visual guess.
- Extend `tools/alpha_look.py` from material and light to composition and pace, using the same held-out split.
- Rule conflicts are logged as their own category. The model must say which rule it chose and why.

## Stage 4: correlation across the target (weeks 7-8)

- Link each decision to its downstream result: render quality checks (`studio_look`, `studio_watch`) and code test results.
- Train a small scorer that ranks candidate decisions by predicted target fit.
- Orion Coder: target = passing tests plus the requirement. Orion Alpha: target = the user's accepted direction.

## Evaluation (applies to every stage)

- Hold out 20 percent of records by time, not at random, so the evaluation reflects new work.
- Report first-choice and top-two accuracy for each skill, against the baseline table above.
- A stage passes only if it beats the previous stage on the held-out set and does not regress on the others.
- Keep a fixed regression set of 71 briefs so numbers stay comparable.

## Risks and limits

- Small datasets overfit. Start with fewer, better-labelled records.
- Human ratings drift. Re-rate a sample of 10 percent each week.
- Do not train on private user data beyond the project folder.

## Open questions for the user

1. Which target metric matters most for Alpha: material and light accuracy, or user acceptance?
2. Should Coder's target be tests only, or tests plus a human review score?
3. How many records per week can you realistically label?
