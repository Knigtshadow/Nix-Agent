# Task Agent pro (v3.1.0)

**Hybrid Offline-First, Multi-Model Autonomous Task Runtime** for `Nix-Agent-2` (Python stdlib-only core, zero cloud dependency required for offline execution, zero Windows CMD popups).

## Architecture & 6-Phase Execution Loop

`Task Agent pro` runs in `hybrid_offline_first` mode with automatic failover and circuit-breaker protection:

```text
google_gemini_api -> google_gemini_cli -> nous_portal_hermes -> local_openai -> offline_deterministic
```

1. **`phase_1_context_skills_memory`** — Loads workspace rules (`AGENTS.md`, `.nix/rules/*.md`), discovers progressive skills (`.nix/skills/*/SKILL.md` with weighted `name`/`tags`/`when_to_use`/`description` matching), and recalls hybrid BM25 + recency + tag memories.
2. **`phase_2_complexity_and_milestone_plan`** — Classifies complexity, builds/validates the DAG, and initializes an atomic `task.md` milestone checklist.
3. **`phase_3_parallel_dag_and_subagents`** — Executes DAG waves concurrently (up to `max_parallel_workers: 8`), supports transient step retries with backoff (`max_step_retries`), blocks destructive commands immediately, gates high-risk actions for HITL approval, and dispatches parallel specialist sub-agents.
4. **`phase_4_grounding_and_verification_audit`** — Runs `python_verify` / `run_tests`, attempts LLM self-healing repair (`max_verify_iterations: 3`), and automatically rolls back mutated files from binary-safe snapshots on failure.
5. **`phase_5_reflection_and_memory_update`** — Persists outcomes and failure reflections to SQLite WAL memory.
6. **`phase_6_synthesis_and_checklist_close`** — Compacts oversized step outputs (<= 12 KB), closes checklist milestones, and returns a structured JSON report.

## Offline Tools (`tools_runtime.py`)

- **Filesystem:** `fs_list`, `fs_read`, `fs_write` (atomic), `fs_edit` (atomic), `fs_patch` (atomic multi-hunk), `fs_search`, `fs_tree` (64 KB bounded, symlink-safe)
- **Git & Testing:** `git_status_diff` (read-only, 8 KiB bounded & secret-scrubbed), `run_tests` (`unittest discover`, timeout & pattern hardened)
- **Shell & Verification:** `shell_exec`, `python_verify`, `media_probe`
- **Diagnostics & Memory:** `system_diagnostics`, `workspace_audit`, `memory_save`, `memory_search` (hybrid BM25 + recency + tags)
- **Blueprints & Utilities:** `blueprint_apply`, `noop`

## CLI Reference (`runner.py`)

- `models` — Probe all providers
- `status` — Show active provider, 6-phase pipeline, skills, rules, and task counts
- `plan "<goal>"` — Dry-run plan & policy risk preview without mutating state
- `metrics` — Store telemetry (`get_metrics`), DB `health_check`, and model `provider_stats`
- `explain <task_id>` — Full task timeline, step counts, artifacts, events, and phase trace
- `run "<goal>" [--llm] [--blueprint <xml>]` — Execute an autonomous task
- `list` / `approvals` / `approve <id> [--reject]` — Inspect tasks and decide HITL approvals
- `recover [--report-only] [--task-id <id>]` — Crash-safe recovery of interrupted `running` tasks
- `daemon` — Run `OfflineScheduler` in foreground
- `self-test` / `full-test` — Run the **15/15** pure offline verification suite (+ optional live model pings)

## Cross-Device Sync & Android Bridge (`android_drive_bridge.py`)

- `store.export_memory()` / `store.import_memory()` (1,000-entry batch cap, 64 KB content cap, finite timestamp validation)
- Android bridge actions: `device_diagnostics`, `health_report`, `memory_sync`, `file_hash`, `task_agent_run`, `fs_*`, `shell_exec`, `termux_api`, `shizuku_exec`, `drive_sync_path`, `sync_backend`, `pipeline_batch`
