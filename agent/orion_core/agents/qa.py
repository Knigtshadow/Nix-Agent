"""Deterministic QA gate for reel plans + auto-fix (the closed 'self-correct' loop).

Baselines (from the v3.1.0 blueprint): 1080x1920, 30fps, -14.0 LUFS / -1.0 dBTP,
0.75 s silence trim, >=100 px vertical gap between graphics and text.
"""
from __future__ import annotations

BASELINE = {"width": 1080, "height": 1920, "fps": 30, "lufs": -14.0, "true_peak": -1.0,
            "silence_trim_sec": 0.75, "min_text_graphic_gap": 100,
            "safe_top": 250, "safe_bottom": 400, "hook_deadline_sec": 2.0}
MAX_SHOT = {"hype": 2.5, "cinematic": 5.0, "emotional": 6.0, "minimal": 4.5, "dark": 5.0, "playful": 3.5}


def _gap(a, b):
    return max(a["y"] - (b["y"] + b["h"]), b["y"] - (a["y"] + a["h"]))


def check_plan(plan: dict) -> list[dict]:
    issues = []
    base, shots = plan.get("baseline", BASELINE), plan.get("shots", [])
    meta = plan.get("meta", {})
    if (base["width"], base["height"]) != (1080, 1920):
        issues.append({"code": "resolution", "msg": "Output must be 1080x1920 (9:16).", "fix": "resolution"})
    if abs(base.get("lufs", -14) - (-14.0)) > 0.01 or base.get("true_peak", -1) > -1.0:
        issues.append({"code": "audio", "msg": "Audio must target -14.0 LUFS with true peak <= -1.0 dBTP.", "fix": "audio"})
    if not shots:
        return issues + [{"code": "empty", "msg": "No shots.", "fix": None}]
    t = 0.0
    for s in shots:
        if abs(s["start"] - t) > 0.051:
            issues.append({"code": "gap", "shot": s["n"], "msg": f"Shot {s['n']} start {s['start']} != previous end {round(t,2)}.", "fix": "retime"})
        if s["end"] <= s["start"]:
            issues.append({"code": "duration", "shot": s["n"], "msg": f"Shot {s['n']} has non-positive length.", "fix": "retime"})
        t = s["end"]
        mx = MAX_SHOT.get(meta.get("style", "hype"), 4.0)
        if s["end"] - s["start"] > mx + 1e-6:
            issues.append({"code": "pacing", "shot": s["n"], "msg": f"Shot {s['n']} is {round(s['end']-s['start'],2)}s; max for '{meta.get('style')}' is {mx}s.", "fix": "split"})
        ov = s.get("overlays", [])
        for o in ov:
            if o["x"] < 0 or o["x"] + o["w"] > base["width"] or o["y"] < base["safe_top"] or o["y"] + o["h"] > base["height"] - base["safe_bottom"]:
                issues.append({"code": "safe_zone", "shot": s["n"], "overlay": o["id"], "msg": f"Overlay {o['id']} in shot {s['n']} leaves the platform-safe area.", "fix": "clamp"})
        texts = [o for o in ov if o["kind"] == "text"]; graphics = [o for o in ov if o["kind"] == "graphic"]
        for a in texts:
            for g in graphics:
                if _gap(a, g) < base["min_text_graphic_gap"]:
                    issues.append({"code": "spacing", "shot": s["n"], "overlay": g["id"],
                                   "msg": f"Graphic {g['id']} is {max(_gap(a,g),0)}px from text {a['id']} in shot {s['n']} (min {base['min_text_graphic_gap']}px).", "fix": "space"})
    target = meta.get("duration")
    if target and abs(t - target) > 1.0:
        issues.append({"code": "total", "msg": f"Total {round(t,2)}s differs from target {target}s.", "fix": "retime"})
    if shots[0]["start"] > 0.01 or shots[0].get("beat", "").lower() not in ("hook", "establishing", "anticipation", "blockout reveal") and meta.get("format") == "reel":
        issues.append({"code": "hook", "msg": "First shot must be the hook and start at 0s.", "fix": None})
    if shots and not any(o["kind"] == "text" for s in shots if s["start"] < base["hook_deadline_sec"] for o in s.get("overlays", [])) and meta.get("format") == "reel":
        issues.append({"code": "hook_text", "msg": "Reels need on-screen hook text within the first 2 seconds.", "fix": None})
    return issues


