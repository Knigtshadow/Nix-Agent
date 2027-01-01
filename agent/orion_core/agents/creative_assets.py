"""Creative building blocks: pattern libraries and generators for storyboard/animatic/tooling files."""
from __future__ import annotations
import html, json

HOOKS = [
    {"name": "curiosity-gap", "text": "Nobody tells you this about {topic}", "vo": "Nobody tells you this about {topic} - until now."},
    {"name": "pattern-interrupt", "text": "Stop. Watch this: {topic}", "vo": "Stop scrolling. This changes how you see {topic}."},
    {"name": "bold-claim", "text": "{topic} will never look the same", "vo": "{topic} will never look the same again."},
    {"name": "pov", "text": "POV: you finally get {topic}", "vo": "POV: you finally understand {topic}."},
    {"name": "countdown", "text": "3 secrets of {topic}", "vo": "Three secrets of {topic}. Number three is wild."},
]
# (beat name, share of total duration, creative intent)
STRUCTURES = {
    "reel": [("Hook", 0.10, "stop the scroll with a visual shock"), ("Setup", 0.20, "establish the world and stakes fast"),
             ("Escalation", 0.35, "raise tension with accelerating cuts"), ("Payoff", 0.25, "deliver the reveal the hook promised"),
             ("CTA/Loop", 0.10, "close the loop and invite a rewatch")],
    "movie": [("Establishing", 0.15, "set place, mood and scale"), ("Inciting Beat", 0.20, "disturb the status quo"),
              ("Conflict", 0.30, "push the character against the obstacle"), ("Turn", 0.20, "reverse expectation"),
              ("Resolution", 0.15, "land the emotional note")],
    "2d": [("Anticipation", 0.15, "wind-up that sells the action"), ("Action", 0.30, "fast, clear main movement with arcs"),
           ("Follow-through", 0.30, "overlap and settle secondary motion"), ("Settle", 0.25, "ease out into a held pose")],
    "3d": [("Blockout Reveal", 0.15, "silhouette and scale"), ("Hero Reveal", 0.25, "hero angle with rim light"),
           ("Detail Orbit", 0.30, "orbit to show material detail"), ("Lighting Shift", 0.15, "mood change via light"),
           ("Final Frame", 0.15, "hero composition hold")],
}
PACE = {"hype": 1.0, "cinematic": 2.2, "emotional": 2.8, "minimal": 2.0, "dark": 2.4, "playful": 1.4}
SHOT_TYPES = ["CU", "MS", "OTS", "low-angle", "top-down", "tracking", "WS", "dutch", "insert"]
MOVES = ["push-in", "pan-left", "pan-right", "tilt-up", "orbit", "handheld", "whip-pan", "static", "dolly-zoom"]
LENSES = ["24mm", "35mm", "50mm", "85mm", "14mm", "135mm"]
LIGHTS = {
    "hype": ["high-contrast neon rim", "hard flash, saturated colour"], "cinematic": ["teal/orange motivated key, soft haze", "golden-hour backlight"],
    "emotional": ["soft window light, warm", "low-key practical lamp"], "minimal": ["flat diffuse daylight, pastel", "clean high-key"],
    "dark": ["single hard top light, deep shadow", "cold moonlight, fog"], "playful": ["bright saturated key", "colourful bounce light"],
}
TRANSITIONS = {
    "hype": ["smash cut", "whip-pan", "match cut"], "cinematic": ["hard cut", "match cut", "dissolve"], "emotional": ["dissolve", "slow fade", "hard cut"],
    "minimal": ["hard cut", "slide", "dissolve"], "dark": ["hard cut", "flash-to-black", "jump cut"], "playful": ["pop", "wipe", "smash cut"],
}
BEAT_COLORS = ["#2b3a67", "#3a2e5f", "#5b2a4e", "#1f4e5f", "#4a3b1f", "#2e4a2e"]


def _fit(text: str, n: int) -> str:
    return html.escape(text if len(text) <= n else text[: n - 1] + "…")


