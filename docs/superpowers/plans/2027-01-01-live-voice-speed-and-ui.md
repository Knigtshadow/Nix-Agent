# Orion Live: speed, hearing and UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Orion Live starts answering sooner, hears more reliably, can be interrupted instantly, and looks and sounds like a live call.

**Architecture:** Keep the pipeline (browser mic, `gemini_live.py` relay, `live_engine.py` with VAD, Whisper, Qwen, Pocket TTS). Remove waits inside it, move interrupt feedback into the browser, and replace the blurred CSS blob with a level-driven WebGL glow.

**Tech Stack:** Python (unittest), vanilla JS, Web Audio, WebGL 1, llama-server.

**Spec:** `docs/superpowers/specs/2026-12-31-live-voice-design.md`

## Global Constraints

- No new download without the user's explicit yes. Their cap is 200 MB and about 171 MB is used.
- No key and no internet needed for English. Only Arabic reply text goes online, never in offline mode.
- Antigravity is a behaviour reference only. Write our own shader, sounds and layout; copy no code or assets.
- GPU is an RTX 5050 Laptop, 8 GB; the LLM takes about 5.3 GB. `torch` is CPU-only, so Whisper cannot use the card today.
- `prefers-reduced-motion` stops the glow animation; light and dark themes both work.

## Measured today (2027-01-01)

Synthesized English speech (Windows voice), real-time, stand-in system prompt, no browser. Milliseconds after speech stops.

| Turn | Transcript | First model text | First sound |
|---|---|---|---|
| "Hello, can you hear me?" | 649 | 808 | 1063 |
| list vs tuple question | 869 | 1109 | 1690 |
| two video ideas | 965 | 1147 | 1279 |
| "Please build a landing page..." | 706 | 876 | 1175 |

Engine cold start: 22 s. The browser path adds more (not measured).

**Where the time goes**
1. Whisper on the processor: the transcript arrives 650 to 970 ms after speech. This is the biggest part.
2. First sentence to sound: 130 to 580 ms. The voice waits for a full sentence or a 24-character clause.
3. LLM: 160 to 240 ms to first text. Fine, except the prompt cache: `_keep_promise` sends a different tool list, and 450 to 660 tokens were re-read (590 to 950 ms of GPU time) in the log. It grows with the talk.

**Not measured:** Arabic, real microphone, room noise, long talks, Orion's real prompt.

## What Antigravity does (read from the installed app)

| Area | Antigravity | Orion now |
|---|---|---|
| Glow | WebGL field under the composer; blue for you, the voice's colours for the agent; 1px ring | Two blurred CSS blobs |
| Motion | Attack 0.25 s, release 0.6 s; colour blend 0.5 / 0.9 s; presence eases in 0.6 s; slow breathing when idle | Raw level each frame |
| Loudness | Auto-gain against a decaying peak (4.3 s); hold 450 ms (agent), 650 ms (you) | Fixed multipliers x4.5, x9, x6 |
| Power | About 30 fps when quiet, stops when silent | rAF for the whole session |
| Sounds | Short synthesized cues | None |
| Controls | Floating movable pill: orb, compose, mute, end | Card above the composer |
| Voice picker | Card with orb, dots, arrow keys, preview, speed | Plain menu |
| Mic | echo cancel, noise suppress, `voiceIsolation` | No `voiceIsolation` |
| Connection | connecting / reconnecting states (shown after 250 ms); "No mic audio, switch mic" | Text line only |
| Protocol | Reports playback position back to the model; transcript follows spoken characters | Server guesses playback time |

It uses Google's cloud speech-to-speech service, so its speed cannot be matched by copying the UI.

## Targets (median of the 4 benchmark turns)

| Stage | First sound | Needs |
|---|---|---|
| Today | about 1.23 s | |
| After Tasks 1 to 5 | under 1.0 s | nothing new |
| After Task 9 | under 0.7 s | a download you approve |

Interrupting: the voice goes quiet within 150 ms of you speaking.

## Review Focus

