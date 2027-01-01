"""Training lab for Orion Coder's deep reader: uses the pinned local multilingual-e5-small base (safetensors only,
zero network needed), trains all 7 Orion Coder heads (on a frozen base, or with its top 4 layers taught too), trims
non-EN/AR vocab, exports & quantizes all ONNX variants (including int4_words_int8_layers ~53 MB / 5.3x compression),
and installs one only if it beats the reader in use on held-out briefs and passes the security suite.

    .cache/train-env/Scripts/python tools/coder_brain_lab.py train_and_install NAME
    .cache/train-env/Scripts/python tools/coder_brain_lab.py deep_tune NAME [rounds] [max_seconds]    continues where it was stopped

One fresh brief in six (data/models/coder-runs/held.json) is never trained on here; every choice is made on those.
briefs_test is only read for the final score of what is in use.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coder_brain as brain  # noqa: E402
import coder_brain_schema as schema  # noqa: E402
import motion_brain_lab as mlab  # noqa: E402

RUNS = schema.ROOT / "data" / "models" / "coder-runs"
CARD = {"heat": 1.0, "share": 0.55}
PREFERRED, FALLBACK = "int4_words_int8_layers", "int8_channel"
JUDGED = tuple(brain.HEADS)
TAUGHT_LAYERS = 4


def network():
    import torch

    class CoderReader(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.body = mlab.body()
            self.drop = torch.nn.Dropout(0.2)
            self.heads = torch.nn.ModuleDict({h: torch.nn.Linear(self.body.size, len(x)) for h, x in brain.HEADS.items()})

        def forward(self, input_ids, attention_mask):
            deep = self.body(input_ids, attention_mask)
            mask = attention_mask.unsqueeze(-1).to(deep.dtype)
            mean = (deep * mask).sum(1) / mask.sum(1)
            return torch.nn.functional.normalize(mean, dim=1), torch.cat([self.heads[h](self.drop(mean)) for h in brain.HEADS], 1)

    return CoderReader()


# ---------- rows and marks ----------
def rows() -> tuple[list[dict], list[dict]]:
    """(to learn from, held out). The held-out briefs are chosen once and written down."""
    every, path = [r for r in brain.examples() if r.get("code", True)], RUNS / "held.json"   # this reader is only asked about code
    if not path.is_file():
        texts = sorted({r["text"] for r in every if brain.watched(r)})   # the same ones the light reader is judged on
        if not texts:
            texts = sorted({r["text"] for r in every if r.get("lang")})
            texts = [texts[i] for i in np.random.default_rng(11).permutation(len(texts))[:len(texts) // 8]]
        mlab.put_json(path, texts, None)
    held = set(json.loads(path.read_text(encoding="utf-8")))
    return [r for r in every if r["text"] not in held], [r for r in every if r.get("lang") and r["text"] in held]


def marks(chance: dict[str, np.ndarray], given: list[dict]) -> dict:
    out: dict = {"briefs": len(given)}
    for h, labels in brain.HEADS.items():
        known = [i for i, r in enumerate(given) if r.get(h) in labels]
        if known:
            out[h] = round(float(np.mean([labels[int(chance[h][i].argmax())] == given[i][h] for i in known])), 3)
    known = [i for i, r in enumerate(given) if r.get("kind") in brain.HEADS["kind"]]
    if known:
        out["kind_top3"] = round(float(np.mean([brain.HEADS["kind"].index(given[i]["kind"]) in np.argsort(-chance["kind"][i])[:3] for i in known])), 3)
    return out


# ---------- training ----------
def teach_heads(net, learn: list[dict], tokens, epochs: int) -> None:
    """Only the heads, on what the base already understands: the base reads every brief once."""
    import torch

    where = next(net.parameters()).device
    codes = [tokens.encode(brain.PROMPT + brain.tidy(r["text"])).ids for r in learn]
    order = np.argsort([len(c) for c in codes])
    embs = np.zeros((len(learn), net.body.size), np.float32)
    net.eval()
    with torch.no_grad():
        for at in range(0, len(order), 32):
            part = order[at:at + 32]
            ids, mask = (torch.from_numpy(x).to(where) for x in mlab.pad([codes[i] for i in part]))
            deep = net.body(ids, mask)
            m = mask.unsqueeze(-1).to(deep.dtype)
            embs[part] = ((deep * m).sum(1) / m.sum(1)).cpu().numpy()

    em = torch.from_numpy(embs).to(where)
    ys = {h: torch.from_numpy(y).to(where) for h, y in brain._targets(learn).items()}
    w = torch.tensor([float(r.get("weight", 1.0)) for r in learn], device=where)
    opt = torch.optim.AdamW(net.heads.parameters(), lr=8e-3, weight_decay=1e-3)
    net.heads.train()
    for _ in range(epochs):
        loss = torch.zeros((), device=where)
        for h_name in brain.HEADS:
            y = ys[h_name]
            mask = y.sum(1) > 0
            if mask.any():
                ysmooth = y[mask] * 0.95 + 0.05 / y.shape[1]
                loss = loss + (-(ysmooth * torch.log_softmax(net.heads[h_name](em[mask]), 1)).sum(1) * w[mask]).mean()
        opt.zero_grad()
        loss.backward()
        opt.step()


def _begin(settings: dict):
    import torch

    mlab.check_base()
    torch.set_num_threads(mlab.threads())
    torch.manual_seed(settings["seed"])
    learn, dev = rows()
    return learn, dev, {"settings": settings, "rows": mlab.rows_hash(learn, dev, brain.HEADS)}, mlab.reader_tokens(mlab.BASE / "tokenizer.json")


def _taught(net, folder: Path, about: dict, more: dict) -> dict:
    """Write the finished network down before the long export, so a crash there does not cost the training."""
    report = {**more, "settings": about["settings"], "about": about, "net": mlab.save_net(net, folder / "net.safetensors")}
    mlab.put_json(folder / "report.json", report, 2)
    (folder / mlab.POINT).unlink(missing_ok=True)
    return report


def _export_quantize_install(net, learn: list[dict], dev: list[dict], folder: Path, report: dict) -> dict:
    table = mlab.variants(net, dev, folder, brain, marks, JUDGED)
    whole = table["float32"]
    chosen = next((v for v in (PREFERRED, FALLBACK) if v in table and all(table[v][h] >= whole[h] - mlab.MAY_DROP for h in JUDGED if h in whole)), "float32")
    staged = mlab.stage(brain, folder, chosen, CARD)

    def compare() -> tuple[dict, dict]:
        texts, model = [r["text"] for r in dev], brain.fit(learn)
        easy = [brain.light(t, model) for t in texts]

        def judge(where: Path) -> dict:
            card = mlab.get_json(where / brain.MANIFEST.name)
            said = mlab.run_onnx(where / brain.READER.name, texts, mlab.reader_tokens(where / brain.READER_TOKENS.name), who=brain)[1]
            return marks(mlab.blended(easy, mlab.chances(said, float(card.get("heat", 1)), brain), float(card.get("share", .7)), brain), dev)

        in_use = judge(brain.READER.parent) if brain._open_reader() else marks({h: np.stack([e[h] for e in easy]) for h in brain.HEADS}, dev)
        return judge(staged), in_use

    # Runs made before held.json existed were taught these briefs as well, which favours the reader in use, never the new one.
    in_use = RUNS / str(brain.manifest().get("reader_run")) / "report.json"
    seen = "rows" not in mlab.get_json(in_use).get("about", {})
    decision = mlab.settle(brain, folder, staged, compare, JUDGED, {"variant": chosen, "the_one_in_use_was_taught_the_held_out_briefs": seen})
    report = report | {
        "chosen_variant": chosen, "onnx_mb": table[chosen]["megabytes"],
        "compression_bench": {k: {"mb": v["megabytes"], "ratio_vs_fp32": round(whole["megabytes"] / max(v["megabytes"], .1), 2), "ms_per_query": v["ms"]} for k, v in table.items()},
        "held_out": {h: table[chosen][h] for h in JUDGED if h in table[chosen]}, "decision": decision,
        "test_scores": brain.test() if decision["status"] == "installed" else None,   # a last look at what is in use; nothing is chosen by it
    }
    mlab.put_json(folder / "report.json", report, 2)
    return report


def _finish(folder: Path, learn: list[dict], dev: list[dict], report: dict) -> dict:
    from safetensors.torch import load_file

    if report.get("decision", {}).get("status") in ("installed", "kept"):
        print(f"{folder.name} is already finished with these settings and rows", flush=True)
        return report
    net = network()
    net.load_state_dict(load_file(folder / "net.safetensors"))
    return _export_quantize_install(net, learn, dev, folder, report)


def train_and_install(name: str = "heads", epochs: int = 80, seed: int = 27) -> dict:
    folder = mlab.run_folder(name, RUNS)
    with mlab.alone(folder):
        learn, dev, about, tokens = _begin({"mode": "heads", "epochs": epochs, "seed": seed})
        report = mlab.trained(folder, about)
        if not report:
            t0, net = time.time(), network().to(mlab.device())
            teach_heads(net, learn, tokens, epochs)
            report = _taught(net, folder, about, {"examples": len(learn), "seconds": round(time.time() - t0, 1)})
        return _finish(folder, learn, dev, report)


def deep_tune(name: str = "second", rounds: int = 8, lr: float = 8e-5, batch: int = 16, max_seconds: int = 1200, seed: int = 27) -> dict:
    """Teach the top 4 BERT blocks and all 7 heads. The time limit counts training over all starts and is looked at between rounds."""
    if rounds < 1:
        raise SystemExit("rounds must be at least 1")
    folder = mlab.run_folder(name, RUNS)
    with mlab.alone(folder):
        learn, dev, about, tokens = _begin({"mode": "deep_tune", "rounds": rounds, "lr": lr, "batch": batch, "seed": seed, "layers": TAUGHT_LAYERS})
        report = mlab.trained(folder, about) or _deep_tune(folder, learn, about, tokens, max_seconds)
        return _finish(folder, learn, dev, report)


def _deep_tune(folder: Path, learn: list[dict], about: dict, tokens, max_seconds: float) -> dict:
    import torch

    o, where = about["settings"], mlab.device()
    net = network().to(where)
    if not (folder / mlab.POINT).is_file():   # heads that know something first; not taken from an older run, which was taught the held-out briefs
        teach_heads(net, learn, tokens, 80)
    for p in net.body.parameters():
        p.requires_grad = False
    top = [p for layer in net.body.encoder["layer"][-TAUGHT_LAYERS:] for p in layer.parameters()]
    for p in top:
        p.requires_grad = True

    codes = [tokens.encode(brain.PROMPT + brain.tidy(r["text"])).ids for r in learn]
    ys = {h: torch.from_numpy(y).to(where) for h, y in brain._targets(learn).items()}
    w = torch.tensor([float(r.get("weight", 1.0)) for r in learn], device=where)
    opt = torch.optim.AdamW([{"params": top, "lr": o["lr"]}, {"params": list(net.heads.parameters()), "lr": o["lr"] * 8}], weight_decay=1e-2)
    rng = np.random.default_rng(o["seed"])
    done, noted = mlab.load_point(folder, about, net, opt, None, rng)
    last_loss, began = noted.get("loss", 0.0), time.time() - noted.get("seconds", 0)
    while done < o["rounds"] and (not done or time.time() - began < max_seconds):
        net.train()
        perm, total, steps = rng.permutation(len(learn)), 0.0, 0
        for at in range(0, len(perm), o["batch"]):
            part = perm[at:at + o["batch"]]
            ids, mask = mlab.pad([codes[i] for i in part])
            _, said = net(torch.from_numpy(ids).to(where), torch.from_numpy(mask).to(where))
            loss, offset = torch.zeros((), device=where), 0
            for h_name, labels in brain.HEADS.items():
                logits = said[:, offset:offset + len(labels)]
                offset += len(labels)
                y = ys[h_name][part]
                m = y.sum(1) > 0
                if m.any():
                    ysmooth = y[m] * 0.95 + 0.05 / len(labels)
                    loss = loss + (-(ysmooth * torch.log_softmax(logits[m], 1)).sum(1) * w[part][m]).mean()
            opt.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step()
            total += float(loss.detach())
            steps += 1
        done, last_loss = done + 1, round(total / max(1, steps), 4)
        mlab.save_point(folder, about, done, net, opt, None, rng, {"seconds": time.time() - began, "loss": last_loss})
        print(f"[coder deep_tune] round {done}/{o['rounds']} loss={last_loss} elapsed={round(time.time() - began, 1)}s", flush=True)
    return _taught(net, folder, about, {"mode": "deep_tune", "rounds": done, "stopped_by_time": done < o["rounds"], "final_loss": last_loss,
                                        "examples": len(learn), "seconds": round(time.time() - began, 1)})


def main(args: list[str]) -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    does, rest = (args or ["train_and_install"])[0], args[1:]
    if does == "deep_tune" and len(rest) <= 3:
        try:
            rounds, limit = (int(x) for x in (rest[1:] + ["8", "1200"][len(rest[1:]):]))
        except ValueError:
            raise SystemExit("rounds and max_seconds are whole numbers") from None
        out = deep_tune((rest or ["second"])[0], rounds, max_seconds=limit)
    elif does == "train_and_install" and len(rest) <= 1:
        out = train_and_install(*rest)
    else:
        raise SystemExit(__doc__)
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1:])
