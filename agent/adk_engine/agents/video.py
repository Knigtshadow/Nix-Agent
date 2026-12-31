"""Video Editing & Motion Graphics Specialist Subagent (Orion ADK + Google gemini-4-neon)."""

from __future__ import annotations

import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, List

from ..base import AgentContext, AgentResult, BaseAgent
from ..llm_bridge import call_adk_llm_structured
from ..self_improvement import SelfImprovementEngine
from ..cinema_knowledge import (
    get_director_knowledge_brief,
    search_animation_recipes,
    seed_cinema_knowledge_into_memory,
)
from ..autonomous_reel_pipeline import render_autonomous_viral_reel
from ..viral_reel_engine import (
    analyze_video_content,
    assemble_multiclip_highlights,
    build_viral_reel_plan,
    generate_ae_viral_reel_jsx,
    generate_lab_cutout_renderer_py,
    generate_premiere_assembly_jsx,
    package_montage_bundle,
    refine_edit_plan_with_neon,
    render_viral_reel_video,
)

_VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v")


class VideoSubagent(BaseAgent):
    """Handles multi-clip video assembly, Google gemini-4-neon Claude-Code-style refinement, and FFmpeg/AE-PPro renders."""

    name = "VideoSubagent"
    model_tier = "generalist"  # Resolves to gemini-4-neon in MODEL_ROUTING
    director_model = "claude-sonnet-4-5"
    neon_refinement_model = "gemini-4-neon"
    description = "Plans, assembles, and refines multi-clip videos using Google gemini-4-neon to match Claude Code video editing."

    def _discover_input_videos(self, ctx: AgentContext, ws: Path) -> List[str]:
        found: List[str] = []
        # 1. Explicit directory of videos
        raw_dir = str(ctx.state.get("input_video_dir") or "").strip()
        if raw_dir:
            dpath = Path(raw_dir)
            if not dpath.is_absolute():
                dpath = (ws / raw_dir).resolve()
            if dpath.is_dir():
                for f in sorted(dpath.iterdir()):
                    if f.is_file() and f.suffix.lower() in _VIDEO_EXTS:
                        found.append(str(f))

        # 2. Explicit list of videos
        for item in ctx.state.get("input_videos") or []:
            cand = Path(str(item))
            if not cand.is_absolute():
                cand = (ws / str(item)).resolve()
            if cand.is_file() and str(cand) not in found:
                found.append(str(cand))

        # 3. Single input_video or context_files
        raw_single = str(ctx.state.get("input_video") or "").strip()
        if raw_single:
            cand = Path(raw_single)
            if not cand.is_absolute():
                cand = (ws / raw_single).resolve()
            if cand.is_file() and str(cand) not in found:
                found.append(str(cand))
        for cf in ctx.state.get("context_files") or []:
            if str(cf).lower().endswith(_VIDEO_EXTS):
                cand = Path(str(cf))
                if not cand.is_absolute():
                    cand = (ws / str(cf)).resolve()
                if cand.is_file() and str(cand) not in found:
                    found.append(str(cand))
        # 4. Fallback: extract explicit video file path(s) referenced in ctx.goal
        if not found and ctx.goal:
            ext_pat = "|".join(re.escape(e.lstrip(".")) for e in _VIDEO_EXTS)
            for m in re.finditer(rf"([A-Za-z]:\\[^\s\"']+?\.(?:{ext_pat})|/[^\s\"']+?\.(?:{ext_pat}))", ctx.goal, re.IGNORECASE):
                cand = Path(m.group(1).rstrip(".,;:)]}'\""))
                if cand.is_file() and str(cand) not in found:
                    found.append(str(cand))
        # 4. Extract video path from ctx.goal
        import re as _re
        for m in _re.findall(r"(/[^\s\'\"]+\.(?:mp4|mov|mkv|webm|avi|m4v))", ctx.goal or "", flags=_re.IGNORECASE):
            cand = Path(m)
            if cand.is_file() and str(cand) not in found:
                found.append(str(cand))
        return found

    def _neon_refine_callback(self, ctx: AgentContext):
        """Returns a live LLM refinement callable routed through ADK llm_bridge using the user's selected model."""
        neon_model = str(
            ctx.state.get("neon_model")
            or ctx.executor_model
            or ctx.orchestrator_model
            or self.neon_refinement_model
        )

        def _call(sys_inst: str, prompt: str) -> str | None:
            # Skip external CLI if caller or env explicitly disabled live LLM
            if ctx.state.get("offline_mode") or os.environ.get("ORION_ADK_LIVE_LLM", "1") == "0":
                return None
            resp = call_adk_llm_structured(
                prompt=prompt,
                system_instruction=sys_inst,
                model=neon_model,
                workspace=ctx.workspace,
                tier="generalist",
                effort="High",
                timeout=45.0,
                live=False if ctx.state.get("offline_mode") else None,
            )
            return resp.text if resp and resp.ok else None

        return _call

    def _render_llm_motion_graphics_mp4(
        self,
        ctx: AgentContext,
        out_dir: Path,
        mp4_path: Path,
        qa_sheet_path: Path,
        model_name: str,
        vid_size: str,
        director_notes: str,
    ) -> dict[str, Any]:
        """Generate and execute a custom live-LLM Python/Pillow/NumPy/FFmpeg motion graphics renderer for text-only prompts."""
        if ctx.state.get("offline_mode") or os.environ.get("ORION_ADK_LIVE_LLM", "1") == "0":
            return {"ok": False, "error": "Offline mode enabled; skipping live motion graphics codegen."}

        try:
            w_str, h_str = vid_size.lower().split("x", 1)
            width, height = int(w_str), int(h_str)
        except Exception:
            width, height = 1280, 720
        # Keep procedural CPU frame rendering crisp and fast (~1280x720 or 720x1280, 24fps, 8s = 192 frames)
        if width > 1280:
            width, height = 1280, 720
        elif height > 1280:
            width, height = 720, 1280
        fps = 24
        duration_sec = 8.0

        sys_inst = (
            "You are an expert Python Motion Graphics Engineer. "
            "Write ONE complete, self-contained, runnable Python 3 script that renders a rich, custom, "
            "animated motion graphics MP4 video matching the user's exact scene description. "
            "Requirements:\n"
            f"- Output file path is passed as sys.argv[1] (fallback: r'{mp4_path}').\n"
            f"- Resolution: {width}x{height}, {fps} fps, {duration_sec:.1f} seconds ({int(fps * duration_sec)} frames).\n"
            "- Use ONLY Python stdlib + numpy + PIL (Pillow: Image, ImageDraw, ImageFont, ImageFilter) + subprocess calling `ffmpeg`.\n"
            "- Pipe raw RGB24 frames directly into `ffmpeg -y -f rawvideo -vcodec rawvideo -pix_fmt rgb24 "
            f"-s {width}x{height} -r {fps} -i pipe:0 -c:v libx264 -pix_fmt yuv420p -movflags +faststart <out_mp4>`.\n"
            "- Illustrate the ACTUAL characters, environment, props, parallax depth, lighting, and kinetic typography described in the prompt — never generic abstract circles or placeholders.\n"
            "- Use smooth eased motion (walking cycle, parallax scrolling, swaying trees/elements, floating particles, spring-eased kinetic title/lower-third).\n"
            "- Load a TrueType font safely (try `C:\\Windows\\Fonts\\segoeuib.ttf`, `C:\\Windows\\Fonts\\arialbd.ttf`, `/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf`, fallback `ImageFont.load_default()`).\n"
            "- Return ONLY the Python code wrapped in ```python ... ``` fences. No prose."
        )
        base_prompt = (
            f"User Video Prompt: {ctx.goal}\n"
            f"Creative Director Notes: {director_notes[:800]}\n"
            "Write the complete Python script to render this exact motion graphics video cleanly and reliably."
        )

        script_path = out_dir / "render_motion_graphics.py"
        last_err = ""
        code = ""
        for attempt in range(2):
            prompt = base_prompt if attempt == 0 else (
                f"{base_prompt}\n\nYour previous script failed with:\n{last_err}\n\n"
                "Fix the bug completely and return ONLY the corrected ```python ... ``` script."
            )
            ctx.emit("tool", self.name, f"Generating custom motion graphics scene via {model_name} (attempt {attempt + 1}/2)…")
            resp = call_adk_llm_structured(
                prompt=prompt,
                system_instruction=sys_inst,
                model=model_name,
                workspace=ctx.workspace,
                tier="generalist",
                effort="High",
                timeout=90.0,
            )
            if not resp or not resp.ok or not resp.text:
                last_err = (resp.error if resp else "") or "Empty LLM response"
                continue
            m = re.search(r"```(?:python|py)?\s*\r?\n(.*?)```", resp.text, re.S | re.I)
            code = (m.group(1) if m else resp.text).strip()
            if not code:
                last_err = "LLM did not return Python code"
                continue
            script_path.write_text(code, encoding="utf-8")
            try:
                py_compile.compile(str(script_path), doraise=True)
            except Exception as exc:
                last_err = f"Syntax error: {exc}"
                continue

            ctx.emit("tool", self.name, f"Executing custom motion graphics renderer ({width}x{height} @ {fps}fps)…")
            try:
                proc = subprocess.run(
                    [sys.executable, str(script_path), str(mp4_path)],
                    cwd=str(out_dir),
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
            except Exception as exc:
                last_err = f"Execution timeout/error: {exc}"
                continue

            if proc.returncode == 0 and mp4_path.exists() and mp4_path.stat().st_size > 2048:
                try:
                    from ..autonomous_reel_pipeline import _build_qa_contact_sheet
                    _build_qa_contact_sheet(mp4_path, qa_sheet_path, frames_count=6)
                except Exception:
                    pass
                return {
                    "ok": True,
                    "pipeline": "llm_motion_graphics_renderer",
                    "model": resp.model or model_name,
                    "backend": resp.backend,
                    "resolution": f"{width}x{height}",
                    "fps": fps,
                    "duration_sec": duration_sec,
                    "beats_count": 4,
                    "has_audio_and_sfx": False,
                    "script_path": str(script_path),
                    "output_mp4": str(mp4_path),
                    "qa_sheet_png": str(qa_sheet_path) if qa_sheet_path.exists() else "",
                }
            last_err = (proc.stderr or proc.stdout or f"Exit code {proc.returncode}")[-1200:]

        return {"ok": False, "error": last_err or "Motion graphics render failed"}

    def execute(self, ctx: AgentContext) -> AgentResult:
        ws = Path(ctx.workspace)
        out_dir = ws / "data" / "adk" / "outputs" / ctx.task_id
        out_dir.mkdir(parents=True, exist_ok=True)

        has_ffmpeg = bool(shutil.which("ffmpeg"))
        has_ffprobe = bool(shutil.which("ffprobe"))

        self_imp = SelfImprovementEngine(ws)
        seed_cinema_knowledge_into_memory(ws)
        learned_rules = self_imp.recall_guardrails(ctx.goal, domain='video', limit=6)
        is_offline = bool(ctx.state.get('offline_mode')) or os.environ.get('ORION_ADK_LIVE_LLM', '1') == '0'
        anim_search = search_animation_recipes(
            query=ctx.goal, workspace=ws, allow_live_web=not is_offline, limit=6
        )
        ctx.state['animation_recipes_found'] = anim_search
        ctx.emit('tool', self.name, f"Animation search found {anim_search['total_found']} motion recipe(s): {[r['id'] for r in anim_search['local_recipes'][:4]]}")
        ctx.state['learned_guardrails'] = learned_rules
        if learned_rules:
            ctx.emit('thought', self.name, f'Loaded {len(learned_rules)} learned video guardrail(s) from CoALA FTS5 / learned.md')
        input_videos = self._discover_input_videos(ctx, ws)
        resolved_input_vid = input_videos[0] if input_videos else ""
        assembly_info: dict[str, Any] = {}

        # Multi-clip algorithmic silence cutting & highlight assembly when >1 clip is provided
        if len(input_videos) > 1 and has_ffmpeg and has_ffprobe:
            target_dur = float(ctx.state.get("target_duration_sec") or 36.0)
            ctx.emit(
                "tool",
                self.name,
                f"Assembling tight jump-cut highlights from {len(input_videos)} source clips (target {target_dur:.0f}s, silence-stripped)...",
            )
            assembly_info = assemble_multiclip_highlights(
                input_videos=input_videos,
                out_dir=out_dir,
                target_duration_sec=target_dur,
            )
            if assembly_info.get("ok") and assembly_info.get("master_mp4"):
                resolved_input_vid = str(assembly_info["master_mp4"])
                ctx.emit(
                    "tool",
                    self.name,
                    f"Assembled {len(assembly_info.get('segments_used') or [])} energetic segments into {Path(resolved_input_vid).name} ({assembly_info.get('duration_sec')}s)",
                )

        storyboard = {
            "task_id": ctx.task_id,
            "domain": "video",
            "model": self.neon_refinement_model,
            "refinement_style": "claude_code_editorial",
            "goal": ctx.goal,
            "input_video": resolved_input_vid,
            "input_videos_count": len(input_videos),
            "multiclip_assembly": assembly_info,
            "engines": {
                "ffmpeg_available": has_ffmpeg,
                "ffprobe_available": has_ffprobe,
                "neon_refinement_model": self.neon_refinement_model,
                "ae_ppro_mcp": "ae-ppro",
            },
            "export_spec": {"resolution": "1080x1920", "fps": 24, "codec": "libx264"},
        }
        sb_path = out_dir / "video_storyboard.json"
        viral_plan = build_viral_reel_plan(ctx.goal, ctx.workspace, input_video=resolved_input_vid)
        storyboard["viral_reel_engine"] = viral_plan

        # Wire Google gemini-4-neon to refine beats & pacing to match Claude Code video editing
        est_dur = float(
            assembly_info.get("duration_sec")
            or viral_plan.get("environment_probe", {}).get("video_meta", {}).get("duration_sec")
            or 30.0
        )
        director_brief = get_director_knowledge_brief(ctx.goal)
        active_director_model = str(ctx.orchestrator_model or self.director_model)
        active_neon_model = str(ctx.state.get("neon_model") or ctx.executor_model or ctx.orchestrator_model or self.neon_refinement_model)
        director_notes = ''
        if not is_offline:
            d_resp = call_adk_llm_structured(
                prompt=f"{director_brief}\n\nUser Goal: {ctx.goal}\nLearned Guardrails: {learned_rules}\nRecipes: {[r['id'] for r in anim_search['local_recipes']]}\nProvide a concise 4-bullet motion & montage coaching rubric tailored strictly to this user goal.",
                system_instruction='You are Motion Graphics Creative Director for Orion.',
                model=active_director_model, workspace=ctx.workspace, tier='motion_director', effort='High', timeout=45.0,
            )
            if d_resp and d_resp.ok:
                director_notes = d_resp.text
        storyboard['model'] = active_neon_model
        storyboard['director_model'] = active_director_model
        storyboard['animation_recipes'] = anim_search
        storyboard['director_coaching'] = director_notes or director_brief
        neon_refinement = refine_edit_plan_with_neon(
            goal=ctx.goal,
            total_sec=est_dur,
            segments_used=list(assembly_info.get("segments_used") or []),
            neon_llm_fn=self._neon_refine_callback(ctx),
        )
        neon_refinement["neon_model"] = active_neon_model
        storyboard["neon_refinement"] = neon_refinement
        neon_path = out_dir / "neon_refinement.json"
        neon_path.write_text(json.dumps(neon_refinement, indent=2, ensure_ascii=False), encoding="utf-8")
        sb_path.write_text(json.dumps(storyboard, indent=2, ensure_ascii=False), encoding="utf-8")

        ctx.emit(
            "tool",
            self.name,
            f"Google {neon_refinement['neon_model']} refined {len(neon_refinement['beats'])} Claude-Code-style editorial beats (live_llm={neon_refinement['neon_live_used']})",
        )

        # Generate ready-to-run After Effects JSX, Premiere Pro JSX, Python LAB/EMA cutout renderer & FFmpeg script
        ae_jsx = generate_ae_viral_reel_jsx(ctx.goal)
        jsx_path = out_dir / "ae_render.jsx"
        jsx_path.write_text(ae_jsx, encoding="utf-8")

        ppro_jsx = generate_premiere_assembly_jsx(ctx.goal)
        ppro_path = out_dir / "premiere_assembly.jsx"
        ppro_path.write_text(ppro_jsx, encoding="utf-8")

        py_renderer = generate_lab_cutout_renderer_py(ctx.goal, input_video=resolved_input_vid)
        py_render_path = out_dir / "render_viral_reel.py"
        py_render_path.write_text(py_renderer, encoding="utf-8")

        is_vertical = any(k in ctx.goal.lower() for k in ("reel", "9:16", "vertical", "short", "tiktok", "montage", "viral", "claude"))
        vid_size = "1080x1920" if is_vertical else "1920x1080"
        storyboard["export_spec"]["resolution"] = vid_size
        sb_path.write_text(json.dumps(storyboard, indent=2, ensure_ascii=False), encoding="utf-8")

        ffmpeg_ps1 = (
            f"# Orion ADK VideoSubagent — Google gemini-4-neon Refined Render Pipeline ({vid_size}, SAR=1:1, EBU R128 -14 LUFS)\n"
            f'ffmpeg -y -i "{resolved_input_vid}" -vf "scale=w=trunc(iw*sar/2)*2:h=ih,setsar=1" -r 24 -c:v libx264 -pix_fmt yuv420p -af loudnorm=I=-14:TP=-1:LRA=11 "output_preview.mp4"\n'
        )
        ff_path = out_dir / "render_ffmpeg.ps1"
        ff_path.write_text(ffmpeg_ps1, encoding="utf-8")

        bundle_zip = package_montage_bundle(
            out_dir,
            [jsx_path, ppro_path, py_render_path, sb_path, neon_path, ff_path],
            zip_name="montage_scripts.zip",
        )

        written = [str(sb_path), str(neon_path), str(jsx_path), str(ppro_path), str(py_render_path), str(ff_path), str(bundle_zip)]
        artifacts = [
            {"kind": "video_plan", "path": str(sb_path), "title": "Video Storyboard & Render Spec"},
            {"kind": "video_plan", "path": str(neon_path), "title": "Google gemini-4-neon Refinement Plan"},
            {"kind": "video_script", "path": str(jsx_path), "title": "After Effects JSX Script"},
            {"kind": "video_script", "path": str(ppro_path), "title": "Premiere Pro Assembly JSX"},
            {"kind": "video_bundle", "path": str(bundle_zip), "title": "Montage Scripts ZIP Bundle"},
        ]

        # Render the REAL edited 9:16 reel MP4 using the gemini-4-neon refined beat sheet
        mp4_path = out_dir / "orion_neon_refined_reel.mp4"
        qa_sheet_path = out_dir / "qa_contact_sheet.png"
        render_info: dict[str, Any] = {}
        if has_ffmpeg and resolved_input_vid:
            try:
                analysis = analyze_video_content(resolved_input_vid, out_dir)
                analysis_path = out_dir / "video_analysis.json"
                analysis_path.write_text(json.dumps(analysis, indent=2), encoding="utf-8")
                written.append(str(analysis_path))
                ctx.add_artifact("video_analysis", str(analysis_path), "Acoustic & Visual Video Analysis", {"domain": "video"})

                render_info = render_autonomous_viral_reel(
                    input_video=resolved_input_vid,
                    output_mp4=mp4_path,
                    qa_sheet_png=qa_sheet_path,
                    goal=ctx.goal,
                    workspace=ctx.workspace,
                    max_duration_sec=float(ctx.state.get("max_duration_sec") or 0.0),
                    on_progress=lambda pct, fi, tot: ctx.emit("tool", self.name, f"Rendering autonomous reel (1080x1920): {pct}% ({fi}/{tot} frames)"),
                    strict_subject_preservation=bool(ctx.state.get("strict_subject_preservation", True)),
                    refined_beats=neon_refinement.get("beats"),
                    creative_plan={
                        "goal": ctx.goal,
                        "model": active_neon_model,
                        "director_model": active_director_model,
                        "director_notes": director_notes,
                        "neon_live_used": bool(neon_refinement.get("neon_live_used")),
                    },
                )
                if not render_info.get("ok"):
                    ctx.emit("tool", self.name, f"Autonomous pipeline fallback ({render_info.get('error')}); trying legacy renderer")
                    render_info = render_viral_reel_video(
                        input_video=resolved_input_vid,
                        output_mp4=mp4_path,
                        qa_sheet_png=qa_sheet_path,
                        goal=ctx.goal,
                        max_duration_sec=float(ctx.state.get("max_duration_sec") or 0.0),
                        on_progress=lambda pct, fi, tot: ctx.emit("tool", self.name, f"Rendering fallback reel: {pct}% ({fi}/{tot} frames)"),
                        refined_beats=neon_refinement.get("beats"),
                        strict_subject_preservation=bool(ctx.state.get("strict_subject_preservation", True)),
                    )
                if render_info.get("ok") and mp4_path.exists():
                    written.append(str(mp4_path))
                    artifacts.append({"kind": "video_mp4", "path": str(mp4_path), "title": "Orion ADK + Google gemini-4-neon Refined Reel"})
                    ctx.add_artifact(
                        "video_mp4",
                        str(mp4_path),
                        "Orion ADK + Google gemini-4-neon Refined Reel",
                        {"domain": "video", "neon_model": self.neon_refinement_model, "render_info": render_info},
                    )
                    if qa_sheet_path.exists():
                        written.append(str(qa_sheet_path))
                        artifacts.append({"kind": "image", "path": str(qa_sheet_path), "title": "6-Frame Visual QA Contact Sheet"})
                        ctx.add_artifact("image", str(qa_sheet_path), "6-Frame Visual QA Contact Sheet", {"domain": "video"})
                    ctx.emit(
                        "tool",
                        self.name,
                        f"Rendered {mp4_path.name} ({render_info.get('resolution')}, {render_info.get('duration_sec')}s, {render_info.get('beats_count')} beats, EBU R128 audio={'on' if render_info.get('has_audio_and_sfx') else 'off'})",
                    )
            except Exception as exc:
                render_info = {"ok": False, "error": str(exc)}
                ctx.emit("tool", self.name, f"Video render note: {exc}")
        elif has_ffmpeg:
            mp4_path = out_dir / "orion_motion_graphics.mp4"
            render_info = self._render_llm_motion_graphics_mp4(
                ctx=ctx,
                out_dir=out_dir,
                mp4_path=mp4_path,
                qa_sheet_path=qa_sheet_path,
                model_name=active_neon_model,
                vid_size=vid_size,
                director_notes=director_notes or director_brief,
            )
            if not (render_info.get("ok") and mp4_path.exists()):
                try:
                    from agent.unified.prompt_interpreter import PromptInterpreter
                    from agent.unified.real_video_producer import RealVideoProducer
                    ctx.emit("tool", self.name, f"LLM motion script unavailable ({render_info.get('error', 'fallback')}); rendering prompt-driven MP4 via RealVideoProducer...")
                    _interp = PromptInterpreter().interpret(ctx.goal).to_dict()
                    _brief = _interp.get("video_brief") or {}
                    if is_vertical:
                        _brief["aspect_ratio"] = "9:16"
                        _brief["width"], _brief["height"] = 1080, 1920
                    else:
                        _brief["aspect_ratio"] = "16:9"
                        _brief["width"], _brief["height"] = 1920, 1080
                    _prod = RealVideoProducer(out_dir)
                    _res = _prod.render(_brief, filename=mp4_path.name)
                    _vp = Path(_res.get("output_path") or _res.get("path") or mp4_path)
                    if _res.get("ok") and _vp.exists():
                        mp4_path = _vp
                        render_info = {
                            "ok": True,
                            "resolution": f"{_brief['width']}x{_brief['height']}",
                            "duration_sec": _res.get("duration_sec", _brief.get("duration_sec", 12.0)),
                            "model": "RealVideoProducer (FFmpeg+PIL)",
                            "video_path": str(mp4_path),
                        }
                except Exception as _rvp_exc:
                    ctx.emit("tool", self.name, f"RealVideoProducer fallback note: {_rvp_exc}")
            if render_info.get("ok") and mp4_path.exists():
                try:
                    from agent.unified.media_chat_memory import NA2MemoryStore
                    _ms = NA2MemoryStore(Path(__file__).resolve().parents[3] / "data" / "na2_memory.db")
                    _ms.save_media(
                        media_type="video",
                        file_path=str(mp4_path),
                        prompt=ctx.goal[:500],
                        title=mp4_path.name,
                        duration_sec=float(render_info.get("duration_sec") or 0.0),
                        resolution=str(render_info.get("resolution") or vid_size),
                        model=str(render_info.get("model") or active_neon_model),
                        task_id=str(getattr(ctx, "task_id", "")),
                    )
                except Exception:
                    pass
            if render_info.get("script_path") and Path(render_info["script_path"]).exists():
                written.append(str(render_info["script_path"]))
            if render_info.get("ok") and mp4_path.exists():
                written.append(str(mp4_path))
                artifacts.append({"kind": "video_mp4", "path": str(mp4_path), "title": f"Motion Graphics Video ({active_neon_model})"})
                ctx.add_artifact(
                    "video_mp4",
                    str(mp4_path),
                    f"Motion Graphics Video ({active_neon_model})",
                    {"domain": "video", "model": active_neon_model, "render_info": render_info},
                )
                if qa_sheet_path.exists():
                    written.append(str(qa_sheet_path))
                    artifacts.append({"kind": "image", "path": str(qa_sheet_path), "title": "6-Frame Visual QA Contact Sheet"})
                    ctx.add_artifact("image", str(qa_sheet_path), "6-Frame Visual QA Contact Sheet", {"domain": "video"})
                ctx.emit(
                    "tool",
                    self.name,
                    f"Rendered custom motion graphics video {mp4_path.name} ({render_info.get('resolution')}, {render_info.get('duration_sec')}s) via {render_info.get('model')}",
                )

        for fp in written:
            ctx.record_written_file(fp)
        ctx.add_artifact("video_plan", str(sb_path), "Video Storyboard & Render Spec", {"domain": "video"})
        ctx.add_artifact("video_bundle", str(bundle_zip), "Montage Scripts ZIP Bundle", {"domain": "video"})

        render_ok = mp4_path.exists() and mp4_path.stat().st_size > 0 if (resolved_input_vid or has_ffmpeg) else True
        issues = []
        if not render_ok and render_info.get("error"):
            issues.append(str(render_info["error"]))
        return AgentResult(
            ok=render_ok,
            agent=self.name,
            summary=f"Generated & rendered video with {active_neon_model} ({mp4_path.name if mp4_path.exists() else 'plan only'}).",
            outputs={
                "storyboard": storyboard,
                "neon_refinement": neon_refinement,
                "render_info": render_info,
                "mp4_rendered": mp4_path.exists(),
                "mp4_path": str(mp4_path) if mp4_path.exists() else "",
            },
            artifacts=artifacts,
            written_files=written,
            issues=issues,
        )