def storyboard_svg(plan: dict) -> str:
    shots, b = plan["shots"], plan["baseline"]
    PW, PH, GAP, COLS = 270, 480, 24, 4
    sx = PW / b["width"]
    rows = (len(shots) + COLS - 1) // COLS
    W = COLS * (PW + GAP) + GAP
    H = 90 + rows * (PH + 96)
    beats = {}
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" font-family="Inter,Segoe UI,Arial,sans-serif">',
           f'<rect width="{W}" height="{H}" fill="#0b0d14"/>',
           f'<text x="{GAP}" y="46" fill="#f4f4f8" font-size="26" font-weight="700">{_fit(plan["meta"]["title"], 60)} - storyboard</text>',
           f'<text x="{GAP}" y="72" fill="#8b90a7" font-size="14">{plan["meta"]["format"]} · {plan["meta"]["style"]} · {plan["meta"]["duration"]}s · {len(shots)} shots · 1080x1920</text>']
    for i, s in enumerate(shots):
        r, c = divmod(i, COLS); x = GAP + c * (PW + GAP); y = 90 + r * (PH + 96)
        col = beats.setdefault(s["beat"], BEAT_COLORS[len(beats) % len(BEAT_COLORS)])
        out.append(f'<g transform="translate({x},{y})"><rect width="{PW}" height="{PH}" rx="10" fill="{col}"/>')
        # safe-zone guides
        out.append(f'<line x1="0" x2="{PW}" y1="{b["safe_top"]*sx:.0f}" y2="{b["safe_top"]*sx:.0f}" stroke="#ffffff33" stroke-dasharray="4 4"/>'
                   f'<line x1="0" x2="{PW}" y1="{(b["height"]-b["safe_bottom"])*sx:.0f}" y2="{(b["height"]-b["safe_bottom"])*sx:.0f}" stroke="#ffffff33" stroke-dasharray="4 4"/>')
        scale = {"ECU": 0.9, "CU": 0.7, "MS": 0.5, "WS": 0.25}.get(s["type"], 0.45)
        out.append(f'<ellipse cx="{PW/2}" cy="{PH*0.55}" rx="{PW*scale*0.4:.0f}" ry="{PH*scale*0.35:.0f}" fill="#ffffff22"/>')
        for o in s.get("overlays", []):
            ox, oy, ow, oh = o["x"] * sx, o["y"] * sx, o["w"] * sx, o["h"] * sx
            if o["kind"] == "text":
                out.append(f'<rect x="{ox:.0f}" y="{oy:.0f}" width="{ow:.0f}" height="{oh:.0f}" fill="#000000aa" stroke="#ffd166"/>'
                           f'<text x="{ox+ow/2:.0f}" y="{oy+oh/2+4:.0f}" fill="#ffd166" font-size="11" font-weight="700" text-anchor="middle">{_fit(o["text"], 26)}</text>')
            else:
                out.append(f'<rect x="{ox:.0f}" y="{oy:.0f}" width="{ow:.0f}" height="{oh:.0f}" fill="#06d6a022" stroke="#06d6a0" stroke-dasharray="3 3"/>'
                           f'<text x="{ox+ow/2:.0f}" y="{oy+oh/2+4:.0f}" fill="#06d6a0" font-size="10" text-anchor="middle">{_fit(o["text"] or "graphic", 14)}</text>')
        out.append(f'<text x="10" y="22" fill="#fff" font-size="13" font-weight="700">#{s["n"]}  {s["start"]:.1f}-{s["end"]:.1f}s</text></g>')
        out.append(f'<text x="{x}" y="{y+PH+18}" fill="#e6e8f2" font-size="12" font-weight="600">{html.escape(s["beat"])} · {html.escape(s["type"])} · {html.escape(s["move"])}</text>'
                   f'<text x="{x}" y="{y+PH+34}" fill="#8b90a7" font-size="11">{html.escape(s["lens"])} · {_fit(s["light"], 34)}</text>'
                   f'<text x="{x}" y="{y+PH+50}" fill="#8b90a7" font-size="11">→ {html.escape(s["transition"])} · sfx: {_fit(s["sfx"], 18)}</text>')
    out.append("</svg>")
    return "\n".join(out)


