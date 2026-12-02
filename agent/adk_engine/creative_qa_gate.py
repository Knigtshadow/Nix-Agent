"""Deterministic Creative QA Gate & Auto-Fix Loop for Nix-Agent-2.

Ported from Nix Agent 3 and extended with Ektifa Academy / Viral Reels
General Instructions presets (180ms max silence pause, top-left 122x122 logo
exclusion box, and Zero Green Policy hex validation).
"""
from __future__ import annotations

import colorsys
import copy
import re
from typing import Any, Dict, List, Optional, Tuple

BASELINE_STANDARD: Dict[str, Any] = {
    "width": 1080,
    "height": 1920,
    "fps": 30,
    "lufs": -14.0,
    "true_peak": -1.0,
    "silence_trim_sec": 0.75,
    "min_text_graphic_gap": 100,
    "safe_top": 250,
    "safe_bottom": 400,
    "hook_deadline_sec": 2.0,
    "zero_green_policy": False,
    "logo_exclusion_box": None,
}

BASELINE_EKTIFA: Dict[str, Any] = {
    **BASELINE_STANDARD,
    "silence_trim_sec": 0.18,  # Rule 7: max pause 180 ms
    "zero_green_policy": True,  # Ektifa Zero Green Policy
    "logo_exclusion_box": {"x": 48, "y": 58, "w": 122, "h": 180},  # Rule 1: top-left logo + zero text below
    "brand_palette": ["#F2B90F", "#FFD737", "#282C3A", "#0E1016", "#1A1D26", "#2A2E3C", "#FF3B30", "#F9FAFB"],
}

MAX_SHOT_SEC: Dict[str, float] = {
    "hype": 2.5,
    "cinematic": 5.0,
    "emotional": 6.0,
    "minimal": 4.5,
    "dark": 5.0,
    "playful": 3.5,
}

_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")


def get_baseline(preset: str = "standard") -> Dict[str, Any]:
    if (preset or "").lower() in ("ektifa", "ektifa_academy"):
        return copy.deepcopy(BASELINE_EKTIFA)
    return copy.deepcopy(BASELINE_STANDARD)


def _is_prohibited_green(hex_color: str) -> bool:
    """Detect green hues (75 deg - 165 deg with noticeable saturation) for Ektifa Zero Green Policy."""
    m = _HEX_RE.match((hex_color or "").strip())
    if not m:
        return False
    raw = m.group(1)
    if raw.upper() == "00D700":  # Chroma-key alpha source only, not rendered output
        return True
    r, g, b = int(raw[0:2], 16) / 255.0, int(raw[2:4], 16) / 255.0, int(raw[4:6], 16) / 255.0
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    hue_deg = h * 360.0
    return (75.0 <= hue_deg <= 165.0) and s >= 0.22 and v >= 0.18


