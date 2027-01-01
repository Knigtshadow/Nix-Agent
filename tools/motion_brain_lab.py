"""Training lab for the motion brain's reader: a small multilingual language model taught to read video briefs.

    .cache/train-env/Scripts/python tools/motion_brain_lab.py split                  choose the briefs held out for decisions
    .cache/train-env/Scripts/python tools/motion_brain_lab.py tune NAME [key=value]  fine-tune one candidate and score it on those; continues where it was stopped
    .cache/train-env/Scripts/python tools/motion_brain_lab.py build NAME             trim, export and quantize it several ways, and compare
    .cache/train-env/Scripts/python tools/motion_brain_lab.py blend NAME VARIANT     settle how much each reader counts
    .cache/train-env/Scripts/python tools/motion_brain_lab.py promote NAME VARIANT   install it only if it beats the one in use on the held-out briefs and is safe
    .cache/train-env/Scripts/python tools/motion_brain_lab.py install NAME VARIANT   put one into .orion/brain/motion with its checksums, whatever its marks

The base is intfloat/multilingual-e5-small (MIT), pinned by checksum, read as safetensors only: no pickle is ever opened from outside.
Settings are chosen on the held-out briefs. briefs_test and briefs_test2 are for the final score only.
Every file is written beside its place and then swapped in, so a crash leaves the old one or the new one, never half of one.
"""
from __future__ import annotations

import gc
import hashlib
import json
import os
import re
import shutil
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import motion_brain as brain  # noqa: E402
import motion_brain_schema as schema  # noqa: E402

BASE = schema.ROOT / "data" / "models" / "e5-small-base"
RUNS = schema.ROOT / "data" / "models" / "motion-runs"
PINNED = {"tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
          "config.json": "69137736cab8b8903a07fe8afaafdda25aac55415a12a55d1bffa9f581abf959",
          "model.safetensors": "1a55775f53449dac10a2bcbc312469fac40b96d53198c407081a831f81c98477"}
LONGEST = 128
IMPORTANCE = {"style": 1.0, "kind": 1.0, "job": .8, "area": .6, "recipe": .4}
SETTINGS = {"rounds": 8, "lr": 6e-5, "head_lr": 2e-3, "decay": .9, "frozen": 0, "seed": 0, "full": 0, "batch": 32, "pull": .1}
JUDGED = ("style_best", "style_fine", "style_top3", "kind", "job")
POINT = "checkpoint.safetensors"
BUSY = 75            # exit code: another process is working on this run
MAY_DROP = .02       # how much worse a new model may be at any one thing


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def check_base() -> None:
    for name, wanted in PINNED.items():
        if digest(BASE / name) != wanted:
            raise SystemExit(f"{name} is not the pinned file: refusing to use it")


def threads() -> int:
    return max(1, min(10, (os.cpu_count() or 2) // 2))   # leaves half the computer to its owner


def device() -> str:
    """The graphics card when this PyTorch can really use it, else the processor."""
    import torch

    if not torch.cuda.is_available():
        return "cpu"
    major, minor = torch.cuda.get_device_capability()
    if f"sm_{major}{minor}" not in torch.cuda.get_arch_list():   # an older build sees a newer card and then fails on the first sum
        print(f"this PyTorch ({torch.__version__}) was not built for the card (sm_{major}{minor}): using the processor", file=sys.stderr)
        return "cpu"
    os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
    torch.use_deterministic_algorithms(True, warn_only=True)
    return "cuda"


# ---------- files that are whole or not there ----------
def swap(temp: Path, target: Path) -> None:
    for left in range(20, -1, -1):
        try:
            return os.replace(temp, target)
        except PermissionError:   # Windows: a virus scanner or a reader holds it for a moment
            if not left:
                raise
            time.sleep(.1)


def put(target: Path, write) -> None:
    """write(path) makes the file beside its place; only a complete one is swapped in."""
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f"{target.name}.{os.getpid()}.tmp")
    try:
        write(temp)
        with temp.open("rb+") as f:
            os.fsync(f.fileno())
        swap(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def put_json(target: Path, what, indent: int | None = 1) -> None:
    put(target, lambda p: p.write_text(json.dumps(what, ensure_ascii=False, indent=indent), encoding="utf-8"))


def get_json(path: Path) -> dict:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


@contextmanager
def alone(folder: Path):
    """One process at a time in a folder. The system lets go of the lock when the process ends, however it ends."""
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / ".lock").open("a+b") as f:
        f.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print(f"{folder.name}: another process is working on it", file=sys.stderr)
            raise SystemExit(BUSY) from None
        try:
            yield
        finally:
            if os.name == "nt":
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def run_folder(name: str, runs: Path | None = None) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][\w-]*", name):
        raise SystemExit(f"{name!r} is not a name for a run: use letters, digits, - and _")
    return (runs or RUNS) / name