def animatic_html(plan: dict) -> str:
    data = json.dumps({"meta": plan["meta"], "shots": plan["shots"]}).replace("</", "<\\/")
    return """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Animatic</title><style>
body{margin:0;background:#07080d;color:#e6e8f2;font-family:system-ui,sans-serif;display:flex;flex-direction:column;align-items:center;gap:12px;padding:16px}
#stage{position:relative;width:min(90vw,360px);aspect-ratio:9/16;background:#111;border-radius:16px;overflow:hidden;box-shadow:0 20px 60px #000a}
#cam{position:absolute;inset:0;background:linear-gradient(160deg,#2b3a67,#5b2a4e);display:flex;align-items:center;justify-content:center}
#subj{width:38%;aspect-ratio:1;border-radius:50%;background:#ffffff26}
.ov{position:absolute;box-sizing:border-box;display:flex;align-items:center;justify-content:center;text-align:center;font-weight:800;font-size:clamp(12px,4.2vw,20px);color:#ffd166;background:#000a;border:1px solid #ffd166;border-radius:6px}
.ov.graphic{color:#06d6a0;border:1px dashed #06d6a0;background:#06d6a022;font-weight:500;font-size:11px}
#hud{font-size:13px;color:#aab;text-align:center;max-width:360px;min-height:2.6em}#bar{width:min(90vw,360px);height:4px;background:#222;border-radius:2px}#fill{height:100%;width:0;background:#ffd166;border-radius:2px}
button{background:#ffd166;border:0;border-radius:999px;padding:10px 22px;font-weight:700;cursor:pointer}</style></head><body>
<div id="stage"><div id="cam"><div id="subj"></div></div></div><div id="bar"><div id="fill"></div></div><div id="hud"></div><button id="play">Play</button>
<script type="application/json" id="d">__DATA__</script>
<script>
const P2=JSON.parse(document.getElementById('d').textContent),S=P2.shots,W=1080,H=1920,total=S[S.length-1].end;
const cam=document.getElementById('cam'),stage=document.getElementById('stage'),hud=document.getElementById('hud'),fill=document.getElementById('fill');
const MV={'push-in':['scale(1)','scale(1.25)'],'pull-back':['scale(1.25)','scale(1)'],'pan-left':['translateX(6%)','translateX(-6%)'],'pan-right':['translateX(-6%)','translateX(6%)'],
'tilt-up':['translateY(6%)','translateY(-6%)'],'orbit':['rotate(-3deg) scale(1.1)','rotate(3deg) scale(1.1)'],'handheld':['translate(0,0)','translate(1%,1%)'],'whip-pan':['translateX(25%)','translateX(-25%)'],'dolly-zoom':['scale(1.3)','scale(1)'],'static':['none','none']};
let timer=null,i=0,t0=0;
function show(k){const s=S[k];stage.querySelectorAll('.ov').forEach(e=>e.remove());
 s.overlays.forEach(o=>{const d=document.createElement('div');d.className='ov '+o.kind;d.textContent=o.text;const f=stage.clientWidth/W;
  Object.assign(d.style,{left:o.x*f+'px',top:o.y*f+'px',width:o.w*f+'px',height:o.h*f+'px'});stage.appendChild(d)});
 const m=MV[s.move]||MV.static;cam.animate([{transform:m[0]},{transform:m[1]}],{duration:(s.end-s.start)*1000,fill:'forwards',easing:'ease-in-out'});
 hud.textContent='#'+s.n+' '+s.beat+' · '+s.type+' · '+s.move+' — '+s.action;}
function next(){if(i>=S.length){document.getElementById('play').textContent='Replay';fill.style.width='100%';return}
 show(i);const s=S[i];fill.style.width=(s.end/total*100)+'%';i++;timer=setTimeout(next,(s.end-s.start)*1000)}
document.getElementById('play').onclick=()=>{clearTimeout(timer);i=0;document.getElementById('play').textContent='Playing…';next()};show(0);
</script></body></html>""".replace("__DATA__", data)