- Speaker echo: Orion's own voice must not interrupt it.
- A thinking pause mid-sentence must not split the question into two answers.
- Noise or a cough while Orion talks: the volume recovers, the reply continues.
- WebGL unavailable or context lost: the CSS glow still shows.
- Hang up during a cold start: the microphone is released and no engine call lingers.

---

### Task 1: Repeatable benchmark

**Files:** Create `tools/bench_live.py`. Test: it is the test.

**Interfaces:** Produces `python tools/bench_live.py [--wav-dir DIR] [--runs 3]`, one JSON line per turn with `heard_ms, first_words_ms, first_sound_ms`, then a `median` line. Uses `live_local.ensure()` and the real `gemini_live.setup_message(...)` so the real prompt and tools are measured. Speech comes from Windows `System.Speech` into a temporary folder.

- [ ] Write it: send 1280-byte blocks every 40 ms, trim trailing silence from each WAV, answer tool calls with "Started.", call `live_local.stop()` at the end.
- [ ] Run it; record the medians in this file. Check whether "build a landing page" calls `start_task` (with the stand-in prompt it did not).
- [ ] Commit.

### Task 2: Stop the second call from emptying the prompt cache

**Files:** Modify `tools/live_engine.py` (`_keep_promise`, `read_ahead`). Test: `tools/test_live_engine.py`.

**Interfaces:** `think()` gets the same tool list on every call: `self.tools + [NOTHING]`. `nothing_to_do` is ignored in every round.

- [ ] Failing test `test_every_call_offers_the_same_tools`: after a non-question turn, all `FakeParts.think` calls received equal `tools` lists.
- [ ] Implement; run `_keep_promise` after `turnComplete` is sent, and abandon it when the user starts speaking.
- [ ] `python tools/test_live_engine.py` passes; benchmark shows `prompt eval` under 100 tokens for follow-up calls in `llama.log`. Commit.

### Task 3: Sound sooner

**Files:** Modify `tools/live_engine.py` (`pieces`). Test: `tools/test_live_engine.py`.

**Interfaces:** `pieces(buf, final, first)`; when `first` is true, a comma clause of 12+ characters is cut in any language (Arabic keeps 4).

- [ ] Failing test `test_first_clause_is_spoken_early`: `pieces("In Python, a list is", first=True)` returns `[]`; `pieces("That is a great question, because", first=True)` returns `["That is a great question,"]`.
- [ ] Add one sentence to the system prompt asking for a short opening sentence.
- [ ] Tests pass; listen to two replies for choppiness; record new medians. Commit.

### Task 4: Faster transcript with the same model

**Files:** Modify `tools/live_parts.py` (`Whisper._part`), `tools/bench_live.py` (add `--whisper-only`).

- [ ] Time Whisper alone on the benchmark WAVs with `torch.set_num_threads` 4, 8, 12, 16. Keep the fastest.
- [ ] Skip language detection when the last two turns had the same language and the decode is confident (`avg_logprob >= UNSURE`); re-detect otherwise. Test `test_language_is_rechecked_after_an_unsure_decode`.
- [ ] Add `voiceIsolation: true` to the constraints in `Frontend/js/live.js`.
- [ ] Record medians. Keep only changes that measurably help. Commit.

### Task 5: Interrupt instantly

**Files:** Modify `Frontend/js/live-stream.js`, `tools/live_engine.py`, `tools/gemini_live.py` (`route` `/api/live/send`). Test: `tools/test_live_engine.py`.

**Interfaces:** `player().duck(on)` sets gain to 0.2 over 40 ms. Client sends `{id, played: seconds}` after an interrupt; the engine trims the last assistant entry to the share of reply audio that was heard.

- [ ] In the browser, duck when mic level stays above the auto-gain threshold for 120 ms while audio is playing; restore after 600 ms if the server sends no `interrupted`.
- [ ] Failing test `test_history_keeps_only_what_was_heard`: with 4 s of reply audio and `played: 1.0`, the history entry ends with "(interrupted)" and holds about a quarter of the text.
- [ ] Implement; check with speakers (no headphones) that Orion does not duck itself. Commit.

