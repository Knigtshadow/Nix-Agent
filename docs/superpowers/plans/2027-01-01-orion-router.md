# Orion Router Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An "Orion Router" picker entry where Orion Coder and Orion Alpha read each request and code sends it to the user's Moderate or Advanced model, moving up once if the checks fail.

**Architecture:** A new module `tools/orion_router.py` holds every decision (level, failure, log) and imports nothing from the server. `tools/server.py` runs it around the existing Claude Agent SDK call, the same path Orchestrator uses. The picker reuses Orchestrator's two-model flyout.

**Tech Stack:** Python 3 standard library, `unittest`, plain JavaScript in `Frontend/js`.

**Spec:** `docs/superpowers/specs/2027-01-01-orion-router-design.md`

## Global Constraints

- Model id `orion-router`, name `Orion Router`; levels are exactly `moderate` and `advanced`.
- No training, no new paid providers, no change to a model the user picked by hand.
- Only the models Orchestrator offers (`_orchestra_models()`); both default to Automatic (`""`).
- A failed Moderate turn is run once more on Advanced. Never more.
- The log stays on this PC: `data/router/log.jsonl`.
- `unified_brain_router.py`, `coder_brain.py` and `motion_brain.py` are read, not changed.
- Run tests from `tools/`: `python -m unittest <module> -v`. Before finishing: the `py_compile` line in `AGENTS.md`.
- Commit steps run only if the user has asked for commits. The tree holds unrelated uncommitted work: add by path, never `git add -A`.

## Review Focus

1. The user presses Stop during a Moderate turn: nothing is retried (Task 2).
2. Both choices left on Automatic, or both set to one model: the turn runs, and a failure is reported without a pointless retry (Task 4).
3. The log holds a broken line or cannot be written: the turn still runs (Task 3).
4. Orion Router picked while the agent SDK is not ready: a clear error, not a silent run on another model (Task 4).
5. The run fails after changing files: the retry is told what failed and that work already exists (Task 4).

---

### Task 1: Choose the level

**Files:**
- Create: `tools/orion_router.py`
- Test: `tools/test_orion_router.py`

**Interfaces:**
- Consumes: `unified_brain_router.route(message) -> Route` (`.route` is `motion|coder|both|none`, `.labels[brain][head] = (value, confidence)`), `coder_brain.predict(message) -> {head: [(value, confidence), ...]}`, `alpha_design.asked(message)` (truthy when a still design is asked for).
- Produces: `decide(message: str, files: Sequence[str] = (), last_level: str = "", route=None, predict=None) -> Decision`, where `Decision(level: str, reasons: tuple[str, ...], brains: str)` is frozen and `brains` is the route name. `route` and `predict` default to the real ones and exist for tests.

The labels `route()` returns leave out `risk`, so the Coder's risk and job come from `predict`.

Rules, every one that holds adds its reason; any reason means `advanced`, none means `moderate` with `("simple step",)`:

| Condition | Reason text |
|---|---|
| Coder on the route and risk is `high` | `high risk` |
| Coder on the route and job or risk confidence `< 0.45` | `unsure about the code change` |
| Motion on the route, job `create`, and `alpha_design.asked` is falsy | `new video` |
| Route is `both` | `code and video` |
| `len(files) >= 3` | `{n} attached files` |
| `last_level == "advanced"` | `this chat is already advanced` |
| A brain on the route gave no labels (Coder: empty `predict`), or `route`/`predict` raised | `a brain could not be read` |

- [ ] **Step 1: Write the failing tests**

