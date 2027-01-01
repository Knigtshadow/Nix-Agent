# Orion Live voice: design and plan

**Goal:** a live voice session in Orion that answers as you finish speaking, can be interrupted, uses Gemini's own voices and runs the agent, the way Antigravity's live session does.

## Approaches

| Way | Trade-off |
|---|---|
| **Gemini Live API (picked)** | Official speech-to-speech streaming with Gemini's own voices. Needs a working Gemini key and counts toward its quota. |
| Antigravity's private voice service | Would be the same service, but it is tied to Antigravity's sign-in and not offered to other apps. Ruled out. |
| Speed up the record, transcribe, speak chain | No key needed, but every reply still waits for three steps and the voices differ. Kept as the fallback. |

## How it works

- **Upstream:** `tools/gemini_live.py` holds one WebSocket to `BidiGenerateContent`. The key goes in a header and never reaches the browser.
- **Browser to backend:** ordinary Orion requests, because the desktop app's `orion://` bridge cannot carry WebSockets. The existing token and origin checks apply unchanged.
  - `GET /api/live/voices`
  - `POST /api/live/start` `{conversation_id, voice, pace, context}` returns `{ok, id, model}`, or `{ok:false, error, code}`
  - `GET /api/live/events?id=` streams server-sent events
  - `POST /api/live/audio?id=` raw 16 kHz 16-bit mono PCM; one request at a time, each carrying everything recorded since the last
  - `POST /api/live/send` `{id, text | tool | voice, pace}`
  - `POST /api/live/end` `{id}` returns the saved transcript and summary
  - `GET /api/live/chats?conversation=`
- **Models:** tried in order, `gemini-live-1`, `gemini-4-live`, `gemini-3.8-live`; `ORION_LIVE_MODEL` puts one first. Only a refused model moves on to the next; a bad key stops at once.
- **Voices:** Gemini's 30 presets, with the eight names found in Antigravity first. Changing voice or pace reconnects and keeps the talk.
- **Agent control:** the voice can call `start_task`, `stop_task` and `task_status`. The page runs them through the same composer as typed messages, so permissions are unchanged.
- **Long talks:** context compression, and reconnection with the resumption handle.
- **Idle:** after 60 quiet seconds with no task running it asks whether you are there; 30 seconds later it says goodbye and hangs up.
- **Glow:** follows the measured loudness of the microphone and of the voice actually playing.
- **Offline mode:** refuses to start.
- **Fallback:** if the live service cannot start, the old voice mode opens, labelled "Basic voice", with the reason shown.
- **Transcripts:** `data/voice_chats/<id>.json`, kept out of git.

## Not verified

- Antigravity's exact model, live voice menu and animation. The visuals need a side-by-side look.
- Real speed and voice quality, until a working key is set.

## Plan

- [x] `tools/gemini_live.py` and `tools/test_gemini_live.py`: setup message, event translation, model fallback, bad key, interruption, tool round trip, reconnect with handle, voice change, transcript saving. Tested against a stand-in WebSocket service.
- [x] Routes in `tools/server.py`.
- [x] `Frontend/js/live-worklet.js` (microphone), `Frontend/js/live-stream.js` (connection and playback), `Frontend/js/live.js` (card, tools, idle, fallback), `Frontend/css/live.css`.
- [x] Browser check with the stand-in service: streaming, interruption, a task started by voice, fallback.
- [ ] Real session once the key works: speed, voices, Arabic.

## Orion's own engine (the default)

The user has no Gemini key and capped new downloads at 200 MB, so Orion runs its own engine and uses Google only
with `ORION_LIVE_ENGINE=gemini`, or when the engine's files are missing.

- `tools/live_engine.py` is a separate process that speaks the Gemini Live message format on a loopback WebSocket, so
  `gemini_live.py`, the card, tools, transcripts and reconnection are shared. `live_local.py` starts it on the first
  talk and stops it after 10 idle minutes.
- Listening: Silero VAD, then Whisper small on the processor with its window cut to the speech. It starts at the first
  160 ms pause and answers after 480 ms.
- Thinking: Qwen3.5 9B (Q4_K_M) through llama-server on the NVIDIA card, about 5.3 GB of video memory. It reads the
  talk so far while the user is still speaking.
- Speaking: Pocket TTS on the processor for English (12 voices). Arabic uses Microsoft's online Egyptian voice through
  edge-tts, so that reply text leaves the computer. In offline mode Arabic answers are shown but not spoken.
- Words the listener was unsure of never reach the tools; Orion asks the user to repeat them.
- Files: `data/live_engine/lib` (pocket-tts, silero-vad) and `data/live_engine/hf` (voices), about 171 MB downloaded.
