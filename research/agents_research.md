# Agent research — candidate additional core agents for Nix-Agent-2

Status: **research only**. The Agents settings section is intentionally left
unchanged; this document provides the evidence and a shortlist for a later pass.

## Why this research

The user asked for "different agents" in the Agents section and requested a
research file. This maps the current built-ins against the modern agent
taxonomy and proposes new roles that are genuinely distinct (not renames).

## Current built-in agents (`tools/core_agents.py`)

| Agent | Role | Write | Notes |
| :-- | :-- | :-- | :-- |
| `self` | full-capability clone | yes | inherits whole toolset |
| `research` | codebase & web researcher | no | read-only evidence mapping |
| `browser` | web + Android UI agent | no | Hybrid A11y + Shizuku |
| `coder` | surgical implementation | yes | minimal edits + verify |
| `architect` | systems design / blueprint | no | no edits, interfaces only |
| `auditor` | security & quality | no | OWASP ASI01-10 red-team |
| `verifier` | ground-truth verification | yes | runs checks independently |
| `swarm_monitor` | stall detector | no | swarm board watcher |
| `swarm_narrator` | swarm storyteller | no | human-readable progress |

## Taxonomy (web research, Nov 2026)

- Classical decision models (Russell & Norvig): simple reflex, model-based
  reflex, goal-based, utility-based, learning.
- Modern LLM agent categories: reactive, planning/goal-oriented, tool-using,
  memory-enabled/stateful, autonomous, multi-agent / hierarchical.
- Planner → executor → reviewer is the dominant software shape; a research
  agent usually sits alongside them.
- Coordination is through shared state or an orchestrator. Error propagation
  ("hallucination snowball") is the main multi-agent failure mode.
  Sources: JetBrains "Types of AI Agents" (2026), Splunk "AI Agent Systems",
  Zenity agent taxonomy/security guide, MIT AI Agent Index.

## Key finding for this app

Most agent *names* are use-case roles, not architectures. A new agent should
therefore change at least one of: tool permissions, memory scope, planning
depth, or autonomy — otherwise it is just a prompt variant.

## Proposed additions (distinct, low-clutter shortlist)

1. **`planner`** (read-only, deep planning) — owns `update_plan` only; converts a
   goal into atomic, independently verifiable steps. Fills the missing
   planner half of planner→executor→reviewer (architect designs systems,
   planner sequences work).
2. **`data`** (read-only) — SQLite/JSON/CSV inspection, query construction,
   schema diffs and integrity checks (`PRAGMA integrity_check`, WAL state).
   No current agent owns structured data.
3. **`release`** (write-limited) — packaging, manifests, SHA-256, backups and
   rollback. Separates "build code" from "ship code".
4. **`diagnostic`** (read-only + terminal) — runs the new maintenance deep
   check, interprets results, proposes fixes; never applies repairs itself.
5. **`ux`** (read-only) — inspects UI markup/CSS and accessibility snapshots,
   reports clutter and responsive issues; complements `verifier`.

## Deferred / rejected

- `critic` and `reviewer` overlap heavily with the existing `auditor` and
  `verifier`.
- `learning` / self-improving agents are still research-grade and would need
  durable evaluation harnesses before being safe here.
- Adding many agents at once would recreate the clutter the user asked to
  remove; introduce at most one per release.

## Recommendation

Leave the Agents section intact now. When requested, add `planner` and
`diagnostic` first — they are the most distinct from existing roles and pair
directly with the new Update/Maintenance split.