```python
import unittest
from types import SimpleNamespace as NS

import orion_router as R


def route(name, job="fix_change", conf=0.9):
    labels = {b: {"job": (job, conf)} for b in ("motion", "coder") if name in (b, "both")}
    return lambda m: NS(route=name, labels=labels)


def coder(risk="low", job="fix_bug", conf=0.9):
    return lambda m: {"risk": [(risk, conf)], "job": [(job, conf)]}


def decide(name="coder", message="fix the typo", **kw):
    kw.setdefault("route", route(name))
    kw.setdefault("predict", coder())
    return R.decide(message, **kw)


class Level(unittest.TestCase):
    def test_a_simple_step_is_moderate(self):
        d = decide()
        self.assertEqual((d.level, d.reasons, d.brains), ("moderate", ("simple step",), "coder"))

    def test_each_rule_raises_the_level(self):
        cases = [
            (decide(predict=coder(risk="high")), "high risk"),
            (decide(predict=coder(conf=0.44)), "unsure about the code change"),
            (decide("motion", "make a promo video for my cafe", route=route("motion", "create")), "new video"),
            (decide("motion", "اعمل فيديو اعلان للكافيه", route=route("motion", "create")), "new video"),
            (decide("both"), "code and video"),
            (decide(files=["a", "b", "c"]), "3 attached files"),
            (decide(last_level="advanced"), "this chat is already advanced"),
            (decide(predict=lambda m: {}), "a brain could not be read"),
        ]
        for d, reason in cases:
            self.assertEqual(d.level, "advanced", reason)
            self.assertIn(reason, d.reasons)

    def test_a_still_design_is_not_a_new_video(self):
        d = decide("motion", "design a poster for my cafe", route=route("motion", "create"))
        self.assertEqual(d.level, "moderate")

    def test_a_small_chat_message_is_moderate(self):
        self.assertEqual(decide("none", "hi").level, "moderate")

    def test_a_brain_that_raises_does_not_break_the_turn(self):
        def boom(m):
            raise RuntimeError("x")
        self.assertEqual(decide(route=boom).level, "advanced")
```

- [ ] **Step 2:** Run `python -m unittest test_orion_router -v`. Expected: `ModuleNotFoundError: orion_router`.
- [ ] **Step 3:** Write `Decision` and `decide`. Import the three real functions inside `decide`.
- [ ] **Step 4:** Run the same command. Expected: 5 tests pass. Also run `python -c "import orion_router as r; print(r.decide('fix the typo in README.md'))"` to prove the real brains load. Expected: a `Decision` without `a brain could not be read`.
- [ ] **Step 5:** Commit `tools/orion_router.py tools/test_orion_router.py`: `feat: choose a router level from Orion's brains`.

---

### Task 2: Know when a turn failed

**Files:**
- Modify: `tools/orion_router.py`, `tools/video_gates.py` (new function beside `unfinished`, about line 347)
- Test: `tools/test_orion_router.py`

**Interfaces:**
- Consumes: the events the engine emits: `tool {id, name, args}`, `tool_result {id, ok, output}`, `delta {text}`, `done {ok}`, `error {message}`, `stopped {}`.
- Produces: `Watch(emit, hold: bool)`: callable as `watch(kind, data)`; `watch.failure(stuck: str = "", open_step: str = "") -> str`; `watch.flush()`; `watch.drop()`. With `hold` true, `done` and `error` are kept back until `flush()` (send them) or `drop()` (discard them). Every other event passes straight to `emit`.
- Produces: `video_gates.open_step(folder: Path) -> str`: `line(steps(folder))` when this run made changes to a whole film (`run["whole"]` and `run["changed"]`) and a step is still missing, else `""`. It must not change the run's `sent_back` or `at_sent`.

`failure` returns the first that applies:
1. `stuck` is set (loop guard): return it. This comes before "stopped", because the guard stops the run through the same flag.
2. A `stopped` event was seen: `""`.
3. An `error` event, or `done` with `ok` false: the error message, or `the run ended in an error`.
4. The reply's last 200 characters end with `?` or `؟` followed only by non-word characters: `""` (a question to the user).
5. `open_step` is set: `the film is not finished: {open_step}`.
6. The last check failed: `the last check failed: {first 300 chars of its output}`.

A check is a tool whose name ends in `verify_change`, or ends in `run_command` with a command matching `\b(pytest|unittest|py_compile|npm (run )?test|vitest|jest|cargo test|go test)\b`. It failed when `ok` is false or the output matches `["']ok["']\s*:\s*(false|False)`. `verify_change` reports failure only inside its output, so `ok` alone is not enough. A later passing check clears an earlier failure.

- [ ] **Step 1: Write the failing tests**

