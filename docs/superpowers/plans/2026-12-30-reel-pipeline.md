# Idea-to-reel pipeline: design and build plan

**Goal:** give Orion a script or a bare idea and get a high-end reel back, with little Claude usage.

**Approved design:** brief (web research when only an idea) → script → **your OK** → storyboard and template built
from scratch → **your OK** → build, compare with template, deliver. A model suggestion card that never switches by
itself. Saved lessons and an After Effects tool list that are reread on each job (notes, not model training).
MCP first; computer use only for plugin windows.

**Who does what:** Claude writes interfaces and tests, reviews, decides. Antigravity writes the new modules. Gemini
reviews and researches. Reports stay short; tests decide.

**Constraints:** no commits unless asked. Standard library plus cv2 (already installed). Never discard an open
After Effects project. No external media.

## Tasks

1. **Model suggestion** — `tools/recommend.py`, `tools/test_recommend.py` (Antigravity)
   `recommend(message: str, models: list[str], current: str) -> dict | None` returning `{kind, model, reason}`.
   Then route `POST /api/recommend` and `Frontend/js/recommend.js` glass card (Claude).
2. **Tool list and lessons** — `tools/ae_knowledge.py`, `tools/test_ae_knowledge.py` (Antigravity)
   `inventory(support_files: Path) -> str`, `knowledge(root: Path, support_files: Path | None, limit: int = 4000) -> str`.
   `studios.brief` appends it for reel jobs (Claude).
3. **Phases** — `TaskBoard.add_reel(idea, model, perm_mode, headers) -> list[dict]` and `release(id) -> bool`;
   status `held`; a phase can start only after the one before it is done. "New reel" on the Tasks page (Claude).
4. **Template comparison** — `tools/reel_compare.py`, `tools/test_reel_compare.py` (Antigravity)
   `compare(template: Path, final: Path, out: Path, samples: int = 6) -> Path`: template row above final row.
   The board runs it when the last phase finishes (Claude).
5. **Test and review** — all `tools/test_*.py` listed for this app, browser check on port 8095, Gemini review.

## Review focus
- Empty or very short message: no suggestion card.
- Current model already the suggested one, or suggestion not installed: no card.
- After Effects folder missing: the inventory says so and nothing fails.
- Releasing a later phase before the earlier one is done: refused.
- Template or final video missing: comparison is skipped, the task still finishes.
