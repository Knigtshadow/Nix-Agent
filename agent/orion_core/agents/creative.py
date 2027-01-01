"""Creative Director agent: vague idea -> brief, hooks, script, shot list, storyboard, animatic,
technique files (ffmpeg assembler / Blender script / 2D timeline), QA gate, package."""
from __future__ import annotations
import html, json, re, shutil
from .base import BaseAgent
from ..dag import Step
from . import qa
from .creative_assets import (storyboard_svg, animatic_html, assemble_script, blender_script, timeline_2d,
                              HOOKS, STRUCTURES, PACE, SHOT_TYPES, MOVES, LENSES, LIGHTS, TRANSITIONS)

ROLE = ("You are Orion Director: an award-winning creative director for viral short-form reels, cinematic film, "
        "2D animation and 3D animation. You understand vague requests, make bold specific creative choices, and "
        "never produce generic output. Obey platform baselines: 1080x1920 vertical, hook in first 2 seconds, "
        "on-screen text inside the safe area, >=100px between text and graphics, -14 LUFS audio.")
FILLER = {"make", "create", "build", "generate", "me", "a", "an", "the", "reel", "reels", "video", "about", "of", "for", "that", "with",
          "cinematic", "viral", "cool", "awesome", "please", "can", "you", "i", "want", "to", "need", "short", "movie", "animation",
          "animated", "3d", "2d", "sec", "seconds", "second", "scene", "my", "some", "best", "high", "end", "and", "in", "on"}


def topic_of(goal: str) -> str:
    ws = [w for w in re.findall(r"[A-Za-z][A-Za-z'\-]+", goal) if w.lower() not in FILLER]
    return " ".join(ws[:7]) or "your story"


def offline_plan(goal: str, it: dict) -> dict:
    fmt, style, D = it["format"], it["style"], float(it["duration"])
    topic = topic_of(goal)
    hook_style = HOOKS[(sum(map(ord, topic)) + len(goal)) % len(HOOKS)]
    beats_def = STRUCTURES[fmt]
    avg = PACE[style]
    beats, shots, t, n = [], [], 0.0, 1
    for bi, (bname, prop, intent) in enumerate(beats_def):
        bd = D * prop; b0 = t
        k = max(1, round(bd / avg)); sd = bd / k
        for j in range(k):
            s0, s1 = round(t, 2), round(t + sd, 2)
            idx = (n + bi) % len(SHOT_TYPES)
            if bi == 0 and j == 0:
                typ, mv = "ECU", "push-in"
            elif bname.lower() in ("payoff", "resolution", "settle", "final frame"):
                typ, mv = "WS", "pull-back"
            else:
                typ, mv = SHOT_TYPES[idx], MOVES[(n * 2 + bi) % len(MOVES)]
            ov = []
            if n == 1:
                ov.append({"id": "t1", "kind": "text", "text": hook_style["text"].format(topic=topic).upper()[:48], "x": 90, "y": 760, "w": 900, "h": 220})
            if bname.lower() in ("cta/loop", "final frame", "resolution") and j == k - 1:
                ov.append({"id": f"t{n}", "kind": "text", "text": "Follow for part 2", "x": 140, "y": 1000, "w": 800, "h": 140})
                ov.append({"id": f"g{n}", "kind": "graphic", "text": "arrow", "x": 440, "y": 1240, "w": 200, "h": 200})
            shots.append({"n": n, "start": s0, "end": s1, "beat": bname, "type": typ, "move": mv,
                          "lens": LENSES[n % len(LENSES)], "light": LIGHTS[style][n % len(LIGHTS[style])],
                          "action": f"{intent} - {topic}", "transition": TRANSITIONS[style][n % len(TRANSITIONS[style])],
                          "sfx": "impact hit" if n == 1 else ("riser" if bi == 2 and j == 0 else "foley"), "overlays": ov})
            t += sd; n += 1
        beats.append({"name": bname, "start": round(b0, 2), "end": round(t, 2), "intent": intent,
                      "vo": hook_style["vo"].format(topic=topic) if bi == 0 else f"{intent.capitalize()}."})
    shots[-1]["end"] = D
    return {
        "meta": {"goal": goal, "title": topic.title(), "format": fmt, "style": style, "duration": D, "platform": "instagram_reels/tiktok/shorts"},
        "baseline": dict(qa.BASELINE), "shots": shots,
        "brief": {"concept": f"A {style} {fmt} about {topic}.", "audience": "Scroll-prone 18-34 viewers", "emotion": {"hype": "adrenaline", "cinematic": "awe", "emotional": "catharsis", "minimal": "calm focus", "dark": "dread", "playful": "delight"}[style],
                  "hook_pattern": hook_style["name"], "visual_language": LIGHTS[style][0], "loop_idea": "Last frame visually rhymes with the first so it loops."},
        "hooks": [{"pattern": h["name"], "text": h["text"].format(topic=topic)} for h in HOOKS[:3]],
        "script": {"beats": beats},
        "audio": {"music": f"{style} bed, 100-120 BPM, hit on every cut in the hook", "lufs": -14.0, "true_peak": -1.0, "silence_trim_sec": 0.75},
        "caption": f"{topic.title()} - wait for the end.", "hashtags": ["#reels", "#viral", f"#{style}", f"#{fmt}", "#fyp"],
    }