```python
def watch(*events, hold=False):
    sent = []
    w = R.Watch(lambda k, d: sent.append((k, d)), hold=hold)
    for kind, data in events:
        w(kind, data)
    return w, sent


def check(i, ok=True, output='{"ok": true}', name="mcp__orion__verify_change", args=None):
    return [("tool", {"id": i, "name": name, "args": args or {}}), ("tool_result", {"id": i, "ok": ok, "output": output})]


class Failure(unittest.TestCase):
    def test_errors_and_failed_checks_count(self):
        self.assertEqual(watch(("error", {"message": "boom"}))[0].failure(), "boom")
        self.assertTrue(watch(("done", {"ok": False}))[0].failure())
        self.assertIn("last check failed", watch(*check("1", output='{"ok": false, "error": "x"}'))[0].failure())
        self.assertIn("last check failed", watch(*check("1", ok=False, name="mcp__orion__run_command",
                                                          args={"command": "python -m pytest"}))[0].failure())

    def test_a_later_pass_clears_it_and_other_commands_are_not_checks(self):
        self.assertEqual(watch(*check("1", output='{"ok": false}'), *check("2"))[0].failure(), "")
        self.assertEqual(watch(*check("1", ok=False, name="mcp__orion__run_command", args={"command": "dir"}))[0].failure(), "")

    def test_stop_and_questions_are_not_failures(self):
        self.assertEqual(watch(("stopped", {}), ("done", {"ok": False}))[0].failure(), "")
        self.assertEqual(watch(("delta", {"text": "Which colour?"}))[0].failure(open_step="render"), "")
        self.assertEqual(watch(("stopped", {}))[0].failure(stuck="going in circles"), "going in circles")

    def test_an_open_film_step_is_a_failure(self):
        self.assertIn("render", watch()[0].failure(open_step="render"))

    def test_held_events_wait(self):
        w, sent = watch(("delta", {"text": "a"}), ("error", {"message": "x"}), ("done", {"ok": False}), hold=True)
        self.assertEqual([k for k, _ in sent], ["delta"])
        w.flush()
        self.assertEqual([k for k, _ in sent], ["delta", "error", "done"])
        w, sent = watch(("done", {"ok": False}), hold=True)
        w.drop()
        w.flush()
        self.assertEqual(sent, [])
```

Add one test for `open_step` by patching `video_gates._run` and `video_gates.steps`/`line`: a missing step gives the line and leaves `sent_back` unchanged; `changed` falsy gives `""`.

- [ ] **Step 2:** Run the tests. Expected: new ones fail with `AttributeError`.
- [ ] **Step 3:** Write `Watch` and `open_step`.
- [ ] **Step 4:** Run `python -m unittest test_orion_router -v`. Expected: all pass.
- [ ] **Step 5:** Commit the three files: `feat: notice when a router turn failed`.

---

### Task 3: Log decisions and report on held-out requests

**Files:**
- Modify: `tools/orion_router.py`
- Test: `tools/test_orion_router.py`

**Interfaces:**
- Consumes: `coder_brain.holds_secret(text) -> bool`, `brain_gate.HELD`, `coder_brain.examples()`.
- Produces: `LOG: Path` (`<repo>/data/router/log.jsonl`); `record(cid: str, message: str, decision: Decision, model: str, outcome: str, moved_up: bool, path: Path = LOG) -> None`; `last_level(cid: str, path: Path = LOG) -> str` (`""` when unknown); `report() -> dict` with keys `total`, `advanced`, `share`, `high_risk`, `high_risk_missed`; `python orion_router.py report` prints it.

A line is `{"time","cid","message","level","reasons","model","outcome","moved_up"}`. `outcome` is `passed`, `failed: <why>` or `stopped`. `level` is the level the turn ended on. A message that holds a secret, or a check for one that raises, is stored as `""`. `record` never raises.

- [ ] **Step 1: Write the failing tests**