def assemble_script() -> str:
    return '''#!/usr/bin/env python3
"""Assemble clips into a 1080x1920 reel following plan.json (stdlib only; needs ffmpeg on PATH).

  python3 assemble_reel.py --plan plan.json --clips ./clips --out reel.mp4 [--audio music.mp3] [--speech]

* One segment per shot (clips are cycled and looped if shorter than the shot).
* Subject preservation: only scale/crop/fps - no colour, LUT or face edits.
* Audio: loudnorm to the plan target (-14 LUFS / -1 dBTP). --speech also trims silences > 0.75 s.
* No --audio: a silent 48 kHz stereo AAC track is synthesised so players never see a missing stream.
"""
import argparse, glob, json, os, subprocess, sys, tempfile


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        sys.exit("ffmpeg failed:\\n" + r.stderr[-2000:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", required=True); ap.add_argument("--clips", required=True)
    ap.add_argument("--out", default="reel.mp4"); ap.add_argument("--audio"); ap.add_argument("--speech", action="store_true")
    a = ap.parse_args()
    plan = json.load(open(a.plan, encoding="utf-8")); b = plan["baseline"]
    clips = sorted(sum((glob.glob(os.path.join(a.clips, e)) for e in ("*.mp4", "*.mov", "*.mkv", "*.webm")), []))
    if not clips:
        sys.exit("no clips found in " + a.clips)
    vf = (f"scale={b['width']}:{b['height']}:force_original_aspect_ratio=increase,crop={b['width']}:{b['height']},"
          f"fps={b['fps']},setsar=1,format=yuv420p")
    total = plan["shots"][-1]["end"]
    with tempfile.TemporaryDirectory() as tmp:
        lst = os.path.join(tmp, "list.txt"); lines = []
        for i, s in enumerate(plan["shots"]):
            seg = os.path.join(tmp, f"seg{i:03d}.mp4")
            run(["ffmpeg", "-y", "-v", "error", "-stream_loop", "-1", "-i", clips[i % len(clips)], "-t", f"{s['end']-s['start']:.3f}",
                 "-an", "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", seg])
            lines.append("file '" + seg.replace("'", "'\\\\''") + "'")
        open(lst, "w").write("\\n".join(lines))
        cmd = ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst]
        if a.audio:
            af = f"loudnorm=I={b['lufs']}:TP={b['true_peak']}:LRA=11"
            if a.speech:
                af = f"silenceremove=stop_periods=-1:stop_duration={plan['audio']['silence_trim_sec']}:stop_threshold=-50dB," + af
            cmd += ["-i", a.audio, "-af", af]
        else:
            cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        cmd += ["-map", "0:v", "-map", "1:a", "-t", f"{total:.3f}", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                "-movflags", "+faststart", a.out]
        run(cmd)
    print("wrote", a.out)


if __name__ == "__main__":
    main()
'''