def normalize_llm_plan(raw: dict, goal: str, it: dict) -> dict | None:
    """Validate/sanitize an LLM plan; return None if unusable (caller falls back to offline)."""
    try:
        shots = raw["shots"]; assert isinstance(shots, list) and shots
        base = offline_plan(goal, it)
        out = []
        for i, s in enumerate(shots, 1):
            ov = []
            for j, o in enumerate(s.get("overlays", []) or []):
                ov.append({"id": str(o.get("id", f"o{i}_{j}")), "kind": "graphic" if o.get("kind") == "graphic" else "text",
                           "text": str(o.get("text", ""))[:60], "x": int(o.get("x", 90)), "y": int(o.get("y", 800)),
                           "w": max(40, int(o.get("w", 800))), "h": max(40, int(o.get("h", 160)))})
            out.append({"n": i, "start": float(s["start"]), "end": float(s["end"]), "beat": str(s.get("beat", "Beat")),
                        "type": str(s.get("type", "MS")), "move": str(s.get("move", "static")), "lens": str(s.get("lens", "35mm")),
                        "light": str(s.get("light", "")), "action": str(s.get("action", ""))[:300],
                        "transition": str(s.get("transition", "cut")), "sfx": str(s.get("sfx", "")), "overlays": ov})
        base["shots"] = out
        for k in ("brief", "hooks", "script", "caption", "hashtags"):
            if raw.get(k):
                base[k] = raw[k]
        if isinstance(base.get("script"), dict) is False:
            base["script"] = {"beats": []}
        return base
    except (KeyError, AssertionError, TypeError, ValueError):
        return None