```python
class Log(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "router" / "log.jsonl"
        self.decision = R.Decision("advanced", ("high risk",), "coder")

    def test_the_chat_remembers_its_level_past_a_broken_line(self):
        R.record("c1", "hello", self.decision, "m", "passed", False, self.path)
        with self.path.open("a", encoding="utf-8") as f:
            f.write("not json\n")
        self.assertEqual((R.last_level("c1", self.path), R.last_level("c2", self.path)), ("advanced", ""))

    def test_a_secret_is_not_written(self):
        with mock.patch("coder_brain.holds_secret", return_value=True):
            R.record("c1", "my password is hunter2", self.decision, "m", "passed", False, self.path)
        self.assertNotIn("hunter2", self.path.read_text(encoding="utf-8"))

    def test_an_unwritable_log_does_not_raise(self):
        self.path.mkdir(parents=True)
        R.record("c1", "hello", self.decision, "m", "passed", False, self.path)
        self.assertEqual(R.last_level("c1", self.path), "")
```

- [ ] **Step 2:** Run the tests. Expected: new ones fail.
- [ ] **Step 3:** Write the three functions. `report` runs `decide` on every held-out text and counts rows whose labelled `risk` is `high`.
- [ ] **Step 4:** Run the tests (all pass), then `python orion_router.py report`. Expected: `total` 108. **If `share` is above 0.5, stop and tell the user the numbers before tuning a rule.** Report `high_risk_missed` in every case.
- [ ] **Step 5:** Commit: `feat: log router decisions and measure them on held-out requests`.

---

### Task 4: Run it in the server

**Files:**
- Modify: `tools/server.py`: beside `ORCHESTRATOR_MODEL` (3708), `list_models` (5368), the POST guard (9059), `handle_chat` (10870, the `start` event at 11016, the agent call near 11103)
- Test: `tools/test_orion_router_server.py` (follow `test_orchestrator.py::_chat`, which drives `handle_chat` with the engine replaced; patch `orion_router.LOG` to the temporary folder)

**Interfaces:**
- Consumes: Tasks 1 to 3; `_orchestra_models()`, `_ensure_local_model(id)`, `run_claude_agent_sdk_agent(cid, message, model, preset, emit, ..., deps=...)`.
- Produces: `ROUTER_MODEL = "orion-router"`; `_router_model_entry() -> dict`; `_pick_router(raw: dict) -> tuple[dict, dict, list[dict]]` giving `({"moderate": id, "advanced": id}, {"moderate": name, "advanced": name}, notes)`; SSE event `router` with `{"level", "model", "text"}`.

Request: the browser sends `body["orchestra"] = {"lead": <moderate id>, "partner": <advanced id>}`. `_pick_router` checks both against `_orchestra_models()["lead"]`; an unknown or Antigravity id becomes Automatic with a note. Two different local models are both allowed, because they run one after the other.

Behaviour in `handle_chat`:
- `routed = model == ROUTER_MODEL`, read before `_split_orchestrator`. A routed turn forces `engine = "claude_agent_sdk"` and `model = CLAUDE_AGENT_SDK_PUBLIC_MODEL`.
- SDK not ready: emit `error` `Orion Router needs the Claude Agent SDK, which is not ready.` and `done`; do not fall back to `run_claude_sdk_agent`.
- `decision = orion_router.decide(message, context_files, orion_router.last_level(cid))`.
- Deps per level: moderate: `orchestrate False`, `orchestra {"lead": M, "partner": M, "ask": ""}`. Advanced: `orchestrate True`, `orchestra {"lead": A, "partner": M, "ask": ""}`; when both are local, partner is A.
- Load the lead with `_ensure_local_model` when it starts with `local:`, before each run.
- After `start`, emit `router` with `text` `"{Moderate|Advanced} · {model name} · {reasons joined by ', '}"`.
- `can_move_up` = level is moderate, `M != A`, and not read-only. Wrap `self._sse` in `Watch(self._sse, hold=can_move_up)`.
- After the run: `why = watch.failure(run.get("stuck", ""), video_gates.open_step(folder))`.
- `why` and `can_move_up`: `watch.drop()`; if stuck, clear `_cancel[cid]`, pop `run["stuck"]`, set `run["guard"] = loop_guard.LoopGuard()`; emit `router` with `Moving up to Advanced · {name} · {why}`; run again with Advanced deps and the message `The previous attempt at this request did not pass: {why}\nSome of the work may already be done: check it, fix what failed and verify.\n\n[Request]\n{message}`, unwatched for holding (`Watch(self._sse, hold=False)`).
- Otherwise `watch.flush()`. If `why` and no move up, emit a `delta` `\n\nNot passed: {why}`.
- `orion_router.record(...)` once per turn. Model name `Automatic` when the id is `""`.
- Line 9059: treat `ROUTER_MODEL` like `ORCHESTRATOR_MODEL` on other POST routes.

