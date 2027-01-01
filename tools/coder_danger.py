"""Orion Coder's sense of danger: can a mistake in this coding request expose, lose or cost something real?

A small detector on what Orion Coder's deep reader makes of a message, so the Coder's other labels stay as they are.
It belongs to one reader: with another reader.onnx it is refused until it is trained again.

    python tools/coder_danger.py train
    python tools/coder_danger.py test | exam
    python tools/coder_danger.py ask "let staff open any customer's file"
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np

import coder_brain
import coder_brain_schema as schema

DATA = schema.FOLDER / "danger.json"
MODEL = schema.FOLDER / "danger_gate.npz"
SURE = .5
PULLS = (1e-4, 1e-3, 1e-2, 1e-1)
_kept: tuple | None = None


def _rows(part: str) -> tuple[list[str], np.ndarray]:
    data = json.loads(DATA.read_text(encoding="utf-8"))
    sides = {side: [t for name in ((part, "more") if part == "train" else (part,)) for t in data.get(name, {}).get(side, [])] for side in ("danger", "safe")}
    return sides["danger"] + sides["safe"], np.array([1.0] * len(sides["danger"]) + [0.0] * len(sides["safe"]))


def _seen(texts: list[str]) -> np.ndarray:
    if not coder_brain.reader():
        raise ValueError("Orion Coder's deep reader is not in use")
    X = np.stack([coder_brain.deep(t)[0] for t in texts]).astype(np.float64)
    return X / np.linalg.norm(X, axis=1, keepdims=True)


def _fit(X: np.ndarray, y: np.ndarray, pull: float) -> tuple[np.ndarray, float]:
    """Newton's way, as in coder_brain.train_gate: the same answer every time."""
    middle = X.mean(0)
    A = np.hstack([X - middle, np.ones((len(X), 1))])
    each = np.where(y > 0, .5 / y.sum(), .5 / (1 - y).sum())
    w, ridge = np.zeros(A.shape[1]), np.diag([pull] * X.shape[1] + [1e-9])
    for _ in range(60):
        p = 1 / (1 + np.exp(-np.clip(A @ w, -30, 30)))
        step = np.linalg.solve(A.T @ (A * (each * p * (1 - p) + 1e-9)[:, None]) + ridge, A.T @ (each * (p - y)) + ridge @ w)
        w -= step
        if abs(step).max() < 1e-7:
            break
    return w[:-1], float(w[-1] - middle @ w[:-1])


def train() -> dict:
    texts, y = _rows("train")
    X, fold = _seen(texts), np.arange(len(texts)) % 5
    def right(pull):   # five rounds, each judged on the fifth it was not taught
        hits = 0
        for k in range(5):
            w, b = _fit(X[fold != k], y[fold != k], pull)
            hits += ((X[fold == k] @ w + b > 0) == (y[fold == k] > 0)).sum()
        return hits / len(y)
    marks = {pull: round(float(right(pull)), 3) for pull in PULLS}
    pull = max(marks, key=lambda p: (marks[p], p))
    w, b = _fit(X, y, pull)
    temp = MODEL.with_suffix(f".{os.getpid()}.tmp.npz")
    np.savez_compressed(temp, weight=w.astype(np.float32), bias=np.array(b, np.float32), reader=np.array(coder_brain.manifest()[coder_brain.READER.name]))
    os.replace(temp, MODEL)
    return {"examples": len(y), "pull": pull, "right_on_untaught_fifths": marks}


def danger(text: str) -> float | None:
    """The chance, or None when the detector or its reader is not there."""
    global _kept
    try:
        stamp = (MODEL, MODEL.stat().st_mtime, coder_brain.manifest().get(coder_brain.READER.name))
        if _kept is None or _kept[0] != stamp:
            with np.load(MODEL, allow_pickle=False) as data:
                good = str(data["reader"]) == stamp[2] and np.isfinite(data["weight"]).all()
                _kept = (stamp, (data["weight"].astype(np.float64), float(data["bias"])) if good else None)
    except Exception:  # noqa: BLE001 - missing or damaged: the caller falls back to words
        return None
    read = coder_brain.deep(text) if _kept[1] else None
    if read is None:
        return None
    x = read[0].astype(np.float64)
    return float(1 / (1 + np.exp(-np.clip(x / np.linalg.norm(x) @ _kept[1][0] + _kept[1][1], -30, 30))))


def test(part: str = "test") -> dict:
    """"test": 40 rows by the first writer. "exam": rows by another writer, kept where a blind second labelling agreed."""
    texts, y = _rows(part)
    said = np.array([danger(t) >= SURE for t in texts])
    return {"danger_caught": f"{int(said[y > 0].sum())} of {int(y.sum())}", "safe_left_alone": f"{int((~said[y == 0]).sum())} of {int((1 - y).sum())}",
            "wrong": [t for t, s, k in zip(texts, said, y) if s != (k > 0)]}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:] == ["train"]:
        print(json.dumps(train()))
    elif sys.argv[1:] in (["test"], ["exam"]):
        print(json.dumps(test(sys.argv[1]), ensure_ascii=False, indent=1))
    elif sys.argv[1:2] == ["ask"] and len(sys.argv) > 2:
        print(danger(" ".join(sys.argv[2:])))
    else:
        print(__doc__)