def autofix(plan: dict, issues: list[dict]) -> list[str]:
    """Apply deterministic fixes in place; return human-readable change log."""
    log = []; base = plan["baseline"]; shots = plan["shots"]
    kinds = {i["fix"] for i in issues}
    if "resolution" in kinds:
        base["width"], base["height"] = 1080, 1920; log.append("Reset resolution to 1080x1920.")
    if "audio" in kinds:
        base["lufs"], base["true_peak"] = -14.0, -1.0; log.append("Reset audio target to -14 LUFS / -1 dBTP.")
    if "split" in kinds:
        mx = MAX_SHOT.get(plan["meta"].get("style", "hype"), 4.0); out = []
        for s in shots:
            d = s["end"] - s["start"]
            if d > mx:
                k = int(d // mx) + (1 if d % mx else 0); step = d / k
                for i in range(k):
                    c = dict(s, start=round(s["start"] + i * step, 2), end=round(s["start"] + (i + 1) * step, 2),
                             overlays=s.get("overlays", []) if i == 0 else [])
                    out.append(c)
                log.append(f"Split shot {s['n']} into {k} shots to respect pacing.")
            else:
                out.append(s)
        plan["shots"] = shots = out
    if "retime" in kinds or "split" in kinds:
        t = 0.0
        for i, s in enumerate(shots, 1):
            d = max(round(s["end"] - s["start"], 2), 0.3); s["n"] = i
            s["start"], s["end"] = round(t, 2), round(t + d, 2); t = s["end"]
        target = plan["meta"].get("duration")
        if target and abs(t - target) > 1.0 and t > 0:
            f = target / t; t = 0.0
            for s in shots:
                d = round((s["end"] - s["start"]) * f, 2); s["start"], s["end"] = round(t, 2), round(t + d, 2); t = s["end"]
        log.append("Re-timed shots to be contiguous and match the target duration.")
    for s in shots:
        for o in s.get("overlays", []):
            o["x"] = max(0, min(o["x"], base["width"] - o["w"]))
            lo, hi = base["safe_top"], base["height"] - base["safe_bottom"] - o["h"]
            if o["y"] < lo or o["y"] > hi:
                o["y"] = max(lo, min(o["y"], hi)); log.append(f"Clamped overlay {o['id']} (shot {s['n']}) into the safe zone.")
        texts = [o for o in s.get("overlays", []) if o["kind"] == "text"]
        for g in [o for o in s.get("overlays", []) if o["kind"] == "graphic"]:
            for a in texts:
                need = base["min_text_graphic_gap"]
                if _gap(a, g) < need:
                    below = a["y"] + a["h"] + need
                    above = a["y"] - need - g["h"]
                    if below + g["h"] <= base["height"] - base["safe_bottom"]:
                        g["y"] = below
                    elif above >= base["safe_top"]:
                        g["y"] = above
                    else:
                        g["h"] = max(80, int(g["h"] * 0.6)); g["y"] = max(base["safe_top"], min(below, base["height"] - base["safe_bottom"] - g["h"]))
                    log.append(f"Moved graphic {g['id']} in shot {s['n']} to restore {need}px separation.")
    return log


def run_gate(plan: dict, max_rounds=3) -> dict:
    history = []
    for r in range(max_rounds + 1):
        issues = check_plan(plan)
        history.append({"round": r, "issues": [i["msg"] for i in issues]})
        fixable = [i for i in issues if i["fix"]]
        if not issues or not fixable or r == max_rounds:
            break
        history[-1]["fixes"] = autofix(plan, fixable)
    final = check_plan(plan)
    return {"passed": not final, "rounds": len(history), "remaining": [i["msg"] for i in final], "history": history}
