"""Smart Workspace Context Ranker & Forensic CriticSubagent (Code + JSON + HTML + PPTX + Deep MP4/Visual QA)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Tuple

from ..base import AgentContext, AgentResult, BaseAgent

_SKIP_DIRS = {
    ".git", "node_modules", "__pycache__", ".venv", "venv",
    "data", ".orion_adk_outputs", ".orion_adk_checkpoints", ".orion_adk_memory", "dist", "build",
}
_CODE_EXTS = {".py", ".js", ".ts", ".tsx", ".jsx", ".html", ".css", ".json", ".md", ".yaml", ".yml", ".ps1"}


def rank_relevant_files(workspace: str, goal: str, top_k: int = 8) -> List[Dict[str, object]]:
    """Score workspace files by lexical relevance to the user goal for focused LLM context."""
    ws = Path(workspace)
    tokens = [w for w in re.findall(r"[a-z0-9_]{3,}", (goal or "").lower())]
    if not tokens or not ws.exists():
        return []

    scored: List[Tuple[int, Path]] = []
    scanned = 0
    for p in ws.rglob("*"):
        if any(part in _SKIP_DIRS for part in p.parts):
            continue
        if not p.is_file() or p.suffix.lower() not in _CODE_EXTS:
            continue
        scanned += 1
        if scanned > 600:
            break
        rel_low = str(p.relative_to(ws)).lower()
        score = sum(3 for t in tokens if t in rel_low)
        if score == 0:
            try:
                head = p.read_text(encoding="utf-8", errors="ignore")[:1800].lower()
                score = sum(1 for t in tokens if t in head)
            except Exception:
                score = 0
        if score > 0:
            scored.append((score, p))

    scored.sort(key=lambda x: (-x[0], len(str(x[1]))))
    return [
        {"path": str(p.relative_to(ws)).replace("\\", "/"), "score": s}
        for s, p in scored[:top_k]
    ]


def _audit_mp4_forensic(p: Path) -> Tuple[List[str], Dict[str, object]]:
    """Forensic MP4 QA: stream integrity, EBU R128 integrated LUFS & True Peak, and black/freeze detection."""
    issues: List[str] = []
    metrics: Dict[str, object] = {"file": p.name}
    if not shutil.which("ffprobe"):
        return issues, metrics
    try:
        pr = subprocess.run(
            ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(p)],
            capture_output=True, text=True, timeout=20,
        )
        if pr.returncode != 0:
            return [f"ffprobe failed on {p.name}: {(pr.stderr or '')[:200]}"], metrics
        meta = json.loads(pr.stdout or "{}")
        streams = meta.get("streams") or []
        v_streams = [s for s in streams if s.get("codec_type") == "video"]
        a_streams = [s for s in streams if s.get("codec_type") == "audio"]
        dur = float(meta.get("format", {}).get("duration") or 0.0)
        metrics["duration_sec"] = round(dur, 2)
        if not v_streams:
            issues.append(f"Missing video stream in {p.name}")
        else:
            vw = int(v_streams[0].get("width") or 0)
            vh = int(v_streams[0].get("height") or 0)
            sar = str(v_streams[0].get("sample_aspect_ratio") or "1:1")
            dar = str(v_streams[0].get("display_aspect_ratio") or "")
            metrics["resolution"] = f"{vw}x{vh}"
            metrics["sar"] = sar
            metrics["dar"] = dar
            if sar not in ("1:1", "N/A", "0:1", ""):
                issues.append(f"Non-square SAR ({sar}, DAR={dar}) causing distorted video proportions in {p.name}; must normalize setsar=1")
        if dur < 1.0:
            issues.append(f"Rendered video too short ({dur:.2f}s) in {p.name}")
        if not a_streams:
            issues.append(f"Missing audio stream in {p.name}")
        elif shutil.which("ffmpeg"):
            # EBU R128 Integrated Loudness & True Peak audit
            lr = subprocess.run(
                ["ffmpeg", "-i", str(p), "-af", "ebur128=peak=true", "-f", "null", "-"],
                capture_output=True, text=True, timeout=45,
            )
            in_summary = False
            lufs_i = None
            true_peak = None
            for line in (lr.stderr or "").splitlines():
                s = line.strip()
                if s.endswith("Summary:"):
                    in_summary = True
                elif in_summary and s.startswith("I:"):
                    try:
                        lufs_i = float(s.split("I:")[-1].replace("LUFS", "").strip())
                    except Exception:
                        pass
                elif in_summary and s.startswith("Peak:"):
                    try:
                        true_peak = float(s.split("Peak:")[-1].replace("dBFS", "").strip())
                    except Exception:
                        pass
            if lufs_i is not None:
                metrics["integrated_lufs"] = lufs_i
                if lufs_i < -20.0 or lufs_i > -10.0:
                    issues.append(f"Audio loudness out of broadcast range ({lufs_i:.1f} LUFS; target -14 LUFS) in {p.name}")
            if true_peak is not None:
                metrics["true_peak_dbfs"] = true_peak
                if true_peak > -0.8:
                    issues.append(f"Audio True Peak too hot ({true_peak:.1f} dBFS > -0.8 dBFS) in {p.name}")

            # Black-frame & freeze-frame check
            bf = subprocess.run(
                ["ffmpeg", "-i", str(p), "-vf", "blackdetect=d=0.35:pix_th=0.10,freezedetect=n=-60dB:d=2.0", "-f", "null", "-"],
                capture_output=True, text=True, timeout=45,
            )
            black_hits = [ln for ln in (bf.stderr or "").splitlines() if "black_duration:" in ln]
            freeze_hits = [ln for ln in (bf.stderr or "").splitlines() if "freeze_duration:" in ln]
            metrics["black_segments"] = len(black_hits)
            metrics["freeze_segments"] = len(freeze_hits)
            if black_hits:
                issues.append(f"Detected {len(black_hits)} black-frame segment(s) in {p.name}")
            if freeze_hits:
                issues.append(f"Detected {len(freeze_hits)} frozen-frame segment(s) in {p.name}")
    except Exception as exc:
        issues.append(f"MP4 audit error for {p.name}: {exc}")
    return issues, metrics


def _audit_beat_alignment(out_dir: Path) -> List[str]:
    """Verify multi-clip editorial beats snap cleanly to assembled clip boundaries (no mid-sentence cuts)."""
    sb_p = out_dir / "video_storyboard.json"
    neon_p = out_dir / "neon_refinement.json"
    if not (sb_p.exists() and neon_p.exists()):
        return []
    try:
        sb = json.loads(sb_p.read_text(encoding="utf-8"))
        neon = json.loads(neon_p.read_text(encoding="utf-8"))
        segs = sb.get("multiclip_assembly", {}).get("segments_used") or []
        beats = neon.get("beats") or []
        if len(segs) < 2 or len(beats) < 2:
            return []
        seg_cuts = [float(s["timeline_start"]) for s in segs]
        misaligned = [
            round(float(b["start"]), 2)
            for b in beats[1:]
            if min(abs(float(b["start"]) - sc) for sc in seg_cuts) > 0.5
        ]
        if misaligned:
            return [f"Misaligned mid-sentence beat cuts (>0.5s off clip boundaries): {misaligned}"]
    except Exception:
        return []
    return []


class CriticSubagent(BaseAgent):
    """Adversarial self-review agent that audits deliverables (code, JSON, HTML, PPTX, and forensic MP4/beat QA)."""

    name = "CriticSubagent"
    model_tier = "orchestrator"
    description = "Reviews generated files for integrity, syntax validity, forensic MP4 loudness/visual QA, and beat alignment."

    def execute(self, ctx: AgentContext) -> AgentResult:
        issues: List[str] = []
        media_metrics: Dict[str, object] = {}
        checked = 0
        checked_dirs: set[Path] = set()

        for fpath in list(ctx.written_files):
            p = Path(fpath)
            checked += 1
            if not p.exists():
                issues.append(f"Missing expected output file: {fpath}")
                continue
            if p.stat().st_size == 0:
                issues.append(f"Empty output file: {fpath}")
                continue
            checked_dirs.add(p.parent)
            suf = p.suffix.lower()
            if suf == ".json":
                try:
                    json.loads(p.read_text(encoding="utf-8"))
                except Exception as exc:
                    issues.append(f"Invalid JSON in {p.name}: {exc}")
            elif suf == ".html":
                html_txt = p.read_text(encoding="utf-8", errors="ignore")
                if "<html" not in html_txt.lower() or "</html>" not in html_txt.lower():
                    issues.append(f"Incomplete HTML document in {p.name}")
                if "<script" in html_txt.lower() and "</script>" not in html_txt.lower():
                    issues.append(f"Unclosed <script> tag in {p.name}")
            elif suf == ".svg":
                svg_txt = p.read_text(encoding="utf-8", errors="ignore")
                if "<svg" not in svg_txt.lower() or "</svg>" not in svg_txt.lower():
                    issues.append(f"Invalid SVG markup in {p.name}")
            elif suf in (".mp4", ".mov", ".mkv", ".webm"):
                m_issues, m_stats = _audit_mp4_forensic(p)
                issues.extend(m_issues)
                media_metrics[p.name] = m_stats
            elif suf == ".pptx":
                try:
                    from pptx import Presentation  # type: ignore

                    prs = Presentation(str(p))
                    sw, sh = int(prs.slide_width), int(prs.slide_height)
                    if len(prs.slides) == 0:
                        issues.append(f"Empty presentation (0 slides) in {p.name}")
                    for si, slide in enumerate(prs.slides, start=1):
                        for shp in slide.shapes:
                            left = int(getattr(shp, "left", 0) or 0)
                            top = int(getattr(shp, "top", 0) or 0)
                            w = int(getattr(shp, "width", 0) or 0)
                            h = int(getattr(shp, "height", 0) or 0)
                            if left < 0 or top < 0 or (left + w) > sw + 50000 or (top + h) > sh + 50000:
                                issues.append(f"OFF_SLIDE shape on slide {si} in {p.name}")
                except ImportError:
                    pass
                except Exception as exc:
                    issues.append(f"Corrupt PPTX {p.name}: {exc}")

        for d in checked_dirs:
            issues.extend(_audit_beat_alignment(d))

        ctx.state["critic_checked"] = checked
        ctx.state["critic_issues"] = issues
        ctx.state["critic_media_metrics"] = media_metrics
        ctx.emit(
            "verify",
            self.name,
            f"Critic audited {checked} file(s): {'PASS' if not issues else str(len(issues)) + ' issue(s)'}",
            {"checked": checked, "issues": issues, "media_metrics": media_metrics},
        )
        return AgentResult(
            ok=len(issues) == 0,
            agent=self.name,
            summary=f"Critic audited {checked} deliverable(s) ({len(issues)} issue(s)).",
            outputs={"checked": checked, "issues": issues, "media_metrics": media_metrics},
            issues=issues,
        )
