"""The Blender exam: 119 questions written by Gemini, never trained on or tuned by. Run it once after a training is final.

    python tools/blender_exam.py            word search against the trained guide
    python tools/blender_exam.py --model    also the free model, alone and with the guide's five suggestions
"""
from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import blender_brain as bb  # noqa: E402

EXAM = bb.FOLDER.parent / "exams" / "blender_exam.json"


def asked_model(rows: list[dict], hints: list[list[dict]] | None) -> list[str]:
    import alpha_story
    import omni_swarm

    name = omni_swarm.free_model()
    lead = ("You are a Blender 5 expert. For each numbered question give the ONE identifier that answers it best: a node bl_idname (ShaderNodeEmission), a modifier or constraint type (ARRAY, TRACK_TO), "
            "a command module.name (mesh.subdivide), or a bpy.types name. " + ("Choose from the suggestions under each question when one of them fits. " if hints else "") + 'JSON only: {"1":"...","2":"..."}')

    def part(at: int) -> list[str]:
        text = "\n".join(f"{i + 1}. {r['q']}" + ("\n   suggestions: " + "; ".join(f"{e['id']} ({e['name']}: {e['about'][:70]})" for e in hints[at + i]) if hints else "") for i, r in enumerate(rows[at:at + 10]))
        for n in range(3):
            try:
                got = alpha_story._json(omni_swarm._post(omni_swarm.PROXY, {"model": name, "messages": [{"role": "system", "content": lead}, {"role": "user", "content": text}], "max_tokens": 2500, "temperature": 0}, 60).get("content"))
                if got:
                    return [str(got.get(str(i + 1), "")) for i in range(len(rows[at:at + 10]))]
            except Exception as exc:  # noqa: BLE001
                print("  again:", str(exc)[:80])
            time.sleep(4)
        return [""] * len(rows[at:at + 10])

    with ThreadPoolExecutor(4) as pool:
        return [a for p in pool.map(part, range(0, len(rows), 10)) for a in p]


def main() -> None:
    rows = json.loads(EXAM.read_text(encoding="utf-8"))["questions"]
    ids = {e["id"]: i for i, e in enumerate(bb.entries())}
    right = np.array([ids[r["a"]] for r in rows])
    arabic = np.array([any("\u0600" <= c <= "\u06ff" for c in r["q"]) for r in rows])
    plain = bb._count([bb.words_of(e) for e in bb.entries()])
    ways = {"word search": np.stack([bb._share(r["q"], plain) for r in rows]), "trained guide": np.stack([bb._scores(r["q"], bb._read(r["q"])) for r in rows])}
    print(f"{len(rows)} questions ({(~arabic).sum()} English, {arabic.sum()} Arabic), {len(ids)} parts to choose from; right first / in 3 / in 5 / in 10")
    for name, said in ways.items():
        for who, some in (("all", slice(None)), ("English", ~arabic), ("Arabic", arabic)):
            print(f"  {name}, {who}:", *bb._first(said[some], right[some], (1, 3, 5, 10)).values())
    if "--model" in sys.argv:
        hints = [[bb.entries()[i] for i in np.argsort(-s)[:5]] for s in ways["trained guide"]]
        for name, hint in (("free model alone", None), ("free model with the guide", hints)):
            said = asked_model(rows, hint)
            hit = np.array([(e := bb.named(a)) is not None and e["id"] == r["a"] for a, r in zip(said, rows)])
            real = sum(bb.named(a) is not None for a in said)
            print(f"  {name}: {hit.sum()} right (English {hit[~arabic].sum()}, Arabic {hit[arabic].sum()}), {real} answers exist in this Blender, {sum(not a for a in said)} empty")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
