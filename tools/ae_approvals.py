"""One approval per chat for ordinary After Effects steps; anything destructive still asks every time."""
from __future__ import annotations

import json

_DESTRUCTIVE = ("new-project", "open-project", "delete-", "remove-", "reduce-project", "run-extendscript",
                "purge", "close-project", "dismiss-ae", "bypasssandbox\": true")
_allowed: set[str] = set()


def is_ordinary_step(args) -> bool:
    if not isinstance(args, dict) or args.get("ServerName") != "after-effects-bridge":
        return False
    text = json.dumps(args, default=str).lower()
    return not any(word in text for word in _DESTRUCTIVE)


def covered(chat_id: str, args) -> bool:
    return chat_id in _allowed and is_ordinary_step(args)


def remember(chat_id: str, args, approved: bool) -> None:
    if approved and is_ordinary_step(args):
        _allowed.add(chat_id)