class CreativeDirector(BaseAgent):
    name = "creative_director"
    title = "Creative Director"
    domain = "creative"
    description = ("Turns a vague idea into a complete, QA-checked production package for reels, cinematic scenes, "
                   "2D and 3D animation: brief, hooks, script, shot list, storyboard, animatic, render tooling.")
    capabilities = ["intent inference", "hook engineering", "script & beats", "shot list", "SVG storyboard",
                    "HTML animatic", "ffmpeg assembler (1080x1920, -14 LUFS)", "Blender scene script", "2D keyframe timeline", "QA gate + auto-fix"]

    def build_steps(self, ctx):
        return [
            Step("brief", "Understand the idea & draft the brief", self.s_brief),
            Step("plan", "Hooks, script & shot list", self.s_plan, ("brief",)),
            Step("qa", "QA gate against platform baselines (auto-fix loop)", self.s_qa, ("plan",)),
            Step("storyboard", "Render storyboard contact sheet", self.s_storyboard, ("qa",)),
            Step("animatic", "Build playable animatic", self.s_animatic, ("qa",)),
            Step("tech", "Generate production tooling for the chosen format", self.s_tech, ("qa",)),
            Step("package", "Package deliverables", self.s_package, ("storyboard", "animatic", "tech")),
        ]

    def s_brief(self, ctx):
        it = ctx.intent
        ctx.results["assumptions"] = it.get("assumptions", [])
        return {"format": it["format"], "style": it["style"], "duration": it["duration"], "assumptions": it.get("assumptions", [])}

    def s_plan(self, ctx):
        it = ctx.intent
        plan = None
        raw = ctx.ask_json(ROLE, (
            f"Request: {ctx.goal}\nFormat: {it['format']}  Style: {it['style']}  Duration: {it['duration']}s\n"
            "Return ONLY JSON: {brief:{concept,audience,emotion,hook_pattern,visual_language,loop_idea},"
            "hooks:[{pattern,text}] (3), script:{beats:[{name,start,end,intent,vo}]},"
            "shots:[{start,end,beat,type,move,lens,light,action,transition,sfx,overlays:[{id,kind:'text'|'graphic',text,x,y,w,h}]}],"
            "caption,hashtags:[str]}. Canvas is 1080x1920; keep overlays between y=250 and y=1520; shots must be contiguous and "
            f"sum to {it['duration']}s; shot 1 is the scroll-stopping hook with hook text overlay. Be specific and original."),
            tier="smart", temperature=0.9)
        if isinstance(raw, dict):
            plan = normalize_llm_plan(raw, ctx.goal, it)
            if plan:
                ctx.results["plan_source"] = "llm"
        if plan is None:
            plan = offline_plan(ctx.goal, it); ctx.results["plan_source"] = "offline-template"
        ctx.results["plan"] = plan
        ctx.save("plan.json", json.dumps(plan, indent=2), "json", "Production plan (source of truth)")
        return {"shots": len(plan["shots"]), "source": ctx.results["plan_source"]}

    def s_qa(self, ctx):
        plan = ctx.results["plan"]
        report = qa.run_gate(plan)
        ctx.results["qa"] = report
        ctx.save("plan.json", json.dumps(plan, indent=2), "json", "Production plan (source of truth)")
        ctx.save("qa_report.json", json.dumps(report, indent=2), "json", "QA gate report")
        ctx.emit("qa", passed=report["passed"], rounds=report["rounds"], remaining=report["remaining"])
        if not report["passed"]:
            ctx.log("QA has unresolved items: " + "; ".join(report["remaining"]), "warn")
        return {"passed": report["passed"], "rounds": report["rounds"]}

    def s_storyboard(self, ctx):
        ctx.save("storyboard.svg", storyboard_svg(ctx.results["plan"]), "svg", "Storyboard contact sheet")
        return "storyboard.svg"

    def s_animatic(self, ctx):
        ctx.save("animatic.html", animatic_html(ctx.results["plan"]), "html", "Playable animatic (open in browser)")
        return "animatic.html"

    def s_tech(self, ctx):
        plan, fmt = ctx.results["plan"], ctx.intent["format"]
        ctx.save("render_plan.json", json.dumps(render_plan(plan), indent=2), "json", "ffmpeg render plan")
        ctx.save("assemble_reel.py", assemble_script(), "code", "Assemble clips into a 1080x1920 reel (-14 LUFS)")
        ctx.tools.check_syntax("assemble_reel.py")
        if fmt == "3d":
            ctx.save("blender_scene.py", blender_script(plan), "code", "Blender camera/scene script")
            chk = ctx.tools.check_syntax("blender_scene.py"); assert chk["ok"], chk
        if fmt in ("2d", "movie"):
            ctx.save("animation_timeline.json", json.dumps(timeline_2d(plan), indent=2), "json", "Keyframe timeline with easing")
        if shutil.which("ffmpeg"):
            try:
                from orion_sdk.packs.motion_engine import render_mp4
                dur = min(max(float(plan["meta"].get("duration") or 6.0), 2.0), 12.0)
                style_bg = {"hype": "#120826", "cinematic": "#081220", "emotional": "#1a1016",
                            "minimal": "#14161c", "dark": "#07080d", "playful": "#12182b"}.get(ctx.intent.get("style", ""), "#0b0d14")
                acc = {"hype": "#ff3b8d", "cinematic": "#ff9e44", "emotional": "#f2a6c2",
                       "minimal": "#7aa2ff", "dark": "#7c5cff", "playful": "#00d4ff"}.get(ctx.intent.get("style", ""), "#7aa2ff")
                clean = lambda s: re.sub(r"[^A-Z0-9 .!?\-:]", " ", str(s or "").upper()).strip() or "ORION REEL"
                shots = plan["shots"]
                t_scale = dur / max(float(shots[-1]["end"]), 0.1)
                layers = [
                    {"id": "orb", "type": "circle", "x": 180, "y": 240, "r": 55, "color": acc, "opacity": 0.45,
                     "anim": {"r": [[0, 40, "easeOut"], [dur * 0.5, 95, "easeInOut"], [dur, 65, "easeOut"]],
                              "y": [[0, 290, "easeOut"], [dur * 0.6, 210, "easeInOut"], [dur, 240, "easeOut"]]}},
                    {"id": "bar", "type": "rect", "x": 40, "y": 410, "w": 280, "h": 6, "color": acc, "opacity": 0.9,
                     "anim": {"w": [[0, 20, "easeOut"], [dur, 280, "linear"]]}},
                ]
                for i, s in enumerate(shots[:8]):
                    s0, s1 = round(float(s["start"]) * t_scale, 2), round(float(s["end"]) * t_scale, 2)
                    if s1 <= s0:
                        continue
                    txt_ov = next((o["text"] for o in (s.get("overlays") or []) if o.get("text")), None)
                    label = clean(txt_ov or f"{s.get('beat', 'SCENE')}: {plan['meta'].get('title', '')}")[:24]
                    op_keys = [[max(0.0, s0 - 0.05), 0.0, "step"], [s0, 1.0, "easeOut"], [max(s0, s1 - 0.1), 1.0, "linear"], [s1, 0.0, "step"]]
                    layers.append({"id": f"t{i}", "type": "text", "x": 180, "y": 460, "align": "center", "size": 3, "color": "#f4f6fb",
                                   "text": label, "opacity": 0.0, "anim": {"opacity": op_keys}})
                scene = {"width": 360, "height": 640, "fps": 20, "duration": dur, "background": style_bg, "layers": layers[:55]}
                out_mp4 = ctx.workspace / "preview.mp4"
                render_mp4(scene, str(out_mp4), scale_to=(1080, 1920))
                ctx.artifact("preview.mp4", "mp4", "1080x1920 vertical preview video")
            except Exception as exc:
                ctx.log(f"preview render skipped: {exc}", "warn")
        return {"format": fmt}

    def s_package(self, ctx):
        p = ctx.results["plan"]; q = ctx.results["qa"]
        rows = "\n".join(f"| {s['n']} | {s['start']:.1f}-{s['end']:.1f}s | {s['beat']} | {s['type']} / {s['move']} | {s['lens']} | {html.escape(s['action'])[:70]} |" for s in p["shots"])
        beats = "\n".join(f"- **{b['name']}** ({b['start']}-{b['end']}s): {b.get('vo', '')}" for b in p["script"]["beats"])
        md = (f"# {p['meta']['title']}\n\n**Format:** {p['meta']['format']}  |  **Style:** {p['meta']['style']}  |  **Length:** {p['meta']['duration']}s\n\n"
              f"## Concept\n{p['brief'].get('concept', '')}\n\n## Hook options\n" +
              "\n".join(f"- ({h['pattern']}) {h['text']}" for h in p["hooks"]) +
              f"\n\n## Script beats\n{beats}\n\n## Shot list\n| # | Time | Beat | Shot | Lens | Action |\n|---|---|---|---|---|---|\n{rows}\n\n"
              f"## Caption\n{p['caption']}\n\n{' '.join(p['hashtags'])}\n\n## QA\nPassed: **{q['passed']}** after {q['rounds']} round(s).\n"
              + ("".join(f"- {r}\n" for r in q["remaining"]) if q["remaining"] else "") +
              "\n## How to produce\n1. Shoot/generate one clip per shot (or reuse clips).\n2. `python3 assemble_reel.py --plan plan.json --clips ./clips --out reel.mp4`\n")
        ctx.save("PACKAGE.md", md, "doc", "Production package (read first)")
        ctx.results["summary"] = (f"{p['meta']['format']} / {p['meta']['style']} plan: {len(p['shots'])} shots, {p['meta']['duration']}s, "
                                  f"QA {'passed' if q['passed'] else 'has open items'}; plan source: {ctx.results.get('plan_source')}.")
        return "PACKAGE.md"


def render_plan(plan: dict) -> dict:
    b = plan["baseline"]
    vf = f"scale={b['width']}:{b['height']}:force_original_aspect_ratio=increase,crop={b['width']}:{b['height']},fps={b['fps']},setsar=1,format=yuv420p"
    return {"output": {"width": b["width"], "height": b["height"], "fps": b["fps"], "container": "mp4", "video": "libx264 crf 18", "audio": "aac 48k stereo"},
            "video_filter": vf,
            "audio_filter": f"silenceremove=stop_periods=-1:stop_duration={plan['audio']['silence_trim_sec']}:stop_threshold=-50dB,loudnorm=I={b['lufs']}:TP={b['true_peak']}:LRA=11",
            "segments": [{"shot": s["n"], "duration": round(s["end"] - s["start"], 2), "transition": s["transition"]} for s in plan["shots"]],
            "notes": ["Subject preservation: no colour/LUT/face edits are applied by the assembler.", "Run assemble_reel.py to execute this plan."]}
