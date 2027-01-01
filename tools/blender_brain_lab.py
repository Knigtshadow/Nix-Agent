"""Training workshop for Alpha's Blender reader (not needed to use it).

    python tools/blender_brain_lab.py train [rounds]     teach the small language model: a question lands on the part of Blender that answers it
    python tools/blender_brain_lab.py build              trim, compress, check and put it in place, then train the rest (blender_brain.learn); needs the onnx package (.cache/train-env has it)

It starts from the pinned base model that is already on this PC (motion_brain_lab.BASE); nothing is downloaded. The exam file is never opened here.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import blender_brain as bb  # noqa: E402
import motion_brain_lab as lab  # noqa: E402

RUN = bb.FOLDER.parents[2] / "data" / "blender_brain"
DOC, ASK = 48, 40   # words read of a part and of a question
FIXED = 4   # the lowest layers hold general language: kept as they are, which is also a third quicker


def encode(net, tokens, texts: list[str], lead: str, longest: int, size: int = 128) -> np.ndarray:
    import torch

    codes = [tokens.encode(lead + t).ids[:longest] for t in texts]
    order, out = np.argsort([len(c) for c in codes]), np.zeros((len(codes), 384), np.float32)
    net.eval()
    with torch.no_grad():
        for i in range(0, len(order), size):
            part = order[i:i + size]
            ids, mask = lab.pad([codes[k] for k in part])
            out[part] = meaning(net, torch.from_numpy(ids), torch.from_numpy(mask)).numpy()
    return out


def meaning(net, ids, mask):
    import torch

    deep = net(ids, mask)
    m = mask.unsqueeze(-1).to(deep.dtype)
    return torch.nn.functional.normalize((deep * m).sum(1) / m.sum(1), dim=1)


def train(rounds: int = 3, batch: int = 96) -> None:
    import torch

    lab.check_base()
    RUN.mkdir(parents=True, exist_ok=True)
    torch.manual_seed(7)
    torch.set_num_threads(lab.threads())
    rng, tokens, net = np.random.default_rng(7), lab.reader_tokens(lab.BASE / "tokenizer.json"), lab.body()
    parts = bb.entries()
    docs = [bb.words_of(e) for e in parts]
    at = {e["id"]: i for i, e in enumerate(parts)}
    asked = {at[k]: qs for k, v in bb.questions().items() if k in at and len(qs := [q for lang in ("en", "ar") for q in v.get(lang, []) if not bb.kept_back(q)]) > 1}
    ids_of = np.array(sorted(asked))
    often = bb.common()
    weight = np.array([1 + max(0, often[i]) * 3 for i in ids_of])   # what people need most is seen most
    for name, p in net.named_parameters():
        p.requires_grad = not name.startswith(("embeddings.", *(f"encoder.layer.{i}." for i in range(FIXED))))
    step = torch.optim.AdamW([p for p in net.parameters() if p.requires_grad], lr=6e-5, weight_decay=.01)
    steps = rounds * sum(map(len, asked.values())) // (2 * batch)
    plan = torch.optim.lr_scheduler.LambdaLR(step, lambda s: min(1, (s + 1) / 40) * max(.03, 1 - s / steps))
    began, loss_seen, near = time.time(), 0.0, None
    print(f"{len(ids_of)} parts, {sum(map(len, asked.values()))} questions, {steps} steps", flush=True)
    for s in range(steps):
        if s % 130 == 0:   # which parts are easily mistaken for each other, as the model sees them now
            seen = encode(net, tokens, [docs[i] for i in ids_of], "passage: ", DOC)
            like = seen @ seen.T
            np.fill_diagonal(like, -1)
            near = np.argsort(-like, axis=1)[:, :8]
        first = rng.choice(len(ids_of), batch // 3, replace=False, p=weight / weight.sum())
        pick = list(dict.fromkeys([int(x) for f in first for x in (f, *rng.choice(near[f], 2, replace=False))]))
        rows = [(docs[ids_of[i]], *rng.choice(len(asked[ids_of[i]]), 2, replace=False), ids_of[i]) for i in pick]
        texts = [("passage: " + d, DOC) for d, *_ in rows]
        for k in (1, 2):
            texts += [("query: " + lab.spoil(asked[r[3]][r[k]], rng), ASK) for r in rows]
        net.train()
        vectors = []
        for part in (texts[:len(rows)], texts[len(rows):]):
            ids, mask = lab.pad([tokens.encode(t).ids[:n] for t, n in part])
            vectors.append(meaning(net, torch.from_numpy(ids), torch.from_numpy(mask)))
        d, q = vectors
        goal, n = torch.arange(len(rows)), len(rows)
        a, b = q[:n], q[n:]
        ce = torch.nn.functional.cross_entropy
        loss = (ce(a @ d.T / .04, goal) + ce(b @ d.T / .04, goal) + .5 * ce(d @ a.T / .04, goal) + .5 * ce(a @ b.T / .04, goal)) / 3
        step.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_([p for p in net.parameters() if p.requires_grad], 1.0)
        step.step()
        plan.step()
        loss_seen += float(loss.detach())
        if s % 20 == 19:
            print(f"step {s + 1} of {steps}, loss {loss_seen / 20:.3f}, {time.time() - began:.0f} s", flush=True)
            loss_seen = 0.0
        if s % 130 == 129:
            torch.save(net.state_dict(), RUN / "reader.pt")
    torch.save(net.state_dict(), RUN / "reader.pt")
    print("finished", round(time.time() - began), "s", flush=True)


def build() -> None:
    """The taught network as one small file, used only if it reads like the large one."""
    import torch

    net = lab.body()
    net.load_state_dict(torch.load(RUN / "reader.pt", weights_only=True))
    parts = {e["id"]: bb.words_of(e) for e in bb.entries()}
    test = [r for r in json.loads((bb.FOLDER / "practice.json").read_text(encoding="utf-8")) if r["a"] in parts]
    kept = [{"q": q, "a": k} for k, v in bb.questions().items() if k in parts for lang in ("en", "ar") for q in v.get(lang, []) if bb.kept_back(q)]
    test += kept[:: max(1, len(kept) // 400)]
    some, wanted = [r["q"] for r in test], sorted({r["a"] for r in test})
    right = np.array([wanted.index(r["a"]) for r in test])

    class Reader(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.body = net

        def forward(self, input_ids, attention_mask):
            return meaning(self.body, input_ids, attention_mask)

    making = RUN / "making"
    making.mkdir(exist_ok=True)
    words = lab.trim(Reader(), making)
    tokens = lab.reader_tokens(words)
    ids, mask = lab.pad([tokens.encode("query: " + t).ids for t in some[:2]])
    flexible, whole = {0: "rows", 1: "length"}, making / "float32.onnx"
    with torch.no_grad():
        torch.onnx.export(Reader().eval(), (torch.from_numpy(ids), torch.from_numpy(mask)), str(whole), input_names=["input_ids", "attention_mask"], output_names=["meaning"],
                          dynamic_axes={"input_ids": flexible, "attention_mask": flexible, "meaning": {0: "rows"}}, opset_version=17, dynamo=False)
    forms = []
    for kind, path in lab.quantize(whole, making).items():
        try:
            got = bb.Reader(path, words)
            began = time.time()
            asked = np.stack([got.read("query: " + t) for t in some])
            ms = (time.time() - began) / len(some) * 1000
            hits = bb._first(asked @ np.stack([got.read("passage: " + parts[k]) for k in wanted]).T, right)
        except Exception as exc:  # noqa: BLE001 — some forms need a newer onnxruntime
            print(kind, "does not run:", str(exc)[:120])
            continue
        size = path.stat().st_size / 1e6
        forms.append({"form": kind, "megabytes": round(size), "ms": round(ms, 1), "right": hits})
        print(forms[-1], flush=True)
    whole_one = forms[0]["right"]   # the smallest and quickest that answers as well as the whole one, give or take one in a hundred
    good = [f for f in forms if all(f["right"][k] >= whole_one[k] - .01 * len(some) for k in whole_one)]
    chosen = min(good, key=lambda f: f["megabytes"] + 5 * f["ms"])
    path = making / f"{chosen['form']}.onnx"
    for source, target in ((path, bb.READER), (words, bb.TOKENS)):
        temp = target.with_suffix(".tmp")
        temp.write_bytes(source.read_bytes())
        os.replace(temp, target)
    bb.CARD.write_text(json.dumps({**chosen, "of": len(some), "whole_one": whole_one, "reader": lab.digest(bb.READER), "tokens": lab.digest(bb.TOKENS)}, indent=1), encoding="utf-8")
    print("in place:", bb.CARD.read_text(encoding="utf-8"))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    what = sys.argv[1:] or ["help"]
    if what[0] == "train":
        train(int(what[1]) if len(what) > 1 else 3)
    elif what[0] == "build":
        build()
        print(json.dumps(bb.learn(), indent=1))
    else:
        print(__doc__)
