"""Adaptive animation controller for Nix-Agent-2.

A tiny online learner that maps interaction events (task type, phase, source
app, tool) to simple visual parameters. The Three.js layer only *renders* the
state it receives — it never has to understand what the app is building.

This is deliberately small and transparent: exponential moving averages per
context key, persisted to disk. It learns "when I am running a task, use a
faster/taller waveform" rather than trying to depict the application itself.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILE = ROOT / "data" / "auth" / "animation_ai.json"
FILE.parent.mkdir(parents=True, exist_ok=True)

BASE = {"speed": 0.65, "amplitude": 0.30, "lines": 5, "hue": 0.55, "wobble": 0.25}
MOODS = {
    "idle": {"speed": 0.35, "amplitude": 0.16, "hue": 0.55},
    "thinking": {"speed": 0.45, "amplitude": 0.24, "hue": 0.62},
    "responding": {"speed": 0.70, "amplitude": 0.32, "hue": 0.50},
    "building": {"speed": 1.10, "amplitude": 0.48, "hue": 0.08},
    "running": {"speed": 1.35, "amplitude": 0.55, "hue": 0.02},
    "paused": {"speed": 0.04, "amplitude": 0.12, "hue": 0.70},
    "stopped": {"speed": 0.02, "amplitude": 0.06, "hue": 0.75},
    "error": {"speed": 0.20, "amplitude": 0.20, "hue": 0.98},
}
PHASE_TO_MOOD = {
    "thinking": "thinking", "responding": "responding", "acting": "building",
    "done": "idle", "close": "idle", "error": "error", "paused": "paused",
    "stopped": "stopped", "idle": "idle",
}
TASK_TO_MOOD = {
    "chat": "responding", "build": "building", "research": "thinking",
    "run": "running", "terminal": "running", "debug": "error",
    "automation": "running", "swarm": "building",
}


def _load() -> dict:
    try:
        d = json.loads(FILE.read_text(encoding="utf-8")) if FILE.is_file() else {}
    except Exception:
        d = {}
    d.setdefault("contexts", {})
    d.setdefault("events", 0)
    d.setdefault("recent", [])
    return d


def _save(d: dict) -> None:
    FILE.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")


def _target_from(event: dict) -> tuple[str, dict]:
    phase = str(event.get("phase") or "").lower()
    task = str(event.get("task_type") or event.get("task") or "").lower()
    mood = PHASE_TO_MOOD.get(phase) or TASK_TO_MOOD.get(task) or "idle"
    if event.get("stopped"):
        mood = "stopped"
    if event.get("paused"):
        mood = "paused"
    target = dict(BASE)
    target.update(MOODS.get(mood, MOODS["idle"]))
    return mood, target


def record(event: dict) -> dict:
    """Learn from one interaction event and return the new animation state."""
    data = _load()
    mood, target = _target_from(event)
    source = str(event.get("source") or event.get("app") or "nix-agent-2").lower()
    key = f"{source}:{mood}"
    ctx = data["contexts"].get(key, dict(BASE))
    ctx["n"] = int(ctx.get("n", 0)) + 1
    rate = min(0.35, 2.0 / (ctx["n"] + 1))  # fast early, stable later
    for k in ("speed", "amplitude", "hue", "wobble"):
        ctx[k] = round(float(ctx.get(k, BASE[k])) * (1 - rate) + float(target[k]) * rate, 4)
    ctx["lines"] = int(target["lines"])
    data["contexts"][key] = ctx
    data["events"] = int(data.get("events", 0)) + 1
    data["recent"] = ([{"mood": mood, "source": source, "at": int(time.time())}]
                      + list(data.get("recent", [])))[:20]
    _save(data)
    return state()


def state() -> dict:
    data = _load()
    recent = list(data.get("recent") or [])
    last = recent[0] if recent else {}
    key = f"{last.get('source', 'nix-agent-2')}:{last.get('mood', 'idle')}"
    ctx = data["contexts"].get(key, dict(BASE))
    mood = str(last.get("mood") or "idle")
    params = {k: float(ctx.get(k, BASE[k])) for k in ("speed", "amplitude", "hue", "wobble")}
    params["lines"] = int(ctx.get("lines", BASE["lines"]))
    return {
        "ok": True,
        "params": params,
        "mood": mood,
        "source": str(last.get("source") or "nix-agent-2"),
        "confidence": round(min(1.0, int(ctx.get("n", 0)) / 12), 2),
        "learned_events": int(data.get("events", 0)),
        "reason": ("learned from your interactions — "
                   + (mood if mood != "idle" else "calm idle waveform")),
    }


def reset() -> dict:
    _save({"contexts": {}, "events": 0, "recent": []})
    return state()
