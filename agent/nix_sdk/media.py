"""Deterministic video analysis with ffmpeg/ffprobe only: shot cuts, pacing, loudness, silence -> a compact 'Visual DNA'."""
from __future__ import annotations
import json, re, shutil, subprocess
from pathlib import Path


def _need():
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        raise RuntimeError("ffmpeg and ffprobe are required for video analysis")


def probe(path: str) -> dict:
    _need()
    r = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise RuntimeError("ffprobe failed: " + r.stderr[:200])
    j = json.loads(r.stdout); v = next((s for s in j["streams"] if s["codec_type"] == "video"), None)
    if not v:
        raise RuntimeError("no video stream")
    num, den = (v.get("avg_frame_rate") or "0/1").split("/")
    return {"duration": float(j["format"].get("duration", 0)), "width": v["width"], "height": v["height"], "fps": round(float(num) / float(den or 1), 2) if float(den or 1) else 0,
            "has_audio": any(s["codec_type"] == "audio" for s in j["streams"]), "bytes": int(j["format"].get("size", 0))}


def scene_cuts(path: str, threshold: float = 0.3) -> list[float]:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", path, "-vf", f"select='gt(scene,{threshold})',showinfo", "-an", "-f", "null", "-"], capture_output=True, text=True, timeout=300)
    return [round(float(m), 2) for m in re.findall(r"pts_time:([0-9.]+)", r.stderr)]


def loudness(path: str) -> dict:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", path, "-vn", "-af", "ebur128=peak=true,silencedetect=n=-40dB:d=0.3", "-f", "null", "-"], capture_output=True, text=True, timeout=300)
    t = r.stderr
    lufs = re.findall(r"\bI:\s+(-?[0-9.]+)\s+LUFS", t); peak = re.findall(r"Peak:\s+(-?[0-9.]+)\s+dBFS", t)
    sil = [float(x) for x in re.findall(r"silence_duration:\s*([0-9.]+)", t)]
    return {"lufs": float(lufs[-1]) if lufs else None, "true_peak": float(peak[-1]) if peak else None, "silence_total": round(sum(sil), 2), "silence_count": len(sil)}


def visual_dna(path: str) -> dict:
    """Numbers only (no model): everything here is measured, not guessed."""
    info = probe(path); cuts = scene_cuts(path); d = max(info["duration"], 0.01)
    edges = [0.0] + cuts + [d]; shots = [round(b - a, 2) for a, b in zip(edges, edges[1:]) if b - a > 0.05]
    avg = round(sum(shots) / len(shots), 2) if shots else d
    q = [len([c for c in cuts if i * d / 4 <= c < (i + 1) * d / 4]) for i in range(4)]
    snd = loudness(path) if info["has_audio"] else {"lufs": None, "true_peak": None, "silence_total": 0, "silence_count": 0}
    return {"duration": round(d, 2), "resolution": [info["width"], info["height"]], "aspect": "9:16" if abs(info["width"] / info["height"] - 9 / 16) < 0.03 else "other", "fps": info["fps"],
            "shots": len(shots), "cuts_per_sec": round(len(cuts) / d, 3), "avg_shot_sec": avg, "shot_lengths": shots[:40], "cuts_per_quarter": q,
            "hook_cut_within_2s": any(c <= 2.0 for c in cuts), "first_shot_sec": shots[0] if shots else d,
            "pace": "hype" if avg < 1.3 else "cinematic" if avg > 2.6 else "medium", **snd, "silence_ratio": round(snd["silence_total"] / d, 3)}


def compare_dna(draft: dict, ref: dict) -> dict:
    """Deterministic critique of a draft against a reference: returns score 0-100 and concrete fixes."""
    diffs, score = [], 100.0
    def rel(a, b): return abs(a - b) / max(abs(b), 1e-6)
    r = rel(draft["avg_shot_sec"], ref["avg_shot_sec"])
    if r > 0.25:
        score -= min(30, r * 30); diffs.append(f"Pacing: average shot {draft['avg_shot_sec']}s vs reference {ref['avg_shot_sec']}s - {'cut faster' if draft['avg_shot_sec'] > ref['avg_shot_sec'] else 'let shots breathe'}.")
    if ref.get("hook_cut_within_2s") and not draft.get("hook_cut_within_2s"):
        score -= 20; diffs.append("Hook: reference cuts within the first 2 seconds; the draft does not.")
    if ref.get("lufs") is not None and draft.get("lufs") is not None and abs(draft["lufs"] - ref["lufs"]) > 3:
        score -= 10; diffs.append(f"Loudness: {draft['lufs']} LUFS vs reference {ref['lufs']} LUFS.")
    if draft.get("silence_ratio", 0) > ref.get("silence_ratio", 0) + 0.1:
        score -= 10; diffs.append("Silence: more dead air than the reference; trim pauses.")
    if draft.get("aspect") != "9:16":
        score -= 15; diffs.append("Format: draft is not 9:16 vertical.")
    dq, rq = draft["cuts_per_quarter"], ref["cuts_per_quarter"]
    if sum(dq) and sum(rq) and (dq[0] / sum(dq)) < (rq[0] / sum(rq)) - 0.15:
        score -= 10; diffs.append("Energy curve: the reference front-loads cuts; the draft starts slower.")
    return {"score": round(max(score, 0), 1), "diffs": diffs or ["Draft matches the reference's measured pacing and format."]}


def proxy_for_inline(path: str, out: str, max_bytes: int = 14_000_000) -> str:
    """Shrink a video so it fits an inline model request (keeps audio, motion and timing)."""
    _need()
    for width, crf in ((480, 30), (360, 33), (270, 36)):
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", path, "-vf", f"scale={width}:-2", "-r", "24", "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf),
                        "-c:a", "aac", "-b:a", "48k", "-ac", "1", "-movflags", "+faststart", out], check=True, timeout=600)
        if Path(out).stat().st_size <= max_bytes:
            return out
    raise RuntimeError("video too long to send inline; trim it to a shorter clip")
