"""Orion Coder, Orion's software engineering brain: a dual-reader model (Arabic + English) that reads a coding request,
classifies the job, task kind, tech stack, engineering pattern, risk level, verification mode, and tool sequence,
then returns concrete dependency-node and tool-calling guidance from .orion/brain/coder/.

Two readers vote, mirroring Orion Alpha (tools/motion_brain.py):
  - Light reader (model.npz, NumPy): learns user corrections in seconds.
  - Deep reader (reader.onnx, quantized multilingual-e5-small): SHA-256 verified via manifest.json.

    python tools/coder_brain.py advise "fix a race condition in the electron IPC bridge"
    python tools/coder_brain.py find "dependency"
    python tools/coder_brain.py train
    python tools/coder_brain.py test
    python tools/coder_brain.py learn fix_bug "the brief"
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import threading
import unicodedata
import zipfile
import zlib
from pathlib import Path

import numpy as np

try:
    import coder_brain_schema as schema
except ImportError:
    from tools import coder_brain_schema as schema

MODEL = schema.FOLDER / "model.npz"
LEARNED = Path(os.environ.get("ORION_CODER_LEARNED") or schema.ROOT / "data" / "coder_brain" / "learned.jsonl")
READER, READER_TOKENS, MANIFEST = (schema.FOLDER / n for n in ("reader.onnx", "reader_tokens.json", "manifest.json"))
TRAINING = ("briefs_a", "briefs_b", "briefs_none")   # briefs_none: greetings, everyday questions and video wishes, which are not code
TESTS = ("briefs_test",)
WIDE, HIDDEN, SEEDS = 1 << 14, 96, 3
LONGEST = 4000
PROMPT = "query: "
HEADS = {
    "job": tuple(schema.JOBS),
    "kind": tuple(schema.KINDS),
    "stack": tuple(schema.STACKS),
    "pattern": tuple(schema.PATTERNS),
    "risk": schema.RISKS,
    "verify": schema.VERIFIES,
    "tool": schema.TOOLS,
}
SURE = 0.45
CODE = 0.35         # under this chance of being about code, Orion Coder says nothing; a missed request costs more than a needless plan
_ARABIC = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ئ": "ي", "ؤ": "و", "ة": "ه", "ـ": None})
_TOKEN = re.compile(r"[a-z0-9_+#.\u0621-\u064a]+")
_PREFIX = re.compile(r"^(?:وال|بال|كال|فال|لل|ال)(?=.{3})")
_lock, _reader_lock = threading.Lock(), threading.Lock()
_loaded: tuple[float, dict] | None = None
_reader: tuple | None = None
_door: tuple | None = None
_ideas: tuple[Path, dict[str, list[str]]] | None = None


def tidy(text: str) -> str:
    text = "".join(c if unicodedata.category(c) not in ("Cc", "Cf") else " " for c in str(text)[:LONGEST])
    return re.sub(r"\s+", " ", text).strip()


def tokens(text: str) -> list[str]:
    text = "".join(c for c in unicodedata.normalize("NFKD", str(text).lower().translate(_ARABIC)) if not unicodedata.combining(c))
    return [_PREFIX.sub("", w) for w in _TOKEN.findall(text.translate(_ARABIC))]


def _concepts() -> dict[str, list[str]]:
    global _ideas
    if _ideas is None or _ideas[0] != schema.FOLDER:
        try:
            found = schema.load("concepts")["concepts"]
            _ideas = (schema.FOLDER, {k: [w for x in v["en"] + v["ar"] for w in tokens(x)] for k, v in found.items()})
        except (OSError, ValueError, KeyError, TypeError):
            _ideas = (schema.FOLDER, {})
    return _ideas[1]


def ideas(words: list[str]) -> set[str]:
    return {name for name, starts in _concepts().items() if any(w == s or (len(s) >= 4 and w.startswith(s)) for w in words for s in starts)}


def features(text: str) -> dict[int, float]:
    words, found = tokens(text), {}

    def add(kind: str, piece: str, weight: float):
        at = zlib.crc32(f"{kind}:{piece}".encode()) % WIDE
        found[at] = found.get(at, 0.0) + weight

    for a, b in zip(words, words[1:]):
        add("2", f"{a} {b}", 0.7)
    for idea in ideas(words):
        add("i", idea, 12.0)
    for word in words:
        add("1", word, 1.0)
        edged = f"<{word}>"
        for n in (3, 4, 5):
            for i in range(len(edged) - n + 1):
                add("c", edged[i:i + n], 0.1)
    return found


def vector(text: str, rare: np.ndarray) -> np.ndarray:
    out = np.zeros(WIDE, np.float32)
    for at, count in features(text).items():
        out[at] = np.sqrt(count) * rare[at]
    size = float(np.linalg.norm(out))
    return out / size if size else out


def _soft(x: np.ndarray) -> np.ndarray:
    e = np.exp(x - x.max())
    return e / e.sum()


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def manifest() -> dict:
    try:
        found = json.loads(MANIFEST.read_text(encoding="utf-8"))
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


def write_manifest(more: dict) -> None:
    temp = MANIFEST.with_suffix(".tmp")
    temp.write_text(json.dumps(manifest() | more, indent=1), encoding="utf-8")
    os.replace(temp, MANIFEST)


def fits(model: dict) -> bool:
    try:
        return model["rare"].shape == (WIDE,) and all(
            model[f"{h}{s}"].shape == (HIDDEN, len(labels)) and np.isfinite(model[f"{h}{s}"]).all()
            for h, labels in HEADS.items() for s in range(int(model["seeds"]))
        )
    except (KeyError, ValueError, TypeError):
        return False


def _model() -> dict | None:
    global _loaded
    try:
        stamp = MODEL.stat().st_mtime
    except OSError:
        return None
    with _lock:
        if _loaded is None or _loaded[0] != stamp:
            try:
                if (want := manifest().get(MODEL.name)) and want != digest(MODEL):
                    print("coder brain: the light reader does not match its manifest, so it is not used", file=sys.stderr)
                    return None
                with np.load(MODEL, allow_pickle=False) as data:
                    found = {k: data[k].astype(np.float32) for k in data.files}
            except (OSError, ValueError, EOFError, zipfile.BadZipFile):
                return None
            if not fits(found):
                return None
            _loaded = (stamp, found)
        return _loaded[1]


def reader() -> tuple:
    global _reader
    if _reader is None:
        with _reader_lock:
            if _reader is None:
                _reader = _open_reader()
    return _reader


def _open_reader() -> tuple:
    if os.environ.get("ORION_CODER_READER") == "0" or not READER.is_file():
        return ()
    try:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        card = manifest()
        if card.get("heads") != {h: len(x) for h, x in HEADS.items()} or any(digest(p) != card.get(p.name) for p in (READER, READER_TOKENS)):
            return ()
        words = Tokenizer.from_file(str(READER_TOKENS))
        if hasattr(words, "no_padding"):
            words.no_padding()
        words.enable_truncation(128)
        how = ort.SessionOptions()
        how.intra_op_num_threads = min(4, os.cpu_count() or 1)
        how.log_severity_level = 3
        return ort.InferenceSession(str(READER), how, providers=["CPUExecutionProvider"]), words, card
    except Exception:  # noqa: BLE001
        return ()


def deep(text: str) -> tuple[np.ndarray, dict[str, np.ndarray]] | None:
    ready, text = reader(), tidy(text)
    if not ready or not text:
        return None
    session, words, card = ready
    ids = np.array([words.encode(PROMPT + text).ids], np.int64)
    meaning, said = session.run(None, {"input_ids": ids, "attention_mask": np.ones_like(ids)})
    if not np.isfinite(said).all():
        return None
    out, at = {}, 0
    for head, labels in HEADS.items():
        out[head] = _soft(said[0, at:at + len(labels)] * float(card.get("heat", 1.0)))
        at += len(labels)
    return meaning[0], out


def light(text: str, model: dict | None = None) -> dict[str, np.ndarray]:
    model = model or _model()
    x = vector(tidy(text), model["rare"]) if model else np.zeros(1)
    if not x.any():
        return {}
    on = np.flatnonzero(x)
    return {
        head: np.mean(
            [_soft((np.maximum(x[on] @ model[f"in{s}"][on] + model[f"inb{s}"], 0) @ model[f"{head}{s}"] + model[f"{head}b{s}"]) * model["heat"])
             for s in range(int(model["seeds"]))],
            axis=0,
        )
        for head in HEADS
    }


def mix(a: dict[str, np.ndarray], b: dict[str, np.ndarray], share: float) -> dict[str, np.ndarray]:
    if not a or not b:
        return a or b
    out = {h: np.exp((1 - share) * np.log(a[h] + 1e-6) + share * np.log(b[h] + 1e-6)) for h in HEADS}
    return {h: x / x.sum() for h, x in out.items()}


def _gate() -> tuple[np.ndarray, float] | None:
    """What tells code from other talk by its meaning. It belongs to one reader: with another one it would be nonsense."""
    global _door
    path = MODEL.with_name("code_gate.npz")
    try:
        stamp = (path, path.stat().st_mtime, manifest().get(READER.name))
        if _door is None or _door[0] != stamp:
            with np.load(path, allow_pickle=False) as data:
                right = str(data["reader"]) == stamp[2] and np.isfinite(data["weight"]).all()
                _door = (stamp, (data["weight"].astype(np.float32), float(data["bias"])) if right else None)
        return _door[1]
    except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile):
        return None


def train_gate() -> dict:
    """Teach code from other talk on what the deep reader makes of each message. Run again whenever the reader changes."""
    if not reader():
        raise ValueError("the deep reader is not in use")
    rows = [r for r in examples() if r.get("lang")]
    seen = [deep(r["text"])[0] for r in rows]
    X, y = np.stack(seen).astype(np.float64), np.array([float(r.get("code", True)) for r in rows])
    learn = np.array([not watched(r) for r in rows])
    if not 0 < y[learn].sum() < learn.sum():
        raise ValueError("both messages about code and others are needed")
    middle = X[learn].mean(0)
    A, t = X[learn] - middle, y[learn]
    each = np.where(t > 0, .5 / t.sum(), .5 / (1 - t).sum())   # both sides count the same
    w, b, pull = np.zeros(A.shape[1]), 0.0, 1e-4
    for _ in range(60):   # Newton's way: the answer is the same every time
        p = 1 / (1 + np.exp(-np.clip(A @ w + b, -30, 30)))
        err, curve = each * (p - t), each * p * (1 - p) + 1e-9
        full = np.hstack([A, np.ones((len(A), 1))])
        step = np.linalg.solve(full.T @ (full * curve[:, None]) + np.diag([pull] * len(w) + [1e-9]), np.append(A.T @ err + pull * w, err.sum()))
        w, b = w - step[:-1], b - step[-1]
        if abs(step).max() < 1e-7:
            break
    path = MODEL.with_name("code_gate.npz")
    temp = path.with_suffix(f".{os.getpid()}.tmp.npz")
    np.savez_compressed(temp, weight=w.astype(np.float32), bias=np.array(b - middle @ w, np.float32), reader=np.array(manifest()[READER.name]))
    os.replace(temp, path)
    out = {"examples": int(learn.sum())}
    for name, side in (("code_heard", 1), ("other_talk_left_alone", 0)):
        part = [r for r, k, c in zip(rows, learn, y) if not k and c == side]
        out[name] = f"{sum((about_code(r['text']) >= CODE) == bool(side) for r in part)} of {len(part)}"
    return out


def about_code(text: str, model: dict | None = None) -> float:
    """The chance that this is about code at all. 1 when the model in use was made before it was taught that."""
    if model is None and (door := _gate()) and (read := deep(text)):
        return float(1 / (1 + np.exp(-np.clip(read[0] @ door[0] + door[1], -30, 30))))
    model = model or _model()
    if not model or "code0" not in model:
        return 1.0
    x = vector(tidy(text), model["rare"])
    on = np.flatnonzero(x)
    if not len(on):
        return 0.0
    said = [np.maximum(x[on] @ model[f"in{s}"][on] + model[f"inb{s}"], 0) @ model[f"code{s}"][:, 0] + model[f"codeb{s}"][0] for s in range(int(model["seeds"]))]
    return float(1 / (1 + np.exp(-np.clip(np.mean(said), -30, 30))))


def predict(text: str, model: dict | None = None) -> dict[str, list[tuple[str, float]]]:
    chance = light(text, model)
    if model is None and (read := deep(text)):
        _, said = read
        card = manifest()
        chance = mix(chance, said, float(card.get("share", 0.7)))
    return {head: [(HEADS[head][i], float(x[i])) for i in np.argsort(-x)] for head, x in chance.items()}


def examples(files: tuple[str, ...] = TRAINING) -> list[dict]:
    rows: list[dict] = []
    for name in files:
        path = schema.FOLDER / f"{name}.json"
        if path.is_file():
            for b in json.loads(path.read_text(encoding="utf-8")).get("briefs", []):
                rows.append({**b, "weight": float(b.get("weight", 1.0))})
    if LEARNED.is_file():
        for line in LEARNED.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append({**json.loads(line), "weight": 3.0})
    return rows


def _targets(rows: list[dict]) -> dict[str, np.ndarray]:
    out = {}
    for h, labels in HEADS.items():
        y = np.zeros((len(rows), len(labels)), np.float32)
        for i, r in enumerate(rows):
            if r.get(h) in labels:
                y[i, labels.index(r[h])] = 1.0
        out[h] = y
    return out


def fit(rows: list[dict], rounds: int = 45) -> dict:
    import torch

    docs = [features(tidy(r["text"])) for r in rows]
    df = np.zeros(WIDE, np.float32)
    for d in docs:
        for at in d:
            df[at] += 1.0
    rare = np.log((len(rows) + 1.0) / (df + 1.0)).astype(np.float32) + 1.0
    X = np.stack([vector(tidy(r["text"]), rare) for r in rows])
    ys = {h: torch.from_numpy(y) for h, y in _targets(rows).items()}
    w = torch.tensor([float(r.get("weight", 1.0)) for r in rows])
    Xt = torch.from_numpy(X)
    code = torch.tensor([float(r.get("code", True)) for r in rows])
    even = (len(rows) - code.sum()) / code.sum() if 0 < code.sum() < len(rows) else None   # both sides count the same

    saved: dict[str, np.ndarray] = {"rare": rare, "seeds": np.array(SEEDS, np.float32), "heat": np.array(1.0, np.float32)}
    for s in range(SEEDS):
        torch.manual_seed(s + 7)
        lin = torch.nn.Linear(WIDE, HIDDEN)
        heads = torch.nn.ModuleDict({h: torch.nn.Linear(HIDDEN, len(labels)) for h, labels in HEADS.items()})
        gate = torch.nn.Linear(HIDDEN, 1)
        opt = torch.optim.AdamW([*lin.parameters(), *heads.parameters(), *gate.parameters()], lr=1.5e-2, weight_decay=1e-4)
        for _ in range(rounds):
            h_act = torch.relu(lin(Xt))
            loss = torch.nn.functional.binary_cross_entropy_with_logits(gate(h_act)[:, 0], code, pos_weight=even) if even else torch.zeros(())
            for h_name in HEADS:
                y = ys[h_name]
                mask = y.sum(1) > 0
                if mask.any():
                    logp = torch.log_softmax(heads[h_name](h_act[mask]), dim=1)
                    loss = loss + (-(y[mask] * logp).sum(1) * w[mask]).mean()
            opt.zero_grad()
            loss.backward()
            opt.step()
        saved[f"in{s}"] = lin.weight.detach().numpy().T.astype(np.float16)
        saved[f"inb{s}"] = lin.bias.detach().numpy().astype(np.float16)
        for h_name in HEADS:
            saved[f"{h_name}{s}"] = heads[h_name].weight.detach().numpy().T.astype(np.float16)
            saved[f"{h_name}b{s}"] = heads[h_name].bias.detach().numpy().astype(np.float16)
        if even is not None:
            saved[f"code{s}"], saved[f"codeb{s}"] = (x.detach().numpy().T.astype(np.float16) for x in (gate.weight, gate.bias))
    return saved


def watched(row: dict) -> bool:
    """One fresh brief in six is never taught, so a new model can be compared with the old one without touching the exam.

    briefs_a says each thing three times in nearly the same words, so its briefs cannot be used to judge."""
    return bool(row.get("fresh")) and zlib.crc32(row["text"].encode()) % 6 == 0


def right(rows: list[dict], model: dict) -> float:
    """The share of labels the light reader gets right."""
    said = [(r, predict(r["text"], model)) for r in rows]
    marks = [p[h][0][0] == r[h] for r, p in said for h in HEADS if r.get(h) and p.get(h)]
    return round(sum(marks) / len(marks), 3) if marks else 0.0


def train() -> dict:
    """Train and save. A new model that is clearly worse on the watched briefs than the one in use is thrown away."""
    global _loaded
    rows = examples()
    watch, rows = [r for r in rows if watched(r)], [r for r in rows if not watched(r)]
    if not rows:
        raise ValueError("there are no training briefs in .orion/brain/coder")
    saved = fit(rows) | {"watched": np.array(1)}
    report = {"examples": len(rows), "watched": len(watch), "right": right(watch, saved)}
    old = _model()
    report["compared"] = bool(watch and old and "watched" in old)   # an older model had been taught these, so it cannot be compared
    if report["compared"] and (before := right(watch, old)) > report["right"] + 0.04:
        return {**report, "saved": False, "why": f"the model in use gets {before} of the watched briefs right"}
    temp = MODEL.with_suffix(f".{os.getpid()}.tmp.npz")
    np.savez_compressed(temp, **saved)
    write_manifest({MODEL.name: digest(temp)})   # first, so a stop in between leaves a model that is refused, never one that is unchecked
    os.replace(temp, MODEL)
    _loaded = None
    return {**report, "saved": True, "model_mb": round(MODEL.stat().st_size / 1e6, 2)}


def test() -> dict:
    rows = examples(TESTS)
    if not rows:
        return {"briefs": 0}
    hits = {h: 0 for h in HEADS}
    totals = {h: 0 for h in HEADS}
    top3_kind = 0
    for r in rows:
        p = predict(r["text"])
        for h in HEADS:
            if r.get(h) and p.get(h):
                totals[h] += 1
                if p[h][0][0] == r[h]:
                    hits[h] += 1
        if r.get("kind") and p.get("kind") and r["kind"] in [k for k, _ in p["kind"][:3]]:
            top3_kind += 1
    out = {"briefs": len(rows)}
    for h in HEADS:
        if totals[h]:
            out[h] = round(hits[h] / totals[h], 3)
    if totals["kind"]:
        out["kind_top3"] = round(top3_kind / totals["kind"], 3)
    return out


def find(query: str) -> str:
    q = set(tokens(query))
    topics = schema.load("know_a").get("topics", [])
    scored = []
    for t in topics:
        blob = " ".join([t["id"], t["name"], t["when"], " ".join(t["how"])])
        score = len(q & set(tokens(blob)))
        if score:
            scored.append((score, t))
    scored.sort(key=lambda x: -x[0])
    if not scored:
        return f"No Orion Coder topic matched '{query}'."
    lines = []
    for _, t in scored[:3]:
        lines.append(f"### {t['name']} ({t['area']})\nWhen: {t['when']}\nSteps:\n" + "\n".join(f"- {s}" for s in t["how"]))
    return "\n\n".join(lines)


def advise(text: str) -> str:
    """A plan for a coding message; nothing for one that is not about code."""
    if about_code(text) < CODE:
        return ""
    p = predict(text)
    if not p:
        return "Orion Coder model not trained yet. Run: python tools/coder_brain.py train"
    best = {h: p[h][0] for h in HEADS}
    job, job_c = best["job"]
    kind, kind_c = best["kind"]
    stack, stack_c = best["stack"]
    pattern, _ = best["pattern"]
    risk, _ = best["risk"]
    verify, _ = best["verify"]
    tool, _ = best["tool"]
    return "\n".join([
        "## Orion Coder: engineering plan",
        f"- **Job:** `{job}` ({job_c:.0%}) — {schema.JOBS[job]}",
        f"- **Kind:** `{kind}` ({kind_c:.0%}) — {schema.KINDS[kind]}",
        f"- **Stack:** `{stack}` — {schema.STACKS[stack]}" if stack_c >= SURE else "- **Stack:** not clear from the message; go by the project's own files.",
        f"- **Primary Pattern:** `{pattern}` — {schema.PATTERNS[pattern]}",
        f"- **Risk:** `{risk}` | **Verify:** `{verify}` | **Tool Chain:** `{tool}`",
        "### Dependency-Node Protocol",
        "1. Map callers, imports, schemas, and tests before editing.",
        "2. Apply minimal surgical diff preserving existing contracts.",
        f"3. Run `{verify}` and report exact verified outputs.",
    ])


def holds_secret(text: str) -> bool:
    try:
        from security_fortress import spans
    except ImportError:
        from tools.security_fortress import spans
    return bool(spans(text))




def learn(job: str, brief: str, **extra) -> str:
    clean = tidy(brief)
    all_vals = [str(job), clean] + [str(v) for v in extra.values() if v]
    if any(holds_secret(v) for v in all_vals):
        return "Refused to save correction: possible secret or credential detected."
    LEARNED.parent.mkdir(parents=True, exist_ok=True)
    rec = {"text": clean, "job": job, **{k: v for k, v in extra.items() if v}}
    with LEARNED.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return "Saved correction to Orion Coder."


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    cmd = (sys.argv + [""])[1]
    rest = sys.argv[2:]
    if cmd == "train":
        print(json.dumps(train(), indent=2))
    elif cmd == "gate":
        print(json.dumps(train_gate(), indent=2))
    elif cmd == "test":
        print(json.dumps(test(), indent=2))
    elif cmd == "advise" and rest:
        print(advise(" ".join(rest)))
    elif cmd == "find" and rest:
        print(find(" ".join(rest)))
    elif cmd == "learn" and len(rest) >= 2:
        print(learn(rest[0], " ".join(rest[1:])))
    else:
        print(__doc__)