def blender_script(plan: dict) -> str:
    payload = json.dumps({"shots": plan["shots"], "fps": plan["baseline"]["fps"]})
    return f'''"""Blender 3.6+/4.x scene generator. Run:  blender -b -P blender_scene.py
Builds a placeholder hero scene, three-point lighting and a keyframed camera that follows the shot list."""
import json
import bpy
from mathutils import Vector

PLAN = json.loads({payload!r})
FPS = PLAN["fps"]
DIST = {{"ECU": 1.6, "CU": 2.6, "MS": 4.5, "WS": 9.0, "OTS": 3.2, "low-angle": 3.4, "top-down": 5.0, "tracking": 4.0, "dutch": 3.5, "insert": 1.4}}


def build():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.resolution_x, sc.render.resolution_y, sc.render.fps = 1080, 1920, FPS
    for engine in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
        try:
            sc.render.engine = engine
            break
        except TypeError:
            continue
    bpy.ops.mesh.primitive_plane_add(size=30, location=(0, 0, 0))
    bpy.ops.mesh.primitive_ico_sphere_add(radius=0.8, location=(0, 0, 0.8))
    for name, loc, energy in (("Key", (4, -4, 5), 900), ("Fill", (-4, -3, 2), 300), ("Rim", (0, 5, 4), 700)):
        bpy.ops.object.light_add(type="AREA", location=loc)
        bpy.context.object.name = name
        bpy.context.object.data.energy = energy
    cam_data = bpy.data.cameras.new("OrionCam")
    cam = bpy.data.objects.new("OrionCam", cam_data)
    sc.collection.objects.link(cam)
    sc.camera = cam
    return sc, cam


def keyframe(cam, shot):
    f0, f1 = int(shot["start"] * FPS) + 1, max(int(shot["end"] * FPS), int(shot["start"] * FPS) + 2)
    d = DIST.get(shot["type"], 4.0)
    a, b = d, d
    move = shot["move"]
    if move in ("push-in", "dolly-zoom"):
        b = d * 0.7
    elif move == "pull-back":
        a, b = d * 0.7, d
    x0 = x1 = 0.0
    if move == "pan-left":
        x0, x1 = 0.8, -0.8
    elif move == "pan-right":
        x0, x1 = -0.8, 0.8
    elif move == "orbit":
        x0, x1 = -1.5, 1.5
    z = 2.2 if shot["type"] == "top-down" else (0.4 if shot["type"] == "low-angle" else 1.2)
    for frame, dist, x in ((f0, a, x0), (f1, b, x1)):
        cam.location = Vector((x, -dist, z))
        direction = Vector((0, 0, 0.9)) - cam.location
        cam.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
        cam.keyframe_insert("location", frame=frame)
        cam.keyframe_insert("rotation_euler", frame=frame)
    return f1


def main():
    sc, cam = build()
    last = 1
    for shot in PLAN["shots"]:
        last = keyframe(cam, shot)
    sc.frame_start, sc.frame_end = 1, last
    bpy.ops.wm.save_as_mainfile(filepath="//orion_scene.blend")
    print("saved orion_scene.blend; render with: blender -b orion_scene.blend -a")


if __name__ == "__main__":
    main()
'''


def timeline_2d(plan: dict) -> dict:
    fps = plan["baseline"]["fps"]; tracks = []
    for s in plan["shots"]:
        d = s["end"] - s["start"]
        tracks.append({"shot": s["n"], "start": s["start"], "end": s["end"], "layers": [
            {"name": "background", "keys": [{"t": 0, "props": {"scale": 1.0}, "ease": "ease-in-out"}, {"t": d, "props": {"scale": 1.08}, "ease": "ease-in-out"}]},
            {"name": "subject", "principles": ["anticipation", "arcs", "follow-through", "squash-and-stretch"], "keys": [
                {"t": 0, "props": {"y": 0, "sx": 1.0, "sy": 1.0}, "ease": "ease-out"},
                {"t": round(d * 0.2, 2), "props": {"y": 30, "sx": 1.08, "sy": 0.92}, "ease": "ease-in"},
                {"t": round(d * 0.55, 2), "props": {"y": -140, "sx": 0.94, "sy": 1.08}, "ease": "ease-out-back"},
                {"t": d, "props": {"y": 0, "sx": 1.0, "sy": 1.0}, "ease": "ease-out"}]},
            {"name": "overlay_text", "keys": [{"t": 0, "props": {"opacity": 0}, "ease": "linear"}, {"t": min(0.25, d), "props": {"opacity": 1}, "ease": "ease-out"}]}],
            "camera": s["move"], "frames": [int(s["start"] * fps), int(s["end"] * fps)]})
    return {"fps": fps, "size": [plan["baseline"]["width"], plan["baseline"]["height"]], "tracks": tracks}
