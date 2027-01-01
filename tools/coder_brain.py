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
TRAINING = ("briefs_a",)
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
_ARABIC = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ئ": "ي", "ؤ": "و", "ة": "ه", "ـ": None})
_TOKEN = re.compile(r"[a-z0-9_+#.\u0621-\u064a]+")
_PREFIX = re.compile(r"^(?:وال|بال|كال|فال|لل|ال)(?=.{3})")
_lock, _reader_lock = threading.Lock(), threading.Lock()
_loaded: tuple[float, dict] | None = None
_reader: tuple | None = None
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

    saved: dict[str, np.ndarray] = {"rare": rare, "seeds": np.array(SEEDS, np.float32), "heat": np.array(1.0, np.float32)}
    for s in range(SEEDS):
        torch.manual_seed(s + 7)
        lin = torch.nn.Linear(WIDE, HIDDEN)
        heads = torch.nn.ModuleDict({h: torch.nn.Linear(HIDDEN, len(labels)) for h, labels in HEADS.items()})
        opt = torch.optim.AdamW(list(lin.parameters()) + list(heads.parameters()), lr=1.5e-2, weight_decay=1e-4)
        for _ in range(rounds):
            h_act = torch.relu(lin(Xt))
            loss = torch.zeros(())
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
    return saved


def train() -> dict:
    rows = examples()
    saved = fit(rows)
    temp = MODEL.with_suffix(".tmp.npz")
    np.savez_compressed(temp, **saved)
    os.replace(temp, MODEL)
    global _loaded
    _loaded = None
    return {"examples": len(rows), "model_mb": round(MODEL.stat().st_size / 1e6, 2)}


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
    p = predict(text)
    if not p:
        return "Orion Coder model not trained yet. Run: python tools/coder_brain.py train"
    best = {h: p[h][0] for h in HEADS}
    job, job_c = best["job"]
    kind, kind_c = best["kind"]
    stack, _ = best["stack"]
    pattern, _ = best["pattern"]
    risk, _ = best["risk"]
    verify, _ = best["verify"]
    tool, _ = best["tool"]
    return "\n".join([
        "## Orion Coder: engineering plan",
        f"- **Job:** `{job}` ({job_c:.0%}) — {schema.JOBS[job]}",
        f"- **Kind:** `{kind}` ({kind_c:.0%}) — {schema.KINDS[kind]}",
        f"- **Stack:** `{stack}` — {schema.STACKS[stack]}",
        f"- **Primary Pattern:** `{pattern}` — {schema.PATTERNS[pattern]}",
        f"- **Risk:** `{risk}` | **Verify:** `{verify}` | **Tool Chain:** `{tool}`",
        "### Dependency-Node Protocol",
        "1. Map callers, imports, schemas, and tests before editing.",
        "2. Apply minimal surgical diff preserving existing contracts.",
        f"3. Run `{verify}` and report exact verified outputs.",
    ])


SECRET = re.compile(r"(?i)\b(?:sk|pk|ghp|xox[a-z]|AIza|AKIA)[-_A-Za-z0-9]{12,}|(?:password|passwd|api[ _-]?key|token|باسورد|كلمة السر)\s*[:=]\s*\S+|(?:\d[ -]?){13,19}")


def learn(job: str, brief: str, **extra) -> str:
    clean = tidy(brief)
    all_vals = [str(job), clean] + [str(v) for v in extra.values() if v]
    if any(SECRET.search(v) for v in all_vals):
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
    elif cmd == "test":
        print(json.dumps(test(), indent=2))
    elif cmd == "advise" and rest:
        print(advise(" ".join(rest)))
    elif cmd == "find" and rest:
        print(find(" ".join(rest)))
    elif cmd == "learn" and len(rest) >= 2:
        learn(rest[0], " ".join(rest[1:]))
        print("saved correction")
    else:
        print(__doc__)
