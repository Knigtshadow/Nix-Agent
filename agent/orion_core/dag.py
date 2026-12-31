"""Step DAG: cycle-checked validation and topological layering for parallel execution."""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Callable


@dataclass
class Step:
    id: str
    title: str
    fn: Callable
    deps: tuple = ()
    needs_approval: bool = False
    optional: bool = False


def validate(steps: list[Step]):
    ids = {s.id for s in steps}
    if len(ids) != len(steps):
        raise ValueError("duplicate step ids")
    for s in steps:
        for d in s.deps:
            if d not in ids:
                raise ValueError(f"step {s.id} depends on unknown step {d}")
    layers(steps)       # raises on cycle


def layers(steps: list[Step]) -> list[list[Step]]:
    remaining = {s.id: s for s in steps}; done: set[str] = set(); out = []
    while remaining:
        ready = sorted([s for s in remaining.values() if set(s.deps) <= done], key=lambda s: s.id)
        if not ready:
            raise ValueError("cycle detected in step graph")
        out.append(ready)
        for s in ready:
            done.add(s.id); remaining.pop(s.id)
    return out