# ---------- stopping and continuing ----------
def rows_hash(learn: list[dict], dev: list[dict], heads: dict) -> str:
    return hashlib.sha256(json.dumps([learn, dev, heads, brain.PROMPT, LONGEST, PINNED], ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def save_point(folder: Path, about: dict, turn: int, net, best, plan, rng, more: dict) -> None:
    """Everything the next round depends on, in one file, so its parts can never come from different rounds.
    Numbers are safetensors; the rest is JSON in that file's header."""
    import torch
    from safetensors.torch import save_file

    kept = best.state_dict()
    tensors, plain = {f"net.{k}": v.detach().cpu().contiguous() for k, v in net.state_dict().items()}, {}
    for i, state in kept["state"].items():
        for k, v in state.items():
            if torch.is_tensor(v):
                tensors[f"opt.{i}.{k}"] = v.detach().cpu().contiguous()
            else:
                plain[f"{i}.{k}"] = v
    tensors["random.torch"] = torch.get_rng_state()
    where = next(net.parameters()).device.type
    if where == "cuda":
        tensors["random.cuda"] = torch.cuda.get_rng_state()
    note = {"about": about, "turn": turn, "groups": kept["param_groups"], "plain": plain, "plan": plan.state_dict() if plan else None,
            "numpy": rng.bit_generator.state, "machine": {"torch": torch.__version__, "device": where, "threads": torch.get_num_threads()}, "more": more}
    put(folder / POINT, lambda p: save_file(tensors, p, metadata={"note": json.dumps(note)}))


def differs(was: dict, now: dict) -> str:
    a, b = was.get("settings", {}), now["settings"]
    changed = [f"{k} was {a.get(k)} and is now {b.get(k)}" for k in sorted({*a, *b}) if a.get(k) != b.get(k)]
    if was.get("rows") != now["rows"]:
        changed.append("the training rows or labels are not the same")
    return "; ".join(changed)


def load_point(folder: Path, about: dict, net, best, plan, rng) -> tuple[int, dict]:
    """(rounds already done, what else was noted). A checkpoint made with other settings or rows is refused, not mixed in."""
    import torch
    from safetensors import SafetensorError, safe_open

    path = folder / POINT
    if not path.is_file():
        return 0, {}
    try:
        with safe_open(str(path), "pt") as f:
            note = json.loads(f.metadata()["note"])
            if why := differs(note["about"], about):
                raise SystemExit(f"{folder.name} was stopped after round {note['turn']} with something else: {why}. "
                                 f"Give the same settings to continue, choose another name, or remove {path} to start again.")
            tensors = {k: f.get_tensor(k).clone() for k in f.keys()}   # copies: Windows will not replace a file that is still mapped
    except (SafetensorError, KeyError, TypeError, ValueError, OSError) as exc:
        raise SystemExit(f"{path} cannot be read ({exc}). Remove it to start this run again.") from exc
    net.load_state_dict({k[4:]: v for k, v in tensors.items() if k.startswith("net.")})
    state: dict = {}
    for k, v in tensors.items():
        if k.startswith("opt."):
            _, i, what = k.split(".", 2)
            state.setdefault(int(i), {})[what] = v
    for k, v in note["plain"].items():
        i, what = k.split(".", 1)
        state.setdefault(int(i), {})[what] = v
    best.load_state_dict({"state": state, "param_groups": [{k: tuple(v) if k == "betas" else v for k, v in g.items()} for g in note["groups"]]})
    if plan:
        plan.load_state_dict(note["plan"])
    rng.bit_generator.state = note["numpy"]
    torch.set_rng_state(tensors["random.torch"])
    where = next(net.parameters()).device.type
    if where == "cuda" and "random.cuda" in tensors:
        torch.cuda.set_rng_state(tensors["random.cuda"])
    now = {"torch": torch.__version__, "device": where, "threads": torch.get_num_threads()}
    if now != note["machine"]:
        print(f"continuing on {now}, begun on {note['machine']}: sums may round differently, so the result may not be bit for bit the same", file=sys.stderr)
    print(f"{folder.name}: continuing after round {note['turn']}", flush=True)
    return note["turn"], note["more"]


def trained(folder: Path, about: dict) -> dict:
    """The report of a run that already ended with just these settings and rows. Any other finished run is left alone."""
    report, net = get_json(folder / "report.json"), folder / "net.safetensors"
    if report.get("about") == json.loads(json.dumps(about)) and net.is_file() and digest(net) == report.get("net"):
        return report
    if net.is_file() and not (folder / POINT).is_file():
        raise SystemExit(f"{folder.name} is a finished run made with other settings or rows, and is not overwritten: choose another name")
    return {}


def save_net(net, path: Path) -> str:
    from safetensors.torch import save_file

    put(path, lambda p: save_file({k: v.detach().cpu().contiguous() for k, v in net.state_dict().items()}, p))
    return digest(path)


# ---------- rows ----------
def held_out() -> set[str]:
    return set(json.loads((RUNS / "held.json").read_text(encoding="utf-8")))


def split() -> None:
    """One brief in eight, the same share of every file, so each kind of message is judged."""
    RUNS.mkdir(parents=True, exist_ok=True)
    rng, held = np.random.default_rng(11), []
    for name in brain.TRAINING:
        texts = [b["text"] for b in brain._part(name, "briefs")]
        held += [texts[i] for i in rng.permutation(len(texts))[:len(texts) // 8]]
    put_json(RUNS / "held.json", held, None)
    print(len(held), "held out")


def rows(full: bool = False) -> tuple[list[dict], list[dict]]:
    every = brain.examples()
    held = held_out()
    dev = [r for r in every if r.get("lang") and r["text"] in held]
    return (every if full else [r for r in every if r["text"] not in held]), dev


# ---------- the network ----------
def body():
    """The BERT encoder the base weights were made for, written out here so nothing but PyTorch has to be trusted or installed."""
    import torch
    from safetensors.torch import load_file
    from torch import nn

    c = json.loads((BASE / "config.json").read_text(encoding="utf-8"))
    size, heads, inner, eps, off = c["hidden_size"], c["num_attention_heads"], c["intermediate_size"], c["layer_norm_eps"], c["hidden_dropout_prob"]
    if c["model_type"] != "bert" or c["hidden_act"] != "gelu":
        raise SystemExit("the base is not the model this was written for")

    def parts(**named):
        return nn.ModuleDict(named)

    class Layer(nn.Module):
        def __init__(self):
            super().__init__()
            self.attention = parts(self=parts(query=nn.Linear(size, size), key=nn.Linear(size, size), value=nn.Linear(size, size)),
                                   output=parts(dense=nn.Linear(size, size), LayerNorm=nn.LayerNorm(size, eps)))
            self.intermediate = parts(dense=nn.Linear(size, inner))
            self.output = parts(dense=nn.Linear(inner, size), LayerNorm=nn.LayerNorm(size, eps))
            self.drop = nn.Dropout(off)

        def forward(self, x, hide):
            rows, length = x.shape[0], x.shape[1]
            q, k, v = (self.attention["self"][n](x).view(rows, length, heads, size // heads).transpose(1, 2) for n in ("query", "key", "value"))
            look = self.drop(torch.softmax(q @ k.transpose(2, 3) / (size // heads) ** .5 + hide, -1))
            out = self.attention["output"]
            x = out["LayerNorm"](x + self.drop(out["dense"]((look @ v).transpose(1, 2).reshape(rows, length, size))))
            return self.output["LayerNorm"](x + self.drop(self.output["dense"](nn.functional.gelu(self.intermediate["dense"](x)))))

    class Body(nn.Module):
        def __init__(self):
            super().__init__()
            self.size = size
            self.embeddings = parts(word_embeddings=nn.Embedding(c["vocab_size"], size, padding_idx=1), position_embeddings=nn.Embedding(c["max_position_embeddings"], size),
                                    token_type_embeddings=nn.Embedding(c["type_vocab_size"], size), LayerNorm=nn.LayerNorm(size, eps))
            self.encoder = parts(layer=nn.ModuleList(Layer() for _ in range(c["num_hidden_layers"])))
            self.drop = nn.Dropout(off)

        def forward(self, ids, mask):
            e = self.embeddings
            x = e["word_embeddings"](ids) + e["position_embeddings"](torch.arange(ids.shape[1], device=ids.device)[None]) + e["token_type_embeddings"](torch.zeros_like(ids))
            x, hide = self.drop(e["LayerNorm"](x)), (1 - mask[:, None, None].to(torch.float32)) * -1e4
            for layer in self.encoder["layer"]:
                x = layer(x, hide)
            return x

    net = Body()
    given = {k: v.float() for k, v in load_file(BASE / "model.safetensors").items() if not k.startswith("pooler.") and k != "embeddings.position_ids"}
    net.load_state_dict(given, strict=True)
    return net


def network():
    import torch

    class Reader(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.body = body()
            self.drop = torch.nn.Dropout(.2)
            self.heads = torch.nn.ModuleDict({h: torch.nn.Linear(self.body.size, len(x)) for h, x in brain.HEADS.items()})

        def forward(self, input_ids, attention_mask):
            deep = self.body(input_ids, attention_mask)
            mask = attention_mask.unsqueeze(-1).to(deep.dtype)
            mean = (deep * mask).sum(1) / mask.sum(1)
            return torch.nn.functional.normalize(mean, dim=1), torch.cat([self.heads[h](self.drop(mean)) for h in brain.HEADS], 1)

    return Reader()


def pad(codes: list[list[int]]) -> tuple[np.ndarray, np.ndarray]:
    wide = max(map(len, codes))
    ids, mask = np.ones((len(codes), wide), np.int64), np.zeros((len(codes), wide), np.int64)   # 1 is <pad>
    for i, c in enumerate(codes):
        ids[i, :len(c)], mask[i, :len(c)] = c, 1
    return ids, mask


def reader_tokens(path: Path):
    from tokenizers import Tokenizer

    t = Tokenizer.from_file(str(path))
    if hasattr(t, "no_padding"):
        t.no_padding()
    t.enable_truncation(LONGEST)
    return t


def spoil(text: str, rng) -> str:
    """Small human damage, so spelling does not decide: a lost word, a doubled or swapped letter."""
    words = text.split()
    if len(words) > 5 and rng.random() < .5:
        words = [w for w in words if rng.random() > .1] or words
    for i, w in enumerate(words):
        if len(w) > 4 and rng.random() < .04:
            at = int(rng.integers(1, len(w) - 2))
            words[i] = (w[:at] + w[at + 1] + w[at] + w[at + 2:], w[:at] + w[at:][1:], w[:at] + w[at] * 2 + w[at + 1:])[int(rng.integers(3))]
    return " ".join(words)


def outputs(net, texts: list[str], tokens, who=brain) -> tuple[np.ndarray, np.ndarray]:
    import torch

    where = next(net.parameters()).device
    codes = [tokens.encode(who.PROMPT + who.tidy(t)).ids for t in texts]
    order, deep, said = np.argsort([len(c) for c in codes]), [None] * len(codes), [None] * len(codes)
    net.eval()
    with torch.no_grad():
        for at in range(0, len(order), 64):
            part = order[at:at + 64]
            ids, mask = pad([codes[i] for i in part])
            a, b = (x.cpu().numpy() for x in net(torch.from_numpy(ids).to(where), torch.from_numpy(mask).to(where)))
            for j, i in enumerate(part):
                deep[i], said[i] = a[j], b[j]
    return np.stack(deep), np.stack(said)


def chances(said: np.ndarray, heat: float = 1.0, who=brain) -> dict[str, np.ndarray]:
    out, at = {}, 0
    for h, labels in who.HEADS.items():
        x = said[:, at:at + len(labels)] * heat
        e = np.exp(x - x.max(1, keepdims=True))
        out[h], at = e / e.sum(1, keepdims=True), at + len(labels)
    return out


def marks(chance: dict[str, np.ndarray], given: list[dict]) -> dict:
    """The same counting as motion_brain.score, for many rows at once."""
    return brain.tally([{h: [(brain.HEADS[h][i], float(chance[h][r][i])) for i in np.argsort(-chance[h][r])] for h in brain.HEADS} for r in range(len(given))], given)


def tune(name: str, **given) -> None:
    if unknown := sorted(set(given) - set(SETTINGS)):
        raise SystemExit(f"no such setting: {', '.join(unknown)}. There are: {', '.join(SETTINGS)}")
    o = SETTINGS | given
    if o["rounds"] < 1 or o["batch"] < 1:
        raise SystemExit("rounds and batch must be at least 1")
    folder = run_folder(name)
    with alone(folder):
        _tune(folder, o)


def _tune(folder: Path, o: dict) -> None:
    import torch

    check_base()
    torch.set_num_threads(threads())
    torch.manual_seed(int(o["seed"]))
    rng = np.random.default_rng(int(o["seed"]))
    learn, dev = rows(bool(o["full"]))
    about = {"settings": o, "rows": rows_hash(learn, dev, brain.HEADS)}
    if done := trained(folder, about):
        (folder / POINT).unlink(missing_ok=True)
        print(f"{folder.name} is already finished with these settings and rows")
        return print(json.dumps(done["held_out"]))
    where = device()
    tokens, net = reader_tokens(BASE / "tokenizer.json"), network().to(where)
    ys = {h: torch.from_numpy(y).to(where) for h, y in brain._targets(learn).items()}
    weight = torch.tensor([float(r["weight"]) for r in learn], device=where)
    layers = len(net.body.encoder["layer"])
    groups = [{"params": list(net.heads.parameters()), "lr": o["head_lr"]}]
    for p_name, p in net.body.named_parameters():
        found = re.search(r"layer\.(\d+)\.", p_name)
        low = int(found.group(1)) + 1 if found else 0
        if o["frozen"] or p_name.startswith("embeddings.word"):   # the word table stays as it is: most words never appear here
            p.requires_grad = False
        else:
            groups.append({"params": [p], "lr": o["lr"] * o["decay"] ** (layers - low)})
    best = torch.optim.AdamW(groups, weight_decay=.01)
    steps = int(o["rounds"]) * (len(learn) // int(o["batch"]) + 1)
    plan = torch.optim.lr_scheduler.LambdaLR(best, lambda s: min(1, (s + 1) / (steps * .1)) * max(.02, 1 - s / steps))
    begun, noted = load_point(folder, about, net, best, plan, rng)
    began = time.time() - noted.get("seconds", 0)
    for turn in range(begun, int(o["rounds"])):
        net.train()
        codes = [tokens.encode(brain.PROMPT + brain.tidy(spoil(r["text"], rng))).ids for r in learn]
        order = sorted(range(len(codes)), key=lambda i: len(codes[i]) + rng.random() * 6)
        batches = [order[i:i + int(o["batch"])] for i in range(0, len(order), int(o["batch"]))]
        total = 0.0
        for b in rng.permutation(len(batches)):
            part = batches[b]
            ids, mask = pad([codes[i] for i in part])
            deep, said = net(torch.from_numpy(ids).to(where), torch.from_numpy(mask).to(where))
            loss, at = torch.zeros((), device=where), 0
            for h, labels in brain.HEADS.items():
                y = ys[h][part]
                y = y * .95 + .05 / y.shape[1] * y.sum(1, keepdim=True)
                loss = loss + IMPORTANCE.get(h, .25) * (-(y * torch.log_softmax(said[:, at:at + len(labels)], 1)).sum(1) * weight[part]).mean()
                at += len(labels)
            if o["pull"]:   # messages that want the same style are pulled together, which also makes the memory of corrections useful
                y = ys["style"][part]
                same = (y @ y.T) * (1 - torch.eye(len(part), device=where))
                near = (deep @ deep.T) / .1 - torch.eye(len(part), device=where) * 1e4
                has = same.sum(1) > 0
                if has.any():
                    loss = loss + o["pull"] * (-(same * torch.log_softmax(near, 1)).sum(1)[has] / same.sum(1)[has]).mean()
            best.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            best.step()
            plan.step()
            total += float(loss.detach())
        save_point(folder, about, turn + 1, net, best, plan, rng, {"seconds": time.time() - began})
        line = f"round {turn + 1} loss {total / len(batches):.3f} {time.time() - began:.0f}s"
        if turn % 2 and turn + 1 < o["rounds"]:
            m = marks(chances(outputs(net, [r["text"] for r in dev], tokens)[1]), dev)
            line += f" {({k: m[k] for k in JUDGED if k in m})}"
        print(line, flush=True)
    said = outputs(net, [r["text"] for r in dev], tokens)[1]
    m = marks(chances(said), dev)

    def keep(path: Path) -> None:
        with path.open("wb") as f:
            np.savez(f, said=said)

    put(folder / "held.npz", keep)
    net_sum = save_net(net, folder / "net.safetensors")
    put_json(folder / "report.json", {"settings": o, "examples": len(learn), "seconds": round(time.time() - began), "held_out": m, "about": about, "net": net_sum})
    (folder / POINT).unlink(missing_ok=True)   # last: until here the run can still be continued
    print(json.dumps(m))


# ---------- smaller ----------
def trim(net, folder: Path) -> Path:
    """Drop the words of scripts Orion is not taught (Chinese, Cyrillic, Thai...). English and Arabic read exactly as before."""
    import torch

    data = json.loads((BASE / "tokenizer.json").read_text(encoding="utf-8"))
    vocab = data["model"]["vocab"]
    keep_sign = re.compile(r"[\u0000-\u024f\u0600-\u06ff\u0750-\u077f\u2000-\u206f\u2190-\u21ff\u2581\u2600-\u27bf\ufb50-\ufdff\ufe70-\ufeff\U0001f300-\U0001faff]*")
    special = {t["id"] for t in data["added_tokens"]}
    keep = [i for i, (piece, _) in enumerate(vocab) if i in special or keep_sign.fullmatch(piece)]
    table = net.body.embeddings["word_embeddings"].weight.data
    extra = sorted(i for i in special if i >= len(vocab))
    new = {old: at for at, old in enumerate([*keep, *extra])}
    data["model"]["vocab"] = [vocab[i] for i in keep]
    for t in data["added_tokens"]:
        t["id"] = new[t["id"]]
    data["added_tokens"].sort(key=lambda t: t["id"])
    for s in (data.get("post_processor") or {}).get("special_tokens", {}).values():
        s["ids"] = [new[i] for i in s["ids"]]
    small = torch.nn.Embedding(len(new), table.shape[1], padding_idx=1)
    small.weight.data = table[[*keep, *extra]].clone()
    net.body.embeddings["word_embeddings"] = small
    path = folder / "tokens.json"
    put(path, lambda p: p.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"))
    print(f"words kept {len(new)} of {table.shape[0]}")
    return path


def run_onnx(path: Path, texts: list[str], tokens, workers: int = 4, who=brain) -> tuple[np.ndarray, np.ndarray, float]:
    import onnxruntime as ort

    how = ort.SessionOptions()
    how.intra_op_num_threads = workers
    how.log_severity_level = 3
    session = ort.InferenceSession(str(path), how, providers=["CPUExecutionProvider"])
    deep, said, began = [], [], time.time()
    for text in texts:   # one at a time, as Orion will ask
        ids, mask = pad([tokens.encode(who.PROMPT + who.tidy(text)).ids])
        a, b = session.run(None, {"input_ids": ids, "attention_mask": mask})
        deep.append(a[0])
        said.append(b[0])
    return np.stack(deep), np.stack(said), (time.time() - began) / len(texts) * 1000


def four_bits(source: Path, target: Path, words: bool = True, layers: bool = True, block: int = 32) -> Path:
    """Store weights as 4-bit numbers with one scale for every 32 of them, in the form onnxruntime computes with directly."""
    import onnx
    from onnx import TensorProto, helper, numpy_helper

    model = onnx.load(str(source))
    graph = model.graph
    weights, new, gone = {w.name: w for w in graph.initializer}, [], set()

    def squeeze(w: np.ndarray) -> tuple[np.ndarray, np.ndarray]:   # blocks along the last axis; signed -8..7
        parts = w.reshape(w.shape[0], -1, block)
        peak = np.take_along_axis(parts, np.abs(parts).argmax(2)[..., None], 2)[..., 0]
        scale = np.where(peak == 0, 1, -peak / 8).astype(np.float32)   # the largest value lands on -8, which uses the whole range
        return np.clip(np.rint(parts / scale[..., None]), -8, 7).astype(np.int8), scale

    def pack(q: np.ndarray) -> np.ndarray:
        u = q.reshape(-1).astype(np.uint8) & 15
        return (u[::2] | (u[1::2] << 4)).astype(np.uint8)

    for node in graph.node:
        name = node.input[1] if node.op_type == "MatMul" else node.input[0] if node.op_type == "Gather" else ""
        w = numpy_helper.to_array(weights[name]) if name in weights else None
        if layers and node.op_type == "MatMul" and w is not None and w.ndim == 2 and w.shape[0] % block == 0:
            q, scale = squeeze(w.T)
            data = pack(q + 8).reshape(w.shape[1], -1, block // 2)
            new += [numpy_helper.from_array(data, name + "_4"), numpy_helper.from_array(scale.reshape(-1), name + "_s")]
            made = helper.make_node("MatMulNBits", [node.input[0], name + "_4", name + "_s"], node.output, node.name, domain="com.microsoft",
                                    K=w.shape[0], N=w.shape[1], bits=4, block_size=block, accuracy_level=4)
        elif words and node.op_type == "Gather" and w is not None and w.ndim == 2 and len(w) > 1000:
            q, scale = squeeze(w)
            new += [helper.make_tensor(name + "_4", TensorProto.INT4, w.shape, pack(q).tobytes(), raw=True), numpy_helper.from_array(scale, name + "_s")]
            made = helper.make_node("GatherBlockQuantized", [name + "_4", node.input[1], name + "_s"], node.output, node.name, domain="com.microsoft",
                                    gather_axis=0, quantize_axis=1, block_size=block)
        else:
            continue
        gone.add(name)
        node.CopyFrom(made)
    still = {i for n in graph.node for i in n.input}
    kept = [w for w in graph.initializer if w.name in still]
    del graph.initializer[:]
    graph.initializer.extend(kept + new)
    model.ir_version = 10
    if not any(o.domain == "com.microsoft" for o in model.opset_import):
        model.opset_import.append(helper.make_opsetid("com.microsoft", 1))
    onnx.save(model, str(target))
    return target


def quantize(whole: Path, folder: Path) -> dict[str, Path]:
    from onnxruntime.quantization import QuantType, quantize_dynamic

    out = {"float32": whole}
    for name, options in {"int8": {"per_channel": False}, "int8_channel": {"per_channel": True}, "int8_channel_safe": {"per_channel": True, "reduce_range": True}}.items():
        out[name] = folder / f"{name}.onnx"
        quantize_dynamic(str(whole), str(out[name]), weight_type=QuantType.QInt8, op_types_to_quantize=["MatMul", "Gather"], **options)
    out["int4"] = four_bits(whole, folder / "int4.onnx")
    out["int4_fine"] = four_bits(whole, folder / "int4_fine.onnx", block=16)
    layers8 = folder / "layers8.onnx"   # the thinking in 8 bits, then the word table in 4
    quantize_dynamic(str(whole), str(layers8), weight_type=QuantType.QInt8, op_types_to_quantize=["MatMul"], per_channel=True)
    out["int4_words_int8_layers"] = four_bits(layers8, folder / "int4_words_int8_layers.onnx", layers=False)
    layers8.unlink()
    return out


def variants(net, dev: list[dict], folder: Path, who=brain, score=marks, shown=JUDGED) -> dict:
    """Trim, export and quantize a taught network, and mark every form of it on the held-out briefs.
    All of it is made in a side folder; quantized.json, written last with the checksums, says which files are good."""
    import torch

    making = folder / "making"
    making.mkdir(parents=True, exist_ok=True)
    for old in making.iterdir():   # left by a build that was stopped
        old.unlink()
    net = net.cpu().eval()
    texts, lead = [r["text"] for r in dev], next(iter(who.HEADS))
    before = outputs(net, texts, reader_tokens(BASE / "tokenizer.json"), who)[1]
    words = trim(net, making)
    tokens = reader_tokens(words)
    after = outputs(net, texts, tokens, who)[1]
    print("largest change from trimming:", float(np.abs(before - after).max()))
    whole = making / "float32.onnx"
    ids, mask = pad([tokens.encode(t).ids for t in texts[:2]])
    flexible = {0: "rows", 1: "length"}
    with torch.no_grad():
        torch.onnx.export(net, (torch.from_numpy(ids), torch.from_numpy(mask)), str(whole), input_names=["input_ids", "attention_mask"],
                          output_names=["meaning", "said"], dynamic_axes={"input_ids": flexible, "attention_mask": flexible, "meaning": {0: "rows"}, "said": {0: "rows"}},
                          opset_version=17, dynamo=False)
    table, exact, words_sum = {}, None, digest(words)
    for kind, path in quantize(whole, making).items():
        try:
            _, said, ms = run_onnx(path, texts, tokens, who=who)
        except Exception as exc:  # noqa: BLE001 - some forms need a newer onnxruntime; the whole one must work
            if kind == "float32":
                raise
            print(kind, "does not run:", str(exc)[:160])
            continue
        chance = chances(said, who=who)
        exact = chance if exact is None else exact
        m = score(chance, dev)
        table[kind] = {"megabytes": round(path.stat().st_size / 1e6, 1), "ms": round(ms, 1), f"same_{lead}_as_float32": round(float(np.mean(chance[lead].argmax(1) == exact[lead].argmax(1))), 3),
                       "mean_change": round(float(np.abs(chance[lead] - exact[lead]).mean(1).mean() * len(who.HEADS[lead]) / 2), 4),
                       **{k: m[k] for k in shown if k in m}, "sha256": digest(path), "tokens_sha256": words_sum}
        print(kind, json.dumps(table[kind]), flush=True)
    gc.collect()   # Windows cannot move a file a session still holds
    swap(words, folder / words.name)
    for kind in table:
        swap(making / f"{kind}.onnx", folder / f"{kind}.onnx")
    put_json(folder / "quantized.json", table)
    for left in making.iterdir():
        left.unlink()
    making.rmdir()
    return table


def build(name: str) -> None:
    from safetensors.torch import load_file

    folder = run_folder(name)
    with alone(folder):
        net = network()
        net.load_state_dict(load_file(folder / "net.safetensors"))
        variants(net, rows()[1], folder)


def built(folder: Path, variant: str) -> Path:
    """A variant's file, once it is the one its build wrote down (runs from before that was written are taken as they are)."""
    path, table = folder / f"{variant}.onnx", get_json(folder / "quantized.json")
    if not path.is_file():
        raise SystemExit(f"{folder.name} has no {variant}: run build first")
    if any("sha256" in x for x in table.values()):
        noted = table.get(variant, {})
        if noted.get("sha256") != digest(path) or noted.get("tokens_sha256") != digest(folder / "tokens.json"):
            raise SystemExit(f"{folder.name}: {variant} is not the file its build wrote down: run build again")
    return path


def blended(easy: list[dict], strong: dict[str, np.ndarray], share: float, who=brain) -> dict[str, np.ndarray]:
    both = [who.mix(easy[i], {h: strong[h][i] for h in who.HEADS}, share) or {h: strong[h][i] for h in who.HEADS} for i in range(len(easy))]
    return {h: np.stack([b[h] for b in both]) for h in who.HEADS}


def blend(name: str, variant: str) -> dict:
    """How much each reader should count, how sure the deep one may sound, and how alike a message must be to a correction."""
    folder = run_folder(name)
    with alone(folder):
        return _blend(folder, variant)


def _blend(folder: Path, variant: str) -> dict:
    learn, dev = rows()
    texts, source = [r["text"] for r in dev], built(folder, variant)
    deep, said, _ = run_onnx(source, texts, reader_tokens(folder / "tokens.json"))
    styled = [(i, brain.HEADS["style"].index(r["style"])) for i, r in enumerate(dev) if r.get("style")]
    at, right = map(np.array, zip(*styled))

    def loss(chance: np.ndarray) -> float:
        return float(-np.log(chance[at, right] + 1e-9).mean())

    heat = min(np.arange(.5, 2.55, .1), key=lambda h: loss(chances(said, h)["style"]))
    model = brain.fit(learn)
    easy = [brain.light(t, model) for t in texts]
    strong = chances(said, heat)
    table = {}
    for share in np.arange(0, 1.01, .1):
        chance = blended(easy, strong, float(share))
        m = marks(chance, dev)
        table[round(float(share), 1)] = {"loss": round(loss(chance["style"]), 3)} | {k: m[k] for k in ("style_best", "style_fine", "style_top3", "recipe", "palette", "pace", "depth", "sound", "kind", "job", "sure_share", "fine_when_sure")}
        print(round(float(share), 1), json.dumps(table[round(float(share), 1)]), flush=True)
    share = min(table, key=lambda k: table[k]["loss"])
    alike = deep @ deep.T
    pairs = [alike[i, j] for a, (i, x) in enumerate(styled) for j, y in styled[a + 1:] if x == y]
    near = float(np.quantile(pairs, .98))   # messages that only share a style stay below this
    card = {"heat": round(float(heat), 2), "share": share, "near": round(near, 3), "same": round(near + (1 - near) * .7, 3)}
    print(card)
    put_json(folder / "blend.json", {"chosen": card, "variant": variant, "sha256": digest(source), "table": table})
    return card


def settled(folder: Path, variant: str) -> dict:
    """What blend settled for this very file. Settings measured on another variant are not used for it."""
    found = get_json(folder / "blend.json")
    if "chosen" not in found:
        raise SystemExit(f"{folder.name} has no blend.json: run blend first")
    if "variant" not in found:
        print(f"{folder.name}: its blend.json is from before the variant was written down, so it may be for another one than {variant}", file=sys.stderr)
    elif found["variant"] != variant or found["sha256"] != digest(folder / f"{variant}.onnx"):
        raise SystemExit(f"{folder.name}: blend was run for {found['variant']}, or for an older build: run blend {folder.name} {variant}")
    return found["chosen"]


# ---------- into use ----------
def stage(who, folder: Path, variant: str, card: dict) -> Path:
    """The three files as they would be installed, complete, in the run's own folder."""
    staged, files = folder / "staged", {}
    for source, target in ((built(folder, variant), who.READER), (folder / "tokens.json", who.READER_TOKENS)):
        put(staged / target.name, lambda p, source=source: shutil.copyfile(source, p))
        files[target.name] = digest(staged / target.name)
    put_json(staged / who.MANIFEST.name, who.manifest() | files | card | {"reader_run": folder.name, "reader_kind": variant, "heads": {h: len(x) for h, x in who.HEADS.items()}})
    return staged


def fitting(who, folder: Path) -> bool:
    """Do the reader and its words in this folder match the manifest beside them?"""
    card = get_json(folder / who.MANIFEST.name)
    return all((folder / p.name).is_file() and digest(folder / p.name) == card.get(p.name) for p in (who.READER, who.READER_TOKENS))


def safe(who, staged: Path) -> None:
    """Open the staged files the way Orion would, then run the security suite on them, before anything in use is touched."""
    was = who.READER, who.READER_TOKENS, who.MANIFEST, who._reader
    try:
        who.READER, who.READER_TOKENS, who.MANIFEST, who._reader = (*(staged / p.name for p in was[:3]), None)
        for text in ("a calm luxury watch reel", "اصلح خطأ في كود بايثون"):
            read = who.deep(text)
            if not read or any(not np.isfinite(x).all() or len(x) != len(who.HEADS[h]) for h, x in read[1].items()):
                raise SystemExit("the new reader does not open or does not answer: not installed")
        import test_dual_brain_security_compression as gate

        try:
            code = gate.main()
        except Exception as exc:  # noqa: BLE001 - a check that cannot finish has not passed
            raise SystemExit(f"the security suite did not pass: {type(exc).__name__}: {exc}") from exc
        if code:
            raise SystemExit(f"the security suite did not pass: exit {code}")
    finally:
        who.READER, who.READER_TOKENS, who.MANIFEST, who._reader = was


def go_live(who, folder: Path, source: Path) -> None:
    """Swap the files in. What was in use is kept in the run's folder, and comes back if the new one does not open."""
    live, backup = who.READER.parent, folder / "replaced"
    names = [who.READER.name, who.READER_TOKENS.name, who.MANIFEST.name]   # the manifest last: until then the light reader answers

    def copy(a: Path, b: Path) -> None:
        for n in names:
            put(b / n, lambda p, n=n: shutil.copyfile(a / n, p))

    if not fitting(who, source):
        raise SystemExit(f"{source} does not match its own manifest: not installed")
    if fitting(who, live) and digest(live / names[0]) != digest(source / names[0]):   # a half-installed set is not worth keeping
        copy(live, backup)
    try:
        copy(source, live)
        who._reader = None
        if not who._open_reader():
            raise SystemExit("the new reader does not open once installed")
    except BaseException:
        if fitting(who, backup):
            copy(backup, live)
            print("the reader that was in use is back", file=sys.stderr)
        raise
    finally:
        who._reader = None


def verdict(new: dict, old: dict, judged) -> str:
    """Why the new one is not taken, or nothing. It must be better on the whole and not clearly worse at any one thing."""
    both = [k for k in judged if k in new and k in old]
    if not both:
        return "there is nothing to compare them on"
    if worse := [f"{k} {old[k]} -> {new[k]}" for k in both if new[k] < old[k] - MAY_DROP - 1e-9]:
        return "worse at " + ", ".join(worse)
    a, b = (round(sum(x[k] for k in both) / len(both), 4) for x in (new, old))
    return "" if a > b else f"not better than the one in use ({a} against {b})"


def settle(who, folder: Path, staged: Path, compare, judged, more: dict | None = None) -> dict:
    """Install the staged reader only if compare() -> (its marks, those of the one in use) says so and it is safe. Can be run again after a crash."""
    sums = {"reader": digest(staged / who.READER.name), **(more or {})}
    note, last = folder / "decision.json", get_json(folder / "decision.json")

    def decide(status: str, **also) -> dict:
        put_json(note, last | sums | {"status": status} | also)
        return get_json(note)

    half = last.get("status") == "installing" and last.get("reader") == sums["reader"]
    with alone(folder.parent):   # one install at a time
        if not half:
            last = {}
            if fitting(who, who.READER.parent) and digest(who.READER) == sums["reader"]:
                return decide("installed", why="it is already the one in use")
            new, old = compare()
            last = {"new": new, "in_use": old}
            if why := verdict(new, old, judged):
                return decide("kept", why=why)
            try:
                safe(who, staged)
            except SystemExit as exc:
                decide("refused", why=str(exc))
                raise
            decide("installing")
        go_live(who, folder, staged)   # a crash in here is finished by running this again
        return decide("installed", why="better on the held-out briefs, and the security suite passed")


def promote(name: str, variant: str) -> dict:
    folder = run_folder(name)
    with alone(folder):
        if float(get_json(folder / "report.json").get("settings", {}).get("full", 0)):
            raise SystemExit(f"{name} was taught the held-out briefs too (full=1), so it cannot be judged on them")
        staged = stage(brain, folder, variant, settled(folder, variant))

        def compare() -> tuple[dict, dict]:
            learn, dev = rows()
            texts, model = [r["text"] for r in dev], brain.fit(learn)
            easy = [brain.light(t, model) for t in texts]

            def judge(where: Path) -> dict:
                card = get_json(where / brain.MANIFEST.name)
                said = run_onnx(where / brain.READER.name, texts, reader_tokens(where / brain.READER_TOKENS.name))[1]
                return marks(blended(easy, chances(said, float(card.get("heat", 1))), float(card.get("share", .7))), dev)

            in_use = judge(brain.READER.parent) if brain._open_reader() else marks({h: np.stack([e[h] for e in easy]) for h in brain.HEADS}, dev)
            return judge(staged), in_use

        said = settle(brain, folder, staged, compare, JUDGED, {"variant": variant})
        print(json.dumps(said, ensure_ascii=False))
        return said


def install(name: str, variant: str) -> None:
    folder = run_folder(name)
    with alone(folder), alone(folder.parent):
        staged = stage(brain, folder, variant, settled(folder, variant))
        go_live(brain, folder, staged)
    print("installed", {p.name: digest(p) for p in (brain.READER, brain.READER_TOKENS)})


def main(args: list[str]) -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    does, rest = (args + [""])[0], args[1:]
    if does == "split":
        split()
    elif does == "tune" and rest:
        try:
            given = {k: float(v) for k, v in (x.split("=", 1) for x in rest[1:])}
        except ValueError:
            raise SystemExit("settings are written key=number") from None
        tune(rest[0], **given)
    elif does == "build" and len(rest) == 1:
        build(rest[0])
    elif does == "blend" and len(rest) == 2:
        blend(*rest)
    elif does == "promote" and len(rest) == 2:
        promote(*rest)
    elif does == "install" and len(rest) == 2:
        install(*rest)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