- [ ] **Step 1: Write the failing tests.** Each fakes the engine as `fake(cid, message, model, preset, emit, **kw)`, records `(message, kw["deps"]["orchestra"], kw["deps"]["orchestrate"])` per call, and emits the events listed. Patch `orion_router.decide` to return a fixed level.

| Test | Setup | Assert |
|---|---|---|
| `test_the_entry_is_offered` | `server.list_models()` | one row `("orion-router", "Orion Router")`, `usable` true |
| `test_moderate_runs_on_the_moderate_model` | passes | 1 call, lead = partner = M, `orchestrate` false, one `router` event starting `Moderate · ` |
| `test_advanced_leads_with_the_moderate_partner` | level advanced | lead A, partner M, `orchestrate` true |
| `test_a_failure_moves_up_once` | every call emits `done {ok: False}` | exactly 2 calls, second lead A, second message contains `did not pass`; client sees one `done` |
| `test_stop_is_not_retried` | emits `stopped` then `done {ok: False}` | 1 call |
| `test_one_model_is_not_retried` | both `""`, failing | 1 call, a `delta` containing `Not passed` |
| `test_sdk_not_ready_says_so` | `_agent_sdk_ready` false | `error` mentions `Orion Router`, 0 calls |
| `test_unknown_choice_becomes_automatic` | `lead: "made-up"` | `model_fallback` event, lead `""` |

- [ ] **Step 2:** Run `python -m unittest test_orion_router_server -v`. Expected: FAIL.
- [ ] **Step 3:** Implement. Put the run-check-retry sequence in one method, `_run_routed(...)`, so the existing Orchestrator and plain paths stay as they are.
- [ ] **Step 4:** Run `python -m unittest test_orion_router_server test_orchestrator test_orion_router -v`. Expected: all pass.
- [ ] **Step 5:** Commit: `feat: run Orion Router turns and move up once on failure`.

---

### Task 5: Picker and chat line

**Files:**
- Modify: `Frontend/js/modelpicker.js` (143-241, 371, 384-393, 458), `Frontend/js/composer.js:60`, `Frontend/js/chat.js:291`

**Interfaces:**
- Consumes: `/api/orchestra/models` (`{lead, partner}`), SSE `router {text}`, model id `orion-router`.
- Produces: choices saved in `localStorage` under `orion.router` as `{lead, partner}` (lead = Moderate, partner = Advanced), sent in the request's existing `orchestra` field.

- [ ] **Step 1:** In `modelpicker.js`, make the duo functions depend on the selected row. Router: storage key `orion.router`, labels `Moderate` ("Simple, low-risk steps") and `Advanced` ("Hard or risky work"), both lists from `orch.lead`, flyout `aria-label` `Orion Router models`, family `Orion`. Orchestrator stays as it is. `pickDuo` must set the model that was opened, not always `ORCH`, and `orchestra()` must send the Router's saved pair when the Router is selected.
- [ ] **Step 2:** `composer.js:60`: show the duo for `orion-router` too.
- [ ] **Step 3:** `chat.js`: add `case 'router': t.note(d.text); break;` beside `model_fallback`.
- [ ] **Step 4:** Start the app (`preview_start`) and in the built-in browser, where the user can watch: pick Orion Router, open both lists, choose two different free models; send `fix the typo in the README title` and check the line starts `Moderate`; send `rewrite the login and payment code and migrate the database` and check it starts `Advanced`; switch to Orchestrator and check its saved pair is unchanged. No console errors. Take a screenshot.
- [ ] **Step 5:** Run the `AGENTS.md` `py_compile` line. Commit the three files: `feat: pick Orion Router's two models and show its choice`.
