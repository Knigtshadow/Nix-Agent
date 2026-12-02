# Fix nousportal auth

- **Conversation ID**: `c93f98a5f49f`
- **Distilled At**: `2026-11-23T22:22:19Z`
- **Tools Observed**: `run_command, manage_task, manage_task, run_command, run_command, manage_task, run_command, run_command, run_command, run_command, run_command, read_file`

## Key Findings & Outcome

All fixes and enhancements have been completed and verified across the backend and UI:

### Summary of Changes

1. **Thinking Effort Optimization & Dynamic Side Panel**
   - **Per-Model Supported Efforts & Defaults** ([server.py](file:///mnt/shared/AI%20Projects/Nix%20Agent/tools/server.py#L3035-L3150)):
     - Added `_attach_model_effort_metadata()` to tag each model with its supported levels and optimal default (e.g., Gemini 4 Neon / Hydrogen: `Low`, `Medium`, `High`, `Extra High`; Gemini 4 Argon / 3.8 Flash / Claude 5.5: `Low`, `Medium`, `High`; GPT-OSS 120B: `Medium`; tailored options for Nous reasoning vs. fast models).
     - Models now carry `base_id`, `base_name`, `effort_options`, `default_effort`, `effort_variants`, and `effort_mode`.
   - **Model Variant & Effort Resolution** ([server.py](file:///mnt/shared/AI%20Projects/Nix%20Agent/tools/server.py#L3115-L3145)):
     - Added `_resolve_model_and_effort()` to clamp requested effort to what the model supports and map to the exact Nix CLI variant (e.g., `gemini-4-neon-xhigh`).
     - Added casing compatibility in [nix_cli_engine.py](file:///mnt/shared/AI%20Projects/Nix%20Agent/tools/nix_cli_engine.py#L36-L48) for all effort aliases (`low`, `medium`, `high`, `xhigh`, `max`).
   - **Side Panel UI** ([nix_ui.html](file:///mnt/shared/AI%20Projects/Nix%20Agent/nix_ui.html#L3117-L3368)):
     - Cleaned up `#pop-model` by grouping effort variants into clean base model rows and removing the static bottom effort list.
     - Added `#pop-model-effort` (`openModelEffortSide()`), a glass side panel that opens adjacent to the selected or hovered model showing that model's available thinking efforts, descriptions, and an **Optimal** badge on its recommended depth.
     - Added per-model effort memory in `localStorage` (`nix.modelEfforts`), so switching models automatically **resumes** that model's previously selected effort.

2. **Nous Portal Authentication & Reliability**
   - **OAuth Device-Code Grant** ([cognitive_core.py](file:///mnt/shared/AI%20Projects/Nix%20Agent/tools/cognitive_core.py#L677-L1085)):
     - Added `inference:invoke` scope with fallback for direct gateway authorization.
     - Added `_urlopen_ssl_fallback` to polling and refresh routines for environments with custom or missing root CAs.
     - Added adaptive backoff polling on `HTTP 429` / `slow_down` and explicit handling for `expired` and `denied` states.
     - Added automatic token refresh in `get_nous_api_key()` and automatic retry on `HTTP 401` in [server.py](file:///mnt/shared/AI%20Projects/Nix%20Agent/tools/server.py#L1669-L1677).
     - Probed `/chat/completions` for key verification during manual sign-in to prevent false positives from public `/v1/models`.
     - Added `POST /api/plugins/nous/signout` and UI controls for copying user codes, retrying expired codes, and signing out.

All Python files compiled cleanly with `python3 -m py_compile`.