### Task 6: The live glow

**Files:** Create `Frontend/js/live-glow.js`, `tools/test_live_glow.mjs`. Modify `Frontend/js/live.js` (`glow`, `pulse`), `Frontend/css/live.css`, `Frontend/index.html`.

**Interfaces:** `N.liveGlow = { mixer(), create(canvas) }`. `mixer().read({now, dt, micLevel, speakerLevel, muted}) -> {level: 0..1, who: 'agent'|'user'|'idle'}`. `create` returns `{draw({time, level, mix, presence}), dispose()}` or `null` without WebGL.

- [ ] Failing test: a speaker level of 0.2 gives `who: 'agent'` and holds it 450 ms after silence; a muted mic never gives `'user'`; `level` stays within 0..1.
- [ ] Implement our own shader: a soft horizon of light under the composer, blue for the user, the voice's colour for Orion, using the timings in the table above; keep the current CSS as fallback.
- [ ] Idle throttle to 30 fps, stop when hidden or ended. Check both themes, reduced motion, and the narrow chat column. Commit.

### Task 7: Call states and cues

**Files:** Modify `Frontend/js/live.js`, `Frontend/js/live-stream.js`, `Frontend/css/live.css`.

- [ ] States `connecting` (shown after 250 ms, with engine load progress), `listening`, `thinking` (from transcript to first audio, a slow sweep on the glow), `speaking`, `reconnecting`.
- [ ] Two synthesized cues (connected, ended) with `OscillatorNode`; off when the speaker is muted.
- [ ] After 8 s of pure zeros from the mic: "No mic audio. Switch microphone" with a device menu.
- [ ] Preload the engine when the pointer rests on the live button, so the 22 s cold start is mostly hidden. Note: this takes 5.3 GB of video memory until the 10-minute idle stop. Commit.

### Task 8: Compact call bar and voice picker

**Files:** Modify `Frontend/js/live.js` (`build`, `voiceMenu`), `Frontend/css/live.css`.

- [ ] Folded card becomes one pill: level meter (3 bars), time, mute, voice, end.
- [ ] Voice picker: colour orb, name, arrow keys, Enter to choose, preview of one short line.
- [ ] Check in the built-in browser at desktop, studio and phone widths. Commit.

### Task 9: Whisper on the graphics card (needs your yes)

- [ ] Look up the exact size of a `whisper.cpp` Windows GPU build and a small model, and ask before downloading. It will exceed the remaining 29 MB of the cap.
- [ ] Check video memory with the LLM loaded; keep the CPU path as fallback.
- [ ] Add it behind `Parts.listen()` with the same `feed/guess/finish/cancel` interface; keep it only if it halves transcript time with equal accuracy on English and Egyptian Arabic recordings. Commit.

## Order

1, 2, 3, 4 (speed), 5 (interrupting), then 6, 7, 8 (look and feel). 9 whenever you approve the download.

## Results of Tasks 1 to 5 (2027-01-01)

Median first sound, old engine and new run back to back while the processor was at 100%: 1.64 / 1.24 s old, 1.27 / 1.19 s new.
**The "under 1.0 s" target was not met.**

- Prompt cache: follow-up re-reads fell from 880-1550 tokens to mostly under 125.
- Fixed: a stuttered Whisper transcript was thrown away; a short sentence before a tool call waited for the whole call.
- Thread count (4 to 16) made no difference; language-detection skipping was not built.
- Correction to "Where the time goes": the largest wait is the engine's 480 ms silence window (`STOP = 15`), not Whisper (about 330 ms, started at the 160 ms pause).
  Lowering it to about 350 ms is the next speed step, at the risk of splitting a sentence at a pause.
- `_keep_promise` was moved after the reply but is not abandoned when the user speaks, so promised work is never lost.
- Not checked: real microphone, speaker echo, the browser ducking, Arabic.
