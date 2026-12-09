"""
vision_ui_engine.py — Production Visual Model for UI Refinements on Katana_Agent_Bridge.

Combines:
1. Fast deterministic Computer Vision UI inspection (PIL + NumPy, works 100% offline in <250ms):
   - Theme & dominant hex color palette extraction
   - WCAG 2.1 luminance contrast ratio auditing across detected UI regions
   - Structural layout block segmentation (header / sidebar / main / cards / buttons)
   - Alignment regularity, whitespace balance, and visual clutter scoring (0-100)
   - Before/After visual diffing with changed-region bounding boxes and diff overlay
   - Annotated PNG overlay rendering with bounding boxes & issue callouts
2. Optional Multimodal Vision-Language Model (VLM) enrichment:
   - Gemini Vision (`google-genai` `gemini-2.5-flash`) when `GEMINI_API_KEY` is set
   - Local OpenAI-compatible VLM (Ollama / LM Studio) when reachable
"""

from __future__ import annotations

import base64
import io
import json
import math
import os
import urllib.request
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageStat


def _srgb_to_linear(c: float) -> float:
    c = c / 255.0
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(rgb: Tuple[int, int, int]) -> float:
    r, g, b = (_srgb_to_linear(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def wcag_contrast_ratio(rgb1: Tuple[int, int, int], rgb2: Tuple[int, int, int]) -> float:
    l1 = relative_luminance(rgb1)
    l2 = relative_luminance(rgb2)
    hi, lo = max(l1, l2), min(l1, l2)
    return round((hi + 0.05) / (lo + 0.05), 2)


def rgb_to_hex(rgb: Tuple[int, int, int]) -> str:
    return "#{:02X}{:02X}{:02X}".format(int(rgb[0]), int(rgb[1]), int(rgb[2]))


@dataclass
class UIRegion:
    id: int
    role: str
    bbox: Tuple[int, int, int, int]  # x1, y1, x2, y2
    width: int
    height: int
    bg_hex: str
    fg_hex: str
    contrast_ratio: float
    wcag_aa_pass: bool


class VisualUIRefiner:
    """Visual model that reads UI images through Katana_Agent_Bridge for UI refinements."""

    def __init__(
        self,
        max_dimension: int = 1920,
        vlm_model: str = "gemini-2.5-flash",
        local_vlm_endpoint: Optional[str] = None,
        local_vlm_model: str = "qwen2.5vl:7b",
    ) -> None:
        self.max_dimension = max_dimension
        self.vlm_model = vlm_model
        self.local_vlm_endpoint = local_vlm_endpoint
        self.local_vlm_model = local_vlm_model

    # ── Screen Capture ─────────────────────────────────────────────────────

    def capture_screen(self, output_path: Path, monitor_index: int = 1) -> Path:
        """Capture live Windows desktop screenshot cleanly."""
        output_path.parent.mkdir(parents=True, exist_ok=True)
        img: Optional[Image.Image] = None
        try:
            import mss  # type: ignore

            with mss.mss() as sct:
                mon = sct.monitors[min(monitor_index, len(sct.monitors) - 1)]
                raw = sct.grab(mon)
                img = Image.frombytes("RGB", raw.size, raw.rgb)
        except Exception:
            try:
                from PIL import ImageGrab  # type: ignore

                img = ImageGrab.grab().convert("RGB")
            except Exception as exc:
                raise RuntimeError(f"Screen capture unavailable: {exc}") from exc

        img = self._resize_if_needed(img)
        img.save(output_path, format="PNG", optimize=True)
        return output_path

    def _resize_if_needed(self, img: Image.Image) -> Image.Image:
        w, h = img.size
        longest = max(w, h)
        if longest > self.max_dimension:
            scale = self.max_dimension / float(longest)
            img = img.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
        return img

    # ── Deterministic Computer Vision UI Analysis ──────────────────────────

    def _extract_palette(self, img: Image.Image, n_colors: int = 6) -> List[Dict[str, Any]]:
        small = img.resize((160, 90), Image.Resampling.BILINEAR)
        quant = small.quantize(colors=n_colors, method=Image.Quantize.MEDIANCUT)
        palette = quant.getpalette()[: n_colors * 3]
        counts = sorted(quant.getcolors() or [], reverse=True)
        total = sum(c for c, _ in counts) or 1
        result = []
        for count, idx in counts[:n_colors]:
            r, g, b = palette[idx * 3 : idx * 3 + 3]
            result.append({
                "hex": rgb_to_hex((r, g, b)),
                "rgb": [r, g, b],
                "coverage_pct": round((count / total) * 100.0, 1),
            })
        return result

    def _detect_regions(self, img: Image.Image) -> List[UIRegion]:
        """Segment UI layout blocks using edge-energy grid clustering (pure NumPy)."""
        w, h = img.size
        gray = np.asarray(img.convert("L"), dtype=np.float32)
        rgb = np.asarray(img.convert("RGB"), dtype=np.uint8)

        # Gradient magnitude
        gx = np.abs(np.diff(gray, axis=1, prepend=gray[:, :1]))
        gy = np.abs(np.diff(gray, axis=0, prepend=gray[:1, :]))
        edges = np.hypot(gx, gy)

        # Coarse grid (24x14 cells) to find active UI component clusters
        cols, rows = 24, 14
        cw, ch = max(1, w // cols), max(1, h // rows)
        cell_energy = np.zeros((rows, cols), dtype=np.float32)
        for r in range(rows):
            for c in range(cols):
                patch = edges[r * ch : min(h, (r + 1) * ch), c * cw : min(w, (c + 1) * cw)]
                cell_energy[r, c] = float(np.mean(patch)) if patch.size else 0.0

        thresh = max(4.5, float(np.percentile(cell_energy, 60)))
        active = cell_energy >= thresh

        visited = np.zeros_like(active, dtype=bool)
        regions: List[UIRegion] = []
        rid = 1

        for r in range(rows):
            for c in range(cols):
                if not active[r, c] or visited[r, c]:
                    continue
                stack = [(r, c)]
                visited[r, c] = True
                rmin = rmax = r
                cmin = cmax = c
                while stack:
                    cr, cc = stack.pop()
                    rmin, rmax = min(rmin, cr), max(rmax, cr)
                    cmin, cmax = min(cmin, cc), max(cmax, cc)
                    for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                        nr, nc = cr + dr, cc + dc
                        if 0 <= nr < rows and 0 <= nc < cols and active[nr, nc] and not visited[nr, nc]:
                            visited[nr, nc] = True
                            stack.append((nr, nc))

                x1, y1 = cmin * cw, rmin * ch
                x2, y2 = min(w, (cmax + 1) * cw), min(h, (rmax + 1) * ch)
                bw, bh = x2 - x1, y2 - y1
                if bw < 32 or bh < 24:
                    continue

                patch_rgb = rgb[y1:y2, x1:x2]
                patch_luma = 0.2126 * patch_rgb[:, :, 0] + 0.7152 * patch_rgb[:, :, 1] + 0.0722 * patch_rgb[:, :, 2]
                bg_idx = np.unravel_index(int(np.argmin(np.abs(patch_luma - np.median(patch_luma)))), patch_luma.shape)
                bg_rgb = tuple(int(v) for v in patch_rgb[bg_idx])

                # Foreground = pixels furthest in luminance from background median
                dist = np.abs(patch_luma - float(np.median(patch_luma)))
                fg_mask = dist >= max(15.0, float(np.percentile(dist, 92)))
                if np.any(fg_mask):
                    fg_rgb = tuple(int(v) for v in np.median(patch_rgb[fg_mask], axis=0))
                else:
                    fg_rgb = bg_rgb

                contrast = wcag_contrast_ratio(bg_rgb, fg_rgb)
                role = self._classify_region_role(x1, y1, x2, y2, w, h)
                regions.append(
                    UIRegion(
                        id=rid,
                        role=role,
                        bbox=(x1, y1, x2, y2),
                        width=bw,
                        height=bh,
                        bg_hex=rgb_to_hex(bg_rgb),
                        fg_hex=rgb_to_hex(fg_rgb),
                        contrast_ratio=contrast,
                        wcag_aa_pass=contrast >= 4.5,
                    )
                )
                rid += 1

        return regions[:24]

    @staticmethod
    def _classify_region_role(x1: int, y1: int, x2: int, y2: int, w: int, h: int) -> str:
        rw, rh = (x2 - x1) / max(1, w), (y2 - y1) / max(1, h)
        cy = (y1 + y2) / (2.0 * max(1, h))
        cx = (x1 + x2) / (2.0 * max(1, w))
        if y1 < h * 0.14 and rw > 0.45 and rh < 0.22:
            return "header_nav"
        if x1 < w * 0.12 and rh > 0.45 and rw < 0.30:
            return "sidebar"
        if y2 > h * 0.88 and rw > 0.40 and rh < 0.18:
            return "footer_bar"
        if rw < 0.22 and rh < 0.12:
            return "button_or_badge"
        if rw > 0.35 and rh > 0.30:
            return "main_panel"
        if cy < 0.35 and cx > 0.65:
            return "action_cluster"
        return "card_or_widget"

    def _compute_layout_metrics(self, img: Image.Image, regions: List[UIRegion]) -> Dict[str, Any]:
        w, h = img.size
        gray = np.asarray(img.convert("L"), dtype=np.float32)
        mean_luma = float(np.mean(gray))
        theme = "dark" if mean_luma < 115 else "light"

        # Edge density -> clutter indicator
        gx = np.abs(np.diff(gray, axis=1, prepend=gray[:, :1]))
        gy = np.abs(np.diff(gray, axis=0, prepend=gray[:1, :]))
        edge_pct = float(np.mean(np.hypot(gx, gy) > 18.0) * 100.0)

        # Whitespace / breathing room: pixels within +/-12 luma of background mode
        bg_luma = float(np.median(gray))
        whitespace_pct = float(np.mean(np.abs(gray - bg_luma) <= 12.0) * 100.0)

        # Left-edge alignment regularity (how cleanly components snap to shared columns)
        if len(regions) >= 2:
            lefts = sorted(r.bbox[0] for r in regions)
            snapped = sum(1 for i in range(1, len(lefts)) if abs(lefts[i] - lefts[i - 1]) <= 16)
            alignment_score = min(100, int(60 + (snapped / max(1, len(lefts) - 1)) * 40))
        else:
            alignment_score = 85

        aa_failures = [r for r in regions if not r.wcag_aa_pass]
        contrast_score = max(0, int(100 - len(aa_failures) * 14))
        whitespace_score = 95 if 28 <= whitespace_pct <= 72 else max(50, int(100 - abs(whitespace_pct - 50) * 1.1))
        clutter_score = 95 if edge_pct <= 14 else max(40, int(100 - (edge_pct - 14) * 2.5))
        overall_ui_score = int(round(0.35 * contrast_score + 0.25 * alignment_score + 0.20 * whitespace_score + 0.20 * clutter_score))

        return {
            "resolution": [w, h],
            "theme": theme,
            "mean_luminance": round(mean_luma, 1),
            "whitespace_pct": round(whitespace_pct, 1),
            "edge_density_pct": round(edge_pct, 2),
            "alignment_score": alignment_score,
            "contrast_score": contrast_score,
            "clutter_score": clutter_score,
            "overall_ui_score": overall_ui_score,
            "wcag_aa_failures": len(aa_failures),
        }

    def _build_recommendations(self, metrics: Dict[str, Any], regions: List[UIRegion]) -> List[Dict[str, str]]:
        recs: List[Dict[str, str]] = []
        low_contrast = [r for r in regions if not r.wcag_aa_pass]
        if low_contrast:
            sample = low_contrast[0]
            recs.append({
                "priority": "high",
                "category": "contrast_accessibility",
                "issue": f"{len(low_contrast)} UI region(s) fall below WCAG AA 4.5:1 contrast (e.g., {sample.role} #{sample.id}: {sample.fg_hex} on {sample.bg_hex} = {sample.contrast_ratio}:1).",
                "fix": "Increase text/icon luminance separation against card surfaces (aim for >= 4.5:1 for body text, >= 3.0:1 for large headings/icons).",
            })
        if metrics["whitespace_pct"] < 25:
            recs.append({
                "priority": "high",
                "category": "spacing_density",
                "issue": f"Low breathing room ({metrics['whitespace_pct']}% neutral background).",
                "fix": "Increase container padding (16px-24px) and vertical gap between cards to improve visual hierarchy.",
            })
        elif metrics["whitespace_pct"] > 78:
            recs.append({
                "priority": "medium",
                "category": "layout_balance",
                "issue": f"High empty canvas ratio ({metrics['whitespace_pct']}%).",
                "fix": "Constrain max-width or center key workspace cards so primary controls feel anchored.",
            })
        if metrics["edge_density_pct"] > 15:
            recs.append({
                "priority": "medium",
                "category": "visual_clutter",
                "issue": f"High edge density ({metrics['edge_density_pct']}%), indicating crowded borders or micro-elements.",
                "fix": "Replace heavy 1px borders with subtle surface elevation shifts and group secondary actions into menus.",
            })
        if metrics["alignment_score"] < 75:
            recs.append({
                "priority": "medium",
                "category": "grid_alignment",
                "issue": f"Inconsistent horizontal snap lines (alignment score {metrics['alignment_score']}/100).",
                "fix": "Align card headers, sidebars, and primary action buttons onto a consistent 8px/12-column grid.",
            })
        if not recs:
            recs.append({
                "priority": "low",
                "category": "polish",
                "issue": "Baseline contrast, spacing, and alignment metrics pass automated checks.",
                "fix": "Focus on micro-interactions, hover states, and typographic scale refinement.",
            })
        return recs

    def _render_annotated(self, img: Image.Image, regions: List[UIRegion], out_path: Path) -> Path:
        annotated = img.convert("RGB").copy()
        draw = ImageDraw.Draw(annotated)
        for reg in regions:
            x1, y1, x2, y2 = reg.bbox
            color = (34, 197, 94) if reg.wcag_aa_pass else (239, 68, 68)
            draw.rectangle([x1, y1, x2, y2], outline=color, width=2)
            label = f"#{reg.id} {reg.role} ({reg.contrast_ratio}:1)"
            tx, ty = x1 + 4, max(2, y1 + 4)
            draw.rectangle([tx - 2, ty - 1, tx + len(label) * 6 + 4, ty + 13], fill=(15, 23, 42))
            draw.text((tx, ty), label, fill=color)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        annotated.save(out_path, format="PNG", optimize=True)
        return out_path

    # ── Optional Multimodal VLM Critique ───────────────────────────────────

    def _run_vlm_critique(
        self,
        image_path: Path,
        prompt: str,
        cv_summary: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        full_prompt = (
            f"{prompt}\n\n"
            f"Deterministic CV Telemetry:\n{json.dumps(cv_summary, indent=2)}\n\n"
            "Return concise JSON with keys: summary, top_issues (list), css_refinements (list), layout_improvements (list)."
        )

        # 1) Gemini Vision via google-genai (already installed on Katana271)
        if api_key:
            try:
                from google import genai  # type: ignore
                from google.genai import types  # type: ignore

                client = genai.Client(api_key=api_key)
                img_bytes = image_path.read_bytes()
                resp = client.models.generate_content(
                    model=self.vlm_model,
                    contents=[
                        types.Part.from_bytes(data=img_bytes, mime_type="image/png"),
                        full_prompt,
                    ],
                )
                text = (resp.text or "").strip()
                return {"backend": f"gemini:{self.vlm_model}", "critique": text}
            except Exception as exc:
                return {"backend": "gemini_error", "error": str(exc)}

        # 2) Optional Local VLM (Ollama / LM Studio OpenAI-compatible endpoint)
        if self.local_vlm_endpoint:
            try:
                b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
                payload = json.dumps({
                    "model": self.local_vlm_model,
                    "messages": [{
                        "role": "user",
                        "content": [
                            {"type": "text", "text": full_prompt},
                            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                        ],
                    }],
                    "max_tokens": 700,
                }).encode("utf-8")
                req = urllib.request.Request(self.local_vlm_endpoint, data=payload, method="POST")
                req.add_header("Content-Type", "application/json")
                with urllib.request.urlopen(req, timeout=15) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                msg = data["choices"][0]["message"]["content"]
                return {"backend": f"local_vlm:{self.local_vlm_model}", "critique": msg}
            except Exception:
                return None

        return None

    # ── Public API ─────────────────────────────────────────────────────────

    def analyze_image(
        self,
        image_path: Path,
        prompt: str = "Audit this UI screenshot for hierarchy, spacing, contrast, and visual polish.",
        annotated_output: Optional[Path] = None,
        use_vlm: bool = True,
    ) -> Dict[str, Any]:
        img = self._resize_if_needed(Image.open(image_path).convert("RGB"))
        palette = self._extract_palette(img)
        regions = self._detect_regions(img)
        metrics = self._compute_layout_metrics(img, regions)
        recommendations = self._build_recommendations(metrics, regions)

        annotated_path_str: Optional[str] = None
        if annotated_output:
            self._render_annotated(img, regions, annotated_output)
            annotated_path_str = str(annotated_output)

        cv_summary = {
            "metrics": metrics,
            "palette": palette,
            "region_count": len(regions),
            "recommendations": recommendations,
        }
        vlm_result = self._run_vlm_critique(image_path, prompt, cv_summary) if use_vlm else None

        return {
            "ok": True,
            "image": str(image_path),
            "annotated_image": annotated_path_str,
            "metrics": metrics,
            "palette": palette,
            "regions": [asdict(r) for r in regions],
            "recommendations": recommendations,
            "vlm": vlm_result or {"backend": "deterministic_cv_only", "note": "Set GEMINI_API_KEY or run local VLM for LLM critique."},
        }

    def compare_ui(
        self,
        before_path: Path,
        after_path: Path,
        diff_output: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Compare before/after UI screenshots and highlight visual deltas."""
        img_a = self._resize_if_needed(Image.open(before_path).convert("RGB"))
        img_b = Image.open(after_path).convert("RGB").resize(img_a.size, Image.Resampling.LANCZOS)

        arr_a = np.asarray(img_a, dtype=np.int16)
        arr_b = np.asarray(img_b, dtype=np.int16)
        diff = np.abs(arr_a - arr_b).mean(axis=2)
        changed_mask = diff > 14.0
        changed_pct = round(float(np.mean(changed_mask) * 100.0), 2)
        similarity_pct = round(max(0.0, 100.0 - float(np.mean(diff) / 2.55)), 2)

        bbox = None
        if np.any(changed_mask):
            ys, xs = np.where(changed_mask)
            bbox = [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]

        diff_path_str = None
        if diff_output:
            overlay = np.asarray(img_b, dtype=np.uint8).copy()
            overlay[changed_mask] = (
                (overlay[changed_mask].astype(np.float32) * 0.45) + np.array([255, 45, 85]) * 0.55
            ).astype(np.uint8)
            out_img = Image.fromarray(overlay)
            if bbox:
                ImageDraw.Draw(out_img).rectangle(bbox, outline=(255, 45, 85), width=3)
            diff_output.parent.mkdir(parents=True, exist_ok=True)
            out_img.save(diff_output, format="PNG", optimize=True)
            diff_path_str = str(diff_output)

        return {
            "ok": True,
            "before": str(before_path),
            "after": str(after_path),
            "diff_image": diff_path_str,
            "changed_pixels_pct": changed_pct,
            "visual_similarity_pct": similarity_pct,
            "changed_bbox": bbox,
        }
