"""Export the studio timeline with FFmpeg, matching what the editor's monitor draws."""
from __future__ import annotations

import os
import shutil
import tempfile
import time
from pathlib import Path

import media_tools
import video_studio

_IMAGES = video_studio.KINDS["image"]
_FONTS = ("C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf",
          "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf")

# rows of the colour matrix per look; the same table drives the editor's monitor (videostudio.js)
LOOKS = {
    "cinematic": (1.12, 0, -0.06, -0.02, 1.02, 0, -0.08, 0.04, 1.06),
    "warm": (1.1, 0, 0, 0, 1.01, 0, 0, 0, 0.86),
    "cool": (0.88, 0, 0, 0, 1.0, 0, 0, 0, 1.13),
    "vivid": (1.28, -0.25, -0.03, -0.07, 1.1, -0.03, -0.07, -0.25, 1.32),
    "mono": (0.2126, 0.7152, 0.0722, 0.2126, 0.7152, 0.0722, 0.2126, 0.7152, 0.0722),
    "vintage": (0.393, 0.769, 0.189, 0.349, 0.686, 0.168, 0.272, 0.534, 0.131),
}
_CHANNELS = ("rr", "rg", "rb", "gr", "gg", "gb", "br", "bg", "bb")


def _ease(start: float, duration: float) -> str:
    return f"(1-pow(1-clip((t-{start:.3f})/{duration:.3f},0,1),3))"


def _has_sound(path: Path) -> bool:
    return bool(media_tools.run("ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
                                "stream=index", "-of", "csv=p=0", str(path)).strip())


def _length(clip: dict) -> float:
    return clip["duration"] if "duration" in clip else (clip["out"] - clip["in"]) / clip.get("speed", 1)


def _tempo(speed: float) -> str:
    parts = []
    while speed < 0.5:  # atempo starts at 0.5
        parts.append("atempo=0.5")
        speed /= 0.5
    return ",".join(parts + [f"atempo={speed:.4f}"])