def _rect_overlap(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    return not (
        a["x"] + a["w"] <= b["x"]
        or b["x"] + b["w"] <= a["x"]
        or a["y"] + a["h"] <= b["y"]
        or b["y"] + b["h"] <= a["y"]
    )


def _vertical_gap(a: Dict[str, Any], b: Dict[str, Any]) -> float:
    return max(a["y"] - (b["y"] + b["h"]), b["y"] - (a["y"] + a["h"]))


def check_plan(plan: Dict[str, Any], preset: Optional[str] = None) -> List[Dict[str, Any]]:
    """Run deterministic QA checks on a reel/video plan."""
    issues: List[Dict[str, Any]] = []
    default_base = get_baseline(preset or plan.get("meta", {}).get("brand") or "standard")
    base = {**default_base, **(plan.get("baseline") or {})}
    shots = plan.get("shots") or []
    meta = plan.get("meta") or {}

    if (base.get("width"), base.get("height")) != (1080, 1920):
        issues.append({"code": "resolution", "msg": "Output must be 1080x1920 (9:16).", "fix": "resolution"})
    if abs(float(base.get("lufs", -14.0)) - (-14.0)) > 0.01 or float(base.get("true_peak", -1.0)) > -1.0:
        issues.append({"code": "audio", "msg": "Audio must target -14.0 LUFS with true peak <= -1.0 dBTP.", "fix": "audio"})
    if not shots:
        return issues + [{"code": "empty", "msg": "Plan has no shots.", "fix": None}]

    logo_box = base.get("logo_exclusion_box")
    zero_green = bool(base.get("zero_green_policy"))

    t = 0.0
    for s in shots:
        if abs(float(s["start"]) - t) > 0.051:
            issues.append({"code": "gap", "shot": s["n"], "msg": f"Shot {s['n']} start {s['start']} != previous end {round(t, 2)}.", "fix": "retime"})
        if float(s["end"]) <= float(s["start"]):
            issues.append({"code": "duration", "shot": s["n"], "msg": f"Shot {s['n']} has non-positive length.", "fix": "retime"})
        t = float(s["end"])

        mx = MAX_SHOT_SEC.get(meta.get("style", "hype"), 4.0)
        if float(s["end"]) - float(s["start"]) > mx + 1e-6:
            issues.append({"code": "pacing", "shot": s["n"], "msg": f"Shot {s['n']} exceeds max {mx}s for '{meta.get('style')}'.", "fix": "split"})

        overlays = s.get("overlays") or []
        for o in overlays:
            if o["x"] < 0 or o["x"] + o["w"] > base["width"] or o["y"] < base["safe_top"] or o["y"] + o["h"] > base["height"] - base["safe_bottom"]:
                issues.append({"code": "safe_zone", "shot": s["n"], "overlay": o.get("id"), "msg": f"Overlay {o.get('id')} in shot {s['n']} leaves safe area.", "fix": "clamp"})
            if logo_box and _rect_overlap(o, logo_box):
                issues.append({"code": "logo_zone", "shot": s["n"], "overlay": o.get("id"), "msg": f"Overlay {o.get('id')} overlaps top-left logo exclusion zone.", "fix": "clamp"})
            if zero_green and _is_prohibited_green(str(o.get("color") or "")):
                issues.append({"code": "zero_green", "shot": s["n"], "overlay": o.get("id"), "msg": f"Overlay {o.get('id')} uses prohibited green ({o.get('color')}).", "fix": "brand_color"})

        texts = [o for o in overlays if o.get("kind") == "text"]
        graphics = [o for o in overlays if o.get("kind") == "graphic"]
        for txt in texts:
            for gfx in graphics:
                if _vertical_gap(txt, gfx) < base["min_text_graphic_gap"]:
                    issues.append({"code": "spacing", "shot": s["n"], "overlay": gfx.get("id"), "msg": f"Graphic {gfx.get('id')} is < {base['min_text_graphic_gap']}px from text {txt.get('id')}.", "fix": "space"})

    target = meta.get("duration")
    if target and abs(t - float(target)) > 1.0:
        issues.append({"code": "total", "msg": f"Total {round(t, 2)}s differs from target {target}s.", "fix": "retime"})

    if meta.get("format") == "reel":
        if shots[0]["start"] > 0.01:
            issues.append({"code": "hook", "msg": "First shot must start at 0s.", "fix": "retime"})
        has_hook_text = any(
            o.get("kind") == "text"
            for s in shots if float(s["start"]) < float(base["hook_deadline_sec"])
            for o in (s.get("overlays") or [])
        )
        if not has_hook_text:
            issues.append({"code": "hook_text", "msg": "Reels need on-screen hook text within the first 2 seconds.", "fix": None})

    return issues


def autofix(plan: Dict[str, Any], issues: List[Dict[str, Any]], preset: Optional[str] = None) -> List[str]:
    """Deterministically repair fixable QA issues in place."""
    log: List[str] = []
    default_base = get_baseline(preset or plan.get("meta", {}).get("brand") or "standard")
    plan.setdefault("baseline", {}).update({k: v for k, v in default_base.items() if k not in plan.get("baseline", {})})
    base = plan["baseline"]
    shots = plan.get("shots") or []
    kinds = {i.get("fix") for i in issues}

    if "resolution" in kinds:
        base["width"], base["height"], base["fps"] = 1080, 1920, 30
        log.append("Reset canvas to 1080x1920 @ 30fps.")
    if "audio" in kinds:
        base["lufs"], base["true_peak"] = -14.0, -1.0
        log.append("Reset audio target to -14.0 LUFS / -1.0 dBTP.")

    if "split" in kinds and shots:
        mx = MAX_SHOT_SEC.get(plan.get("meta", {}).get("style", "hype"), 4.0)
        rebuilt: List[Dict[str, Any]] = []
        for s in shots:
            dur = float(s["end"]) - float(s["start"])
            if dur > mx + 1e-6:
                parts = max(2, int(dur // mx) + 1)
                step = dur / parts
                for idx in range(parts):
                    clone = copy.deepcopy(s)
                    clone["start"] = round(float(s["start"]) + idx * step, 2)
                    clone["end"] = round(float(s["start"]) + (idx + 1) * step, 2)
                    if idx > 0:
                        clone["overlays"] = []
                    rebuilt.append(clone)
                log.append(f"Split shot {s['n']} into {parts} parts (<= {mx}s).")
            else:
                rebuilt.append(s)
        for i, s in enumerate(rebuilt, 1):
            s["n"] = i
        plan["shots"] = shots = rebuilt

    if "retime" in kinds and shots:
        target = float(plan.get("meta", {}).get("duration") or sum(max(0.5, float(s["end"]) - float(s["start"])) for s in shots))
        raw_durs = [max(0.5, float(s["end"]) - float(s["start"])) for s in shots]
        scale = target / sum(raw_durs)
        cur = 0.0
        for s, d in zip(shots, raw_durs):
            s["start"] = round(cur, 2)
            cur += d * scale
            s["end"] = round(cur, 2)
        shots[-1]["end"] = round(target, 2)
        log.append(f"Retimed {len(shots)} shots contiguously to {target}s.")

    if "clamp" in kinds:
        min_y = int(base["safe_top"])
        max_y = int(base["height"]) - int(base["safe_bottom"])
        logo_box = base.get("logo_exclusion_box")
        for s in shots:
            for o in s.get("overlays") or []:
                o["w"] = min(int(o["w"]), int(base["width"]))
                o["x"] = max(0, min(int(o["x"]), int(base["width"]) - int(o["w"])))
                o["y"] = max(min_y, min(int(o["y"]), max_y - int(o["h"])))
                if logo_box and _rect_overlap(o, logo_box):
                    o["y"] = max(o["y"], int(logo_box["y"]) + int(logo_box["h"]) + 12)
        log.append("Clamped overlays inside platform-safe and logo-safe zones.")

    if "space" in kinds:
        gap = int(base["min_text_graphic_gap"])
        max_y = int(base["height"]) - int(base["safe_bottom"])
        for s in shots:
            ov = s.get("overlays") or []
            texts = [o for o in ov if o.get("kind") == "text"]
            graphics = [o for o in ov if o.get("kind") == "graphic"]
            for txt in texts:
                for gfx in graphics:
                    if _vertical_gap(txt, gfx) < gap:
                        below = int(txt["y"]) + int(txt["h"]) + gap
                        if below + int(gfx["h"]) <= max_y:
                            gfx["y"] = below
                        else:
                            gfx["y"] = max(int(base["safe_top"]), int(txt["y"]) - gap - int(gfx["h"]))
        log.append(f"Re-spaced graphics >= {gap}px away from text overlays.")

    if "brand_color" in kinds:
        for s in shots:
            for o in s.get("overlays") or []:
                if _is_prohibited_green(str(o.get("color") or "")):
                    o["color"] = "#F2B90F"  # Ektifa Gold fallback
        log.append("Replaced prohibited green overlay colors with Ektifa Gold (#F2B90F).")

    return log


def run_qa_loop(plan: Dict[str, Any], *, preset: Optional[str] = None, max_rounds: int = 3) -> Tuple[bool, List[Dict[str, Any]], List[str]]:
    """Run check -> autofix -> re-check up to max_rounds. Returns (passed, remaining_issues, fix_log)."""
    all_logs: List[str] = []
    issues = check_plan(plan, preset=preset)
    for _ in range(max_rounds):
        if not issues or not any(i.get("fix") for i in issues):
            break
        all_logs.extend(autofix(plan, issues, preset=preset))
        issues = check_plan(plan, preset=preset)
    return (len(issues) == 0), issues, all_logs
