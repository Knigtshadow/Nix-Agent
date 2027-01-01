"""Promotion gate for Orion Coder: score the held-out briefs, then compare a later model brief by brief.

    python tools/brain_gate.py save      freeze what is in use as the baseline
    python tools/brain_gate.py compare   score what is in use now against that baseline

A brief is a win when the new model gets more of its heads right than before, a loss when it gets fewer.
Promote only when wins beat losses with an exact two-sided sign (McNemar) p under 0.05, and no single head
is significantly worse. These briefs are never trained on by coder_brain_lab.
"""
from __future__ import annotations

import json
import sys
from math import comb
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coder_brain as brain  # noqa: E402
import coder_brain_schema as schema  # noqa: E402

BASELINE = schema.ROOT / "data" / "coder_brain" / "baseline_eval.json"
HELD = schema.ROOT / "data" / "models" / "coder-runs" / "held.json"


def p_value(wins: int, losses: int) -> float:
    n = wins + losses
    return 1.0 if not n else min(1.0, 2 * sum(comb(n, k) for k in range(min(wins, losses) + 1)) / 2 ** n)


def verdict(before: dict, after: dict) -> dict:
    """before and after are {brief: {head: right or not}} over the same briefs."""
    if set(before) != set(after):
        raise ValueError("the held-out briefs changed; save a new baseline first")
    gap = [sum(after[t].values()) - sum(before[t].values()) for t in before]
    wins, losses = sum(g > 0 for g in gap), sum(g < 0 for g in gap)
    worse = []
    for h in sorted({h for marks in before.values() for h in marks}):
        up = sum(after[t].get(h, False) and not before[t].get(h, False) for t in before)
        down = sum(before[t].get(h, False) and not after[t].get(h, False) for t in before)
        if down > up and p_value(up, down) < 0.05:
            worse.append(h)
    p = p_value(wins, losses)
    return {"wins": wins, "losses": losses, "p": round(p, 4), "worse_heads": worse,
            "promote": wins > losses and p < 0.05 and not worse}


def score() -> dict:
    held = set(json.loads(HELD.read_text(encoding="utf-8")))
    out = {}
    for row in brain.examples():
        if row["text"] in held and row.get("lang"):
            said = brain.predict(row["text"])
            out[row["text"]] = {h: said[h][0][0] == row[h] for h in brain.HEADS if row.get(h) and said.get(h)}
    return out


def shares(marks: dict) -> dict:
    heads = {h: [m[h] for m in marks.values() if h in m] for h in brain.HEADS}
    out = {h: round(sum(v) / len(v), 3) for h, v in heads.items() if v}
    return {"briefs": len(marks), **out, "all_heads": round(sum(all(m.values()) for m in marks.values()) / len(marks), 3)}


def main(cmd: str) -> None:
    if cmd == "save":
        marks = score()
        BASELINE.parent.mkdir(parents=True, exist_ok=True)
        BASELINE.write_text(json.dumps({"models": brain.manifest(), "marks": marks}, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps(shares(marks), indent=2))
    elif cmd == "compare":
        if not BASELINE.is_file():
            sys.exit("no baseline yet: run  python tools/brain_gate.py save")
        marks = score()
        print(json.dumps({**shares(marks), **verdict(json.loads(BASELINE.read_text(encoding="utf-8"))["marks"], marks)}, indent=2))
    else:
        print(__doc__)


if __name__ == "__main__":
    main((sys.argv + [""])[1])
