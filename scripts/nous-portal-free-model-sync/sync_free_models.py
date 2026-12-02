#!/usr/bin/env python3
"""Keep OpenCode's `nous-portal` provider in sync with the free models served
by the local Nous Portal OpenAI-compatible proxy.

The proxy at http://127.0.0.1:8645/v1/models is the source of truth. Any free
model it exposes is merged into ~/.config/opencode/opencode.json under
providers["nous-portal"]["models"]. OpenCode hot-reloads the config on save,
so no restart is needed.

Run once:
    python3 sync_free_models.py --once
Run continuously (checks every 6 hours by default):
    python3 sync_free_models.py --loop
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG = Path(
    os.environ.get(
        "OPENCODE_CONFIG", os.path.expanduser("~/.config/opencode/opencode.json")
    )
)
ENDPOINT = os.environ.get("NOUS_MODELS_URL", "http://127.0.0.1:8645/v1/models")
PROVIDER = os.environ.get("NOUS_PROVIDER_KEY", "nous-portal")
DEFAULT_INTERVAL = 6 * 60 * 60  # 6 hours
LOG = HERE / "sync.log"
PIDFILE = HERE / "sync.pid"

_stop = False


def log(msg: str) -> None:
    line = f"[{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}] {msg}"
    print(line, flush=True)
    try:
        with LOG.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def is_free(model: dict) -> bool:
    pricing = model.get("pricing") or {}
    prompt = str(pricing.get("prompt", ""))
    completion = str(pricing.get("completion", ""))
    return (
        prompt == "0" and completion == "0"
    ) or str(model.get("id", "")).endswith(":free")


def model_key(model_id: str) -> str:
    """Short, stable config key: 'upstage/solar-mini4:free' -> 'solar-mini4'."""
    base = model_id.split(":")[0].split("/")[-1]
    return re.sub(r"[^A-Za-z0-9._-]", "-", base)


def fetch_free_models() -> dict[str, dict]:
    with urllib.request.urlopen(ENDPOINT, timeout=15) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    data = payload.get("data", []) if isinstance(payload, dict) else payload

    models: dict[str, dict] = {}
    for m in data:
        if not isinstance(m, dict) or not is_free(m):
            continue
        model_id = m.get("id")
        if not model_id:
            continue
        key = model_key(model_id)
        if key in models:  # collision: qualify with provider slug
            prefix = model_id.split("/")[0] if "/" in model_id else "model"
            key = f"{prefix}-{key}"
        entry: dict = {"modelID": model_id}
        name = m.get("name") or model_id
        if "(free" not in name.lower():
            name = f"{name} (free)"
        entry["name"] = name
        ctx = m.get("context_length")
        if isinstance(ctx, (int, float)) and ctx > 0:
            entry["limit"] = {"context": int(ctx)}
        models[key] = entry
    return models


def atomic_write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode if path.exists() else 0o644
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def sync_once() -> tuple[list[str], int]:
    """Merge free models into the OpenCode config. Returns (added keys, total)."""
    if not CONFIG.exists():
        raise FileNotFoundError(f"OpenCode config not found: {CONFIG}")

    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    provider = (cfg.get("providers") or {}).get(PROVIDER)
    if provider is None:
        raise KeyError(f"No provider '{PROVIDER}' in {CONFIG}")

    existing = provider.setdefault("models", {})
    free = fetch_free_models()

    added: list[str] = []
    updated: list[str] = []
    for key, entry in free.items():
        if key not in existing:
            existing[key] = entry
            added.append(key)
            continue
        # Fill in only missing details on an existing entry; never overwrite
        # user customisations such as a hand-edited name or limit.
        cur = existing[key]
        if isinstance(cur, dict):
            for field in ("modelID", "name", "limit"):
                if field not in cur and field in entry:
                    cur[field] = entry[field]
                    updated.append(key)

    # Keep the default model valid if it points at a missing nous-portal model.
    current_model = cfg.get("model", "")
    prefix = f"{PROVIDER}/"
    if current_model.startswith(prefix) and current_model[len(prefix) :] not in existing:
        if existing:
            cfg["model"] = prefix + next(iter(existing))
            log(f"Default model was stale; switched to {cfg['model']}")

    if added or updated:
        atomic_write_json(CONFIG, cfg)

    return added, len(existing)


def run_loop(interval: int) -> None:
    PIDFILE.write_text(str(os.getpid()), encoding="utf-8")
    log(f"Free-model sync daemon started (pid={os.getpid()}, interval={interval}s)")
    while not _stop:
        try:
            added, total = sync_once()
            if added:
                log(f"Added {len(added)} free model(s): {', '.join(added)}")
            else:
                log(f"No new free models (tracking {total}).")
        except Exception as exc:  # noqa: BLE001 - keep the daemon alive
            log(f"ERROR: {type(exc).__name__}: {exc}")
        for _ in range(interval):
            if _stop:
                break
            time.sleep(1)
    try:
        PIDFILE.unlink(missing_ok=True)
    finally:
        log("Free-model sync daemon stopped")


def _handle_stop(signum, _frame) -> None:
    global _stop
    _stop = True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="check once and exit")
    mode.add_argument("--loop", action="store_true", help="check forever on a schedule")
    parser.add_argument(
        "--interval",
        type=int,
        default=int(os.environ.get("NOUS_FREE_SYNC_INTERVAL", DEFAULT_INTERVAL)),
        help="seconds between checks in --loop mode (default: 21600)",
    )
    args = parser.parse_args()

    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    if args.loop:
        run_loop(max(60, args.interval))
        return 0

    try:
        added, total = sync_once()
    except Exception as exc:  # noqa: BLE001
        log(f"ERROR: {type(exc).__name__}: {exc}")
        return 1
    if added:
        log(f"Added {len(added)} free model(s): {', '.join(added)}")
    else:
        log(f"No new free models (tracking {total}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
