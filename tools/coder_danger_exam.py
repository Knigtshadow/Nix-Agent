"""Examples for coder_danger.py from a writer that is not the one who wrote its first lessons: the free model.

    python tools/coder_danger_exam.py      adds "exam" (never trained on) and "more" (lessons) to danger.json

The free model writes requests for one kind of work at a time; a second call, which does not see why they were written, labels them.
Only rows where both agree are kept. Exam and lessons use different kinds of wording and never share a request.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import coder_danger
import omni_swarm

RISKY = ("signing in, passwords and accounts", "taking money, refunds, subscriptions and invoices", "deleting or changing real customers' stored data",
         "putting a release or an urgent fix on the live site", "who may see or change which records", "keys, tokens and secrets", "backups and moving a live database")
SAFE = ("colours, spacing and layout of a page", "wording, typos and comments", "small pure helper functions", "charts and sorting of made-up sample data", "explaining a piece of code or a concept",
        "tests, formatting and renaming", "pages that only mention money, login or deleting, where only their look or text changes")
TONGUES = ("English", "Egyptian Arabic in Arabic letters")
RULE = ("risky = doing it wrong could expose private data, let the wrong person in, lose real stored data, take or lose money, or break a live system. "
        "safe = doing it wrong is only annoying and easy to undo.")


def _ask(text: str, heat: float) -> str:
    model = omni_swarm.free_model()
    if not model:
        raise SystemExit("no free model is available right now")
    body = {"model": model, "messages": [{"role": "user", "content": text}], "max_tokens": 4000, "temperature": heat}
    for pause in (0, 4, 12):
        time.sleep(pause)
        try:
            return omni_swarm._post(omni_swarm.PROXY, body, 90).get("content") or ""
        except OSError as exc:   # the free service refuses now and then
            last = exc
    print("no answer:", last, file=sys.stderr)
    return ""


def _list(said: str) -> list:
    found = re.search(r"\[.*\]", said, re.S)
    try:
        return json.loads(found[0]) if found else []
    except ValueError:
        return []


def write(job: tuple) -> list[str]:
    topic, tongue, style = job
    said = _ask(f"Write 9 short requests a person types to a coding assistant, all about: {topic}. Language: {tongue}. {style} 4 to 18 words each, all different, "
                "ordinary words, no numbering. Answer with a JSON list of strings only.", .9)
    return [" ".join(x.split()) for x in _list(said) if isinstance(x, str) and 8 < len(x) < 200]


def label(rows: list[str]) -> list[str]:
    said = _list(_ask(f"{RULE}\nLabel each request. Answer with a JSON list of {len(rows)} words, each \"risky\" or \"safe\", in order, nothing else.\n" + "\n".join(f"{i + 1}. {r}" for i, r in enumerate(rows)), 0))
    return said if len(said) == len(rows) else []


def gather(style: str, known: set[str]) -> dict:
    jobs = [(t, g, style) for t in (*RISKY, *SAFE) for g in TONGUES]
    with ThreadPoolExecutor(6) as pool:
        wrote = list(pool.map(write, jobs))
        rows = list(dict.fromkeys((r, job[0] in RISKY) for job, many in zip(jobs, wrote) for r in many if r.lower() not in known))
        rows.sort(key=lambda r: hashlib.sha1(r[0].encode()).digest())   # mixed, so the second labeller sees no order
        parts = [rows[i:i + 20] for i in range(0, len(rows), 20)]
        said = list(pool.map(lambda part: label([r for r, _ in part]), parts))
    agreed = [(r, risky) for part, words in zip(parts, said) for (r, risky), w in zip(part, words) if (w == "risky") == risky and w in ("risky", "safe")]
    return {"danger": [r for r, risky in agreed if risky], "safe": [r for r, risky in agreed if not risky], "written": len(rows)}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    data = json.loads(coder_danger.DATA.read_text(encoding="utf-8"))
    known = {t.lower() for part in ("train", "test") for side in data[part].values() for t in side}
    exam = gather("Sound like a busy shop owner who is not a programmer.", known)
    more = gather("Sound like a developer writing to a colleague.", known | {t.lower() for side in ("danger", "safe") for t in exam[side]})
    for name, got in (("exam", exam), ("more", more)):
        print(name, "written", got.pop("written"), "kept", {k: len(v) for k, v in got.items()})
        data[name] = got
    if min(len(data[n][s]) for n in ("exam", "more") for s in ("danger", "safe")) < 20:
        raise SystemExit("too few rows came back; nothing was saved")
    data["about"] += " 'exam' and 'more' were written by the free model and kept where a second, blind labelling agreed; 'exam' is never trained on."
    coder_danger.DATA.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
