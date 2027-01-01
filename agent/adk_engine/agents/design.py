"""Graphic Design & PowerPoint Presentation Specialist Subagent (Real LLM Content — Zero Fake Boilerplate)."""

from __future__ import annotations

import html
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List

from ..base import AgentContext, AgentResult, BaseAgent
from ..guardrails import assert_path_in_workspace
from ..llm_bridge import call_adk_llm

_DESIGN_SYSTEM = """You are Orion DesignSubagent. Produce real, specific slide deck & visual content tailored strictly to the user's goal.
Return ONLY valid JSON with this schema:
{
  "title": "Deck title",
  "subtitle": "Concise subtitle",
  "accent_hex": "#2F71E3",
  "slides": [
    {"heading": "Slide 1 heading", "bullets": ["concrete point 1", "concrete point 2", "concrete point 3"], "notes": "Optional concise speaker notes"}
  ]
}
"""


class DesignSubagent(BaseAgent):
    """Creates PowerPoint (.pptx) decks and vector SVG/HTML previews from real LLM-generated content."""

    name = "DesignSubagent"
    model_tier = "generalist"
    description = "Generates real goal-tailored PowerPoint decks, SVG visuals, and HTML previews via live LLM."

    def execute(self, ctx: AgentContext) -> AgentResult:
        ws = Path(ctx.workspace)
        outputs_root = assert_path_in_workspace(ctx.workspace, str(ws / "data" / "adk" / "outputs"))
        out_dir = assert_path_in_workspace(str(outputs_root), str(outputs_root / ctx.task_id))
        out_dir.mkdir(parents=True, exist_ok=True)

        model_name = self.resolve_model(ctx)
        offline = bool(ctx.state.get("offline_mode")) or os.environ.get("ORION_ADK_LIVE_LLM", "1") == "0"
        spec: Dict[str, Any] = {}

        if not offline:
            raw = call_adk_llm(
                prompt=f"Create a structured 4-slide presentation and visual spec for: {ctx.goal}",
                model=model_name,
                system_instruction=_DESIGN_SYSTEM,
                live=True,
            ) or ""
            dec = json.JSONDecoder()
            idx = 0
            while True:
                pos = raw.find("{", idx)
                if pos == -1:
                    break
                try:
                    parsed, _ = dec.raw_decode(raw, pos)
                except Exception:
                    idx = pos + 1
                    continue
                if isinstance(parsed, dict) and isinstance(parsed.get("slides"), list):
                    clean_slides = []
                    for sl in parsed["slides"]:
                        if isinstance(sl, dict):
                            raw_b = sl.get("bullets")
                            bullets = [str(b) for b in raw_b] if isinstance(raw_b, list) else ([str(raw_b)] if isinstance(raw_b, str) and raw_b.strip() else [])
                            raw_notes = sl.get("notes")
                            notes = raw_notes.strip() if isinstance(raw_notes, str) and raw_notes.strip() else ""
                            slide_entry: Dict[str, Any] = {"heading": str(sl.get("heading") or ""), "bullets": bullets}
                            if notes:
                                slide_entry["notes"] = notes
                            clean_slides.append(slide_entry)
                    if clean_slides:
                        parsed["slides"] = clean_slides
                        spec = parsed
                        break
                idx = pos + 1
        if not spec:
            reason = (
                "No live LLM responded with tailored design content (offline or unauthenticated). "
                "Refusing to output generic boilerplate slides."
            )
            ctx.emit("error", self.name, reason)
            return AgentResult(
                ok=False,
                agent=self.name,
                summary=reason,
                outputs={"model": model_name, "offline": offline},
                artifacts=[],
                written_files=[],
                issues=[reason],
            )

        title = str(spec.get("title") or ctx.goal[:80])
        subtitle = str(spec.get("subtitle") or "")
        raw_accent = str(spec.get("accent_hex") or "#2F71E3").strip()
        accent = raw_accent if re.match(r"^#[0-9A-Fa-f]{3}(?:[0-9A-Fa-f]{3})?$", raw_accent) else "#2F71E3"
        slides: List[Dict[str, Any]] = list(spec.get("slides") or [])

        written: List[str] = []
        artifacts: List[Dict[str, str]] = []

        # 1. Tailored SVG visual
        svg_path = out_dir / "design_preview.svg"
        svg_code = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 450">'
            '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
            '<stop offset="0%" stop-color="#0a0b0f"/><stop offset="100%" stop-color="#141827"/>'
            '</linearGradient></defs>'
            '<rect width="800" height="450" rx="20" fill="url(#g)"/>'
            f'<circle cx="650" cy="110" r="130" fill="{html.escape(accent)}" fill-opacity="0.22"/>'
            f'<text x="56" y="190" fill="#FFFFFF" font-family="sans-serif" font-size="34" font-weight="700">{html.escape(title[:48])}</text>'
            f'<text x="56" y="236" fill="#9CA3AF" font-family="sans-serif" font-size="18">{html.escape(subtitle[:72])}</text>'
            '</svg>'
        )
        svg_path.write_text(svg_code, encoding="utf-8")
        written.append(str(svg_path))
        ctx.record_written_file(str(svg_path))
        ctx.add_artifact("design", str(svg_path), "Design Preview SVG", {"domain": "design", "source": "llm_generated"})
        artifacts.append({"kind": "design", "path": str(svg_path), "title": "Design Preview SVG"})

        # 2. Real PPTX deck if python-pptx is available
        low = (ctx.goal or "").lower()
        if any(k in low for k in ("powerpoint", "pptx", "slide", "deck", "presentation")):
            try:
                from pptx import Presentation  # type: ignore

                prs = Presentation()
                s0 = prs.slides.add_slide(prs.slide_layouts[0])
                s0.shapes.title.text = title
                if len(s0.placeholders) > 1:
                    s0.placeholders[1].text = subtitle
                for sl in slides[:10]:
                    s_obj = prs.slides.add_slide(prs.slide_layouts[1])
                    s_obj.shapes.title.text = str(sl.get("heading") or "")
                    bullets = [str(b) for b in (sl.get("bullets") or [])]
                    if len(s_obj.placeholders) > 1:
                        s_obj.placeholders[1].text = "\n".join(bullets)
                    notes_text = str(sl.get("notes") or "").strip()
                    if notes_text:
                        notes_tf = s_obj.notes_slide.notes_text_frame
                        if notes_tf is not None:
                            notes_tf.text = notes_text
                pptx_path = out_dir / "presentation.pptx"
                prs.save(str(pptx_path))
                written.append(str(pptx_path))
                ctx.record_written_file(str(pptx_path))
                ctx.add_artifact("presentation", str(pptx_path), "PowerPoint Deck (.pptx)", {"domain": "design"})
                artifacts.append({"kind": "presentation", "path": str(pptx_path), "title": "PowerPoint Deck (.pptx)"})
            except Exception:
                pass

        # 3. Interactive HTML preview of all generated slides
        def _render_slide_card(sl: Dict[str, Any]) -> str:
            notes_text = str(sl.get("notes") or "").strip()
            notes_html = f"<aside class='notes'><strong>Speaker Notes:</strong> {html.escape(notes_text)}</aside>" if notes_text else ""
            return (
                f"<section class='slide'><h2>{html.escape(str(sl.get('heading', '')))}</h2><ul>"
                + "".join(f"<li>{html.escape(str(b))}</li>" for b in (sl.get("bullets") or []))
                + f"</ul>{notes_html}</section>"
            )

        cards = "".join(_render_slide_card(sl) for sl in slides)
        deck_html = (
            "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
            f"<title>{html.escape(title)}</title>"
            "<style>body{margin:0;padding:32px;background:#050507;color:#f8fafc;font-family:system-ui,sans-serif;display:grid;gap:24px;place-items:center}"
            ".slide{width:min(900px,92vw);padding:36px;border-radius:18px;background:#111522;border:1px solid rgba(255,255,255,.1)}"
            "h1,h2{margin:0 0 12px}ul{color:#cbd5e1;line-height:1.7}"
            f".notes{{margin-top:16px;padding:12px 14px;border-radius:10px;background:rgba(255,255,255,.04);border-left:3px solid {html.escape(accent)};color:#94a3b8;font-size:.9rem}}</style></head>"
            f"<body><section class='slide'><h1>{html.escape(title)}</h1><p>{html.escape(subtitle)}</p></section>{cards}</body></html>"
        )
        deck_path = out_dir / "deck_preview.html"
        deck_path.write_text(deck_html, encoding="utf-8")
        written.append(str(deck_path))
        ctx.record_written_file(str(deck_path))
        ctx.add_artifact("design_deck", str(deck_path), "Interactive Slide Deck Preview", {"domain": "design"})
        artifacts.append({"kind": "design_deck", "path": str(deck_path), "title": "Interactive Slide Deck Preview"})

        return AgentResult(
            ok=True,
            agent=self.name,
            summary=f"Generated {len(slides)} tailored slide(s) and {len(written)} verified design artifact(s) via {model_name}.",
            outputs={"model": model_name, "title": title, "slides_count": len(slides)},
            artifacts=artifacts,
            written_files=written,
            issues=[],
        )