def build(timeline: dict, resolve, work: Path) -> tuple[list[str], float]:
    """FFmpeg arguments (without the output file) for a cleaned timeline. Writes into `work`."""
    tracks = timeline["tracks"]
    width, height = timeline["width"] // 2 * 2, timeline["height"] // 2 * 2
    fps = timeline["fps"]
    total = max((c["start"] + _length(c) for track in tracks.values() for c in track), default=0)
    if total <= 0:
        raise ValueError("the timeline is empty")

    inputs: list[str] = []
    graph = [f"color=c=black:s={width}x{height}:r={fps}:d={total:.3f}[base]"]
    sounds: list[str] = []
    picture, number = "base", 0

    for track in ("video", "audio"):
        for clip in sorted(tracks[track], key=lambda c: c["start"]):
            src = Path(resolve(clip["src"]))
            if not src.is_file():
                raise ValueError(f"file not found: {clip['src']}")
            start, length = clip["start"], _length(clip)
            image = src.suffix.lower() in _IMAGES
            if image:
                inputs += ["-loop", "1", "-t", f"{length:.3f}", "-i", str(src)]
            else:
                inputs += ["-ss", f"{clip['in']:.3f}", "-t", f"{clip['out'] - clip['in']:.3f}", "-i", str(src)]
            speed = clip.get("speed", 1)
            if track == "video":
                b, c = clip["brightness"], clip["contrast"]
                curve = f"clip((val*{b}-128)*{c}+128,0,255)"  # CSS brightness() then contrast()
                chain = [f"setpts=(PTS-STARTPTS)/{speed}", f"fps={fps}",
                         f"scale={width}:{height}:force_original_aspect_ratio=decrease", "format=rgba",
                         f"lutrgb=r='{curve}':g='{curve}':b='{curve}'"]
                if clip["look"] in LOOKS:
                    chain.append("colorchannelmixer=" + ":".join(f"{n}={v}" for n, v in zip(_CHANNELS, LOOKS[clip["look"]])))
                chain += ["format=yuva444p", f"eq=saturation={clip['saturation']}"]
                if clip["transition"] in ("fade", "zoom"):
                    chain.append(f"fade=t=in:st=0:d={min(clip['transDur'], length):.3f}:alpha=1")
                if clip["fadeIn"]:
                    chain.append(f"fade=t=in:st=0:d={min(clip['fadeIn'], length):.3f}:alpha=1")
                if clip["fadeOut"]:
                    fade = min(clip["fadeOut"], length)
                    chain.append(f"fade=t=out:st={length - fade:.3f}:d={fade:.3f}:alpha=1")
                chain.append(f"setpts=PTS+{start:.3f}/TB")
                # motion and transitions: the size and place change on every frame
                move, enter = clip["motion"], clip["transition"]
                done = f"clip((t-{start:.3f})/{length:.3f},0,1)"
                arrive = _ease(start, clip["transDur"])
                zoom = {"zoom-in": f"(1+0.15*{done})", "zoom-out": f"(1.15-0.15*{done})",
                        "pan-left": "1.15", "pan-right": "1.15"}.get(move, "1")
                if enter == "zoom":
                    zoom += f"*(0.6+0.4*{arrive})"
                if zoom != "1":
                    chain.append(f"scale=w='trunc(iw*{zoom}/2)*2':h='trunc(ih*{zoom}/2)*2':eval=frame")
                x, y = "(W-w)/2", "(H-h)/2"
                if move in ("pan-left", "pan-right"):
                    x += f"{'+' if move == 'pan-left' else '-'}W*0.075*(1-2*{done})"
                if enter == "slide-left":
                    x += f"+W*(1-{arrive})"
                if enter == "slide-up":
                    y += f"+H*(1-{arrive})"
                if enter == "slide-right":
                    x += f"-W*(1-{arrive})"
                graph.append(f"[{number}:v]{','.join(chain)}[v{number}]")
                window = f"enable='gte(t,{start:.3f})*lt(t,{start + length:.3f})'"
                graph.append(f"[{picture}][v{number}]overlay=x='{x}':y='{y}':eof_action=pass:{window}[o{number}]")
                picture = f"o{number}"
                if enter == "flash":  # a white frame that dies away over the cut
                    last = min(clip["transDur"], length)
                    graph.append(f"color=c=white:s={width}x{height}:r={fps}:d={last:.3f},format=rgba,"
                                 f"fade=t=out:st=0:d={last:.3f}:alpha=1,setpts=PTS+{start:.3f}/TB[w{number}]")
                    graph.append(f"[{picture}][w{number}]overlay=eof_action=pass:{window}[l{number}]")
                    picture = f"l{number}"
                if clip["vignette"] > 0:
                    edge = f"255*{clip['vignette']:.3f}*clip(hypot(X-W/2,Y-H/2)/hypot(W/2,H/2)*2-1,0,1)"
                    graph.append(f"color=c=black:s={width}x{height}:r=1:d=1,format=rgba,"
                                 f"geq=r=0:g=0:b=0:a='{edge}'[m{number}]")
                    graph.append(f"[{picture}][m{number}]overlay=eof_action=repeat:{window}[g{number}]")
                    picture = f"g{number}"
                if clip["grain"] > 0:
                    graph.append(f"[{picture}]noise=c0s={round(clip['grain'] * 30)}:c0f=t:{window}[n{number}]")
                    picture = f"n{number}"
            if not image and clip["volume"] > 0 and _has_sound(src):
                graph.append(f"[{number}:a]{_tempo(speed)},volume={clip['volume']},aresample=48000,"
                             f"adelay={int(start * 1000)}:all=1[a{number}]")
                sounds.append(f"[a{number}]")
            number += 1

    # element layers: cut-out pictures that are placed, sized and animated on top of the frame
    for clip in sorted(tracks["elements"], key=lambda c: c["start"]):
        src = Path(resolve(clip["src"]))
        if not src.is_file() or src.suffix.lower() not in _IMAGES:
            raise ValueError(f"not an image: {clip['src']}")
        start, length, anim = clip["start"], clip["duration"], clip["anim"]
        inputs += ["-loop", "1", "-t", f"{length:.3f}", "-i", str(src)]
        wide = max(2, round(clip["width"] * width / 2) * 2)
        chain = ["setpts=PTS-STARTPTS", f"fps={fps}", f"scale={wide}:-2", "format=rgba"]
        if anim not in ("none", "float"):
            chain.append(f"fade=t=in:st=0:d={min(0.3, length):.3f}:alpha=1")
        chain.append(f"setpts=PTS+{start:.3f}/TB")
        if anim == "pop":
            grow = f"(0.6+0.4*{_ease(start, 0.35)})"
            chain.append(f"scale=w='trunc(iw*{grow}/2)*2':h='trunc(ih*{grow}/2)*2':eval=frame")
        x, y = f"{clip['x'] * width:.1f}-w/2", f"{clip['y'] * height:.1f}-h/2"
        if anim == "rise":
            y += f"+{height * 0.05:.1f}*(1-{_ease(start, 0.45)})"
        if anim == "slide-left":
            x += f"+W*(1-{_ease(start, 0.5)})"
        if anim == "float":
            y += f"+{height * 0.008:.1f}*sin(2*PI*(t-{start:.3f})/2.4)"
        window = f"enable='gte(t,{start:.3f})*lt(t,{start + length:.3f})'"
        graph.append(f"[{number}:v]{','.join(chain)}[e{number}]")
        layer = f"e{number}"
        if clip["shadow"] > 0:  # a blurred black copy, offset downwards
            drop = f"{height * 0.012:.1f}"
            graph.append(f"[{layer}]split[f{number}][s{number}]")
            graph.append(f"[s{number}]lutrgb=r=0:g=0:b=0,colorchannelmixer=aa={0.6 * clip['shadow']:.3f},"
                         f"pad=iw+80:ih+80:40:40:color=black@0:eval=frame,gblur=sigma=12[d{number}]")
            graph.append(f"[{picture}][d{number}]overlay=x='{x}':y='{y}+{drop}':eof_action=pass:{window}[h{number}]")
            picture, layer = f"h{number}", f"f{number}"
        graph.append(f"[{picture}][{layer}]overlay=x='{x}':y='{y}':eof_action=pass:{window}[p{number}]")
        picture = f"p{number}"
        number += 1

    font = next((f for f in _FONTS if Path(f).is_file()), None)
    if tracks["titles"] and font:
        shutil.copyfile(font, work / "font.ttf")  # a bare name needs no filter-graph escaping
    scale = min(width, height) / 1080  # the shorter side, so vertical video is not oversized
    texts = []
    for i, title in enumerate(tracks["titles"]):
        for j, line in enumerate(title["text"].split("\n")):
            if not line.strip():
                continue
            y = title["y"] * height + j * title["size"] * 1.15 * scale
            anim, from_, to = title["anim"], title["start"], title["start"] + title["duration"]
            points = max(4, round(title["size"] * scale))
            size = str(points)
            across = f"{title['x'] * width:.1f}-tw/2"
            place = f"{y:.1f}-th/2"
            extra = ""
            if anim != "none":
                extra = f"alpha='clip(min((t-{from_:.3f})/0.3,({to:.3f}-t)/0.3),0,1)':"
            if anim == "rise":
                place += f"+{height * 0.05:.1f}*(1-{_ease(from_, 0.45)})"
            if anim == "pop":
                size = f"'{size}*(0.6+0.4*{_ease(from_, 0.35)})'"
            if anim == "bounce":
                place += f"-{height * 0.06:.1f}*abs(cos(12*(t-{from_:.3f})))*exp(-6*(t-{from_:.3f}))"
            if anim == "shake":
                across += f"+{width * 0.015:.1f}*sin(60*(t-{from_:.3f}))*max(0,1-(t-{from_:.3f})/0.5)"
            if anim == "boxed":
                extra += f"box=1:boxcolor=black@0.55:boxborderw={round(points * 0.25)}:"
            # (words shown, from, until): the typewriter adds one character at a time, the rest show the line at once
            steps = [(line, from_, to)]
            if anim == "typewriter":
                extra = ""
                typed = sum(len(x) for x in title["text"].split("\n")[:j])
                ats = [from_ + (typed + n) / 20 for n in range(len(line))] + [to]
                steps = [(line[:n + 1], ats[n], min(ats[n + 1], to)) for n in range(len(line)) if ats[n] < to]
            for n, (words, since, until) in enumerate(steps):
                name = f"t{i}_{j}_{n}.txt"
                (work / name).write_text(words, encoding="utf-8")
                texts.append(
                    "drawtext=" + ("fontfile=font.ttf:" if font else "") + f"textfile={name}:expansion=none:"
                    f"fontsize={size}:fontcolor=0x{title['color'][1:]}:{extra}"
                    f"shadowcolor=black@0.65:shadowx=2:shadowy=2:x='{across}':y='{place}':"
                    f"enable='gte(t,{since:.3f})*lt(t,{until:.3f})'")
    graph.append(f"[{picture}]{','.join(texts + ['format=yuv420p'])}[vout]")
    if sounds:
        graph.append(f"{''.join(sounds)}amix=inputs={len(sounds)}:normalize=0:dropout_transition=0,apad[aout]")

    (work / "graph.txt").write_text(";\n".join(graph), encoding="utf-8")
    args = ["-v", "error", "-y", *inputs, media_tools.graph_option(), "graph.txt", "-map", "[vout]"]
    if sounds:
        args += ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
    args += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-movflags", "+faststart", "-t", f"{total:.3f}"]
    return args, total


def render(folder: Path, data, resolve) -> dict:
    """Write video/exports/orion-video-<time>.mp4 under the project folder."""
    timeline = video_studio.clean(data)
    name = f"orion-video-{time.strftime('%Y-%m-%d-%H-%M-%S')}.mp4"
    out = folder / "video" / "exports" / name
    out.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    with tempfile.TemporaryDirectory(prefix="orion-render-") as work:
        args, total = build(timeline, resolve, Path(work))
        part = Path(work) / name
        media_tools.run("ffmpeg", *args, str(part), timeout=3600, cwd=work)
        shutil.move(str(part), out)
    return {"path": f"video/exports/{name}", "name": name, "seconds": round(total, 2),
            "took": round(time.time() - started, 1), "size": os.path.getsize(out)}
