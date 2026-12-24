"""Smart Vision & Deep Prompt Director Sub-Agent for Aether v4.1+.

Deeply analyzes the user's raw input, live Blender 5.2 scene geometry/material state,
and attached pipeline files (.zip/.rar/.py/.md), then uses the active LLM (with
multi-provider escalation across Local :9931, Gemini, and Nous Portal Free) to
produce a comprehensive, director-grade, executable 3D production prompt—paired
with an accurate concept preview via User Reference / Gemini Bridge / Nano Banana 3.
"""

from __future__ import annotations

import base64
import json
import os
import re
import tempfile
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Tuple

from ..core.state import STATE
from ..providers import PROVIDER_REGISTRY
from ..providers.adapters import _get_addon_pref
from .domain_router import classify_prompt_domains

_UA = {"User-Agent": "AetherBlenderAI/4.1 (https://blender.org)"}
_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
_TEXT_EXTS = {".py", ".txt", ".md", ".json", ".yaml", ".yml", ".csv"}


def _save_b64_image(b64_data: str, mime: str = "image/png", prefix: str = "aether_nano_banana") -> str:
    raw_b64 = (b64_data or "").strip()
    if "," in raw_b64 and raw_b64.startswith("data:"):
        raw_b64 = raw_b64.split(",", 1)[1]
    if not raw_b64:
        return ""
    try:
        raw = base64.b64decode(raw_b64)
        if len(raw) < 1024:
            return ""
        ext = ".jpg" if "jpeg" in (mime or "").lower() or "jpg" in (mime or "").lower() else ".png"
        out_path = os.path.join(tempfile.gettempdir(), f"{prefix}_{int(time.time())}{ext}")
        with open(out_path, "wb") as fh:
            fh.write(raw)
        return out_path
    except Exception:
        return ""


def _generate_via_gemini_desktop_bridge(prompt: str, timeout: float = 15.0) -> Tuple[str, str]:
    """Request a Nano Banana 3 concept image through the local Gemini Desktop Bridge (:8090)."""
    bridge_url = _get_addon_pref("gemini_bridge_url", "GEMINI_BRIDGE_URL") or "http://127.0.0.1:8090"
    img_prompt = (
        f"Generate a single clean 3D concept-art prototype image using Nano Banana 3 for Blender 3D scene planning: "
        f"{prompt}. Cinematic lighting, clear spatial composition, architectural/3D modeling reference, no text overlays."
    )
    try:
        body = json.dumps({"prompt": img_prompt, "model": "nano-banana-3", "aspect_ratio": "16:9"}).encode("utf-8")
        req = urllib.request.Request(
            f"{bridge_url.rstrip('/')}/api/image/generate",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with _NO_PROXY_OPENER.open(req, timeout=timeout) as resp:
            raw_txt = resp.read().decode("utf-8", errors="ignore")
            data = json.loads(raw_txt) if raw_txt.strip().startswith("{") else {}
        if isinstance(data, dict):
            for k in ("image_path", "file_path", "output_path", "path"):
                val = str(data.get(k) or "").strip()
                if val and os.path.isfile(val) and os.path.splitext(val)[1].lower() in _IMAGE_EXTS:
                    return val, "Gemini Desktop Bridge (Nano Banana 3)"
            for k in ("image_base64", "image_b64", "b64_json", "data"):
                val = data.get(k)
                if isinstance(val, str) and len(val) > 2000:
                    saved = _save_b64_image(val, mime=str(data.get("mime_type") or "image/png"), prefix="aether_bridge_nb3")
                    if saved:
                        return saved, "Gemini Desktop Bridge (Nano Banana 3)"
    except Exception:
        pass
    return "", ""


def _generate_via_nano_banana_api(prompt: str, timeout: float = 22.0) -> Tuple[str, str]:
    """Generate an exact concept-art reference image via Google Gemini Nano Banana (`gemini-2.5-flash-image` / `gemini-3-pro-image-preview`)."""
    api_key = _get_addon_pref("gemini_api_key", "GEMINI_API_KEY") or _get_addon_pref("gemini_api_key", "GOOGLE_API_KEY")
    if not api_key:
        return "", ""

    img_prompt = (
        f"High-end 3D concept art render reference for Blender scene construction: {prompt}. "
        "Clean 3/4 establishing perspective, physically plausible PBR materials, realistic lighting, zero text."
    )
    payload = {
        "contents": [{"parts": [{"text": img_prompt}]}],
        "generationConfig": {"responseModalities": ["IMAGE", "TEXT"]},
    }
    body = json.dumps(payload).encode("utf-8")

    for model_name in ("gemini-2.5-flash-image", "gemini-3-pro-image-preview"):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={urllib.parse.quote(api_key)}"
        try:
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
            with _NO_PROXY_OPENER.open(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            for cand in data.get("candidates") or []:
                for part in (cand.get("content") or {}).get("parts") or []:
                    inline = part.get("inlineData") or part.get("inline_data")
                    if isinstance(inline, dict) and inline.get("data"):
                        saved = _save_b64_image(
                            str(inline["data"]),
                            mime=str(inline.get("mimeType") or inline.get("mime_type") or "image/png"),
                            prefix="aether_nano_banana",
                        )
                        if saved:
                            return saved, f"Google Gemini Nano Banana ({model_name})"
        except Exception:
            continue
    return "", ""


def generate_vision_prototype_image(prompt: str) -> Tuple[str, str]:
    """Resolve visual prototype image: 1) User attached image, 2) Gemini Bridge (:8090), 3) Gemini Nano Banana API."""
    for fp in reversed(STATE.attached_files or []):
        if os.path.isfile(fp) and os.path.splitext(fp)[1].lower() in _IMAGE_EXTS:
            return fp, f"User Reference: {os.path.basename(fp)}"

    p, src = _generate_via_gemini_desktop_bridge(prompt)
    if p:
        return p, src

    p, src = _generate_via_nano_banana_api(prompt)
    if p:
        return p, src

    return "", ""


def _gather_deep_scene_context() -> Dict[str, Any]:
    """Inspect live Blender 5.2 meshes, dimensions, unshaded count, lights, camera, and attached files."""
    meshes: List[str] = []
    unshaded: List[str] = []
    lights: List[str] = []
    cameras: List[str] = []
    selected: List[str] = []
    engine = "CYCLES"
    try:
        import bpy

        engine = str(bpy.context.scene.render.engine)
        selected = [o.name for o in (getattr(bpy.context, "selected_objects", None) or [])][:10]
        for o in bpy.data.objects:
            if o.hide_viewport:
                continue
            if o.type == "MESH" and o.data:
                d = o.dimensions
                mats = len(o.data.materials)
                meshes.append(f"{o.name} ({d.x:.1f}x{d.y:.1f}x{d.z:.1f}m, mats={mats})")
                if mats == 0:
                    unshaded.append(o.name)
            elif o.type == "LIGHT":
                lights.append(f"{o.name} ({o.data.type}, {getattr(o.data, 'energy', 0):.0f}W)")
            elif o.type == "CAMERA":
                cameras.append(o.name)
    except Exception:
        pass

    attached_names: List[str] = []
    attached_snippets: List[str] = []
    for fp in (STATE.attached_files or []):
        if not os.path.isfile(fp):
            continue
        bname = os.path.basename(fp)
        attached_names.append(bname)
        ext = os.path.splitext(bname)[1].lower()
        if ext in _TEXT_EXTS:
            try:
                with open(fp, "r", encoding="utf-8", errors="ignore") as fh:
                    attached_snippets.append(f"[{bname}]:\n{fh.read(1400)}")
            except Exception:
                pass
        elif ext in (".zip", ".rar"):
            try:
                from ..core.archive_reader import extract_pipeline_archive

                man = extract_pipeline_archive(fp)
                if man.get("ok"):
                    acts = [a.get("name", "Act") for a in man.get("acts", [])]
                    attached_snippets.append(f"[Archive {bname}]: Acts={acts}, Scripts={len(man.get('scripts', []))}, Assets={len(man.get('assets', []))}")
            except Exception:
                pass

    return {
        "engine": engine,
        "meshes": meshes[:24],
        "unshaded": unshaded[:20],
        "lights": lights[:10],
        "cameras": cameras[:6],
        "selected": selected,
        "attached_names": attached_names,
        "attached_snippets": attached_snippets[:3],
    }


def _extract_expanded_prompt_text(turn: Any) -> str:
    """Extract clean director prompt whether the LLM returned JSON `final_answer` or plain markdown prose."""
    for candidate in (
        getattr(turn, "final_answer", ""),
        getattr(turn, "raw_text", ""),
        getattr(turn, "thought", ""),
    ):
        txt = str(candidate or "").strip()
        if not txt:
            continue
        # Strip <think>...</think> blocks & markdown JSON wrappers if present
        txt = re.sub(r"<think>.*?</think>", "", txt, flags=re.DOTALL | re.IGNORECASE).strip()
        if txt.startswith("{") and '"final_answer"' in txt:
            try:
                obj = json.loads(txt)
                if isinstance(obj, dict) and obj.get("final_answer"):
                    txt = str(obj["final_answer"]).strip()
            except Exception:
                pass
        if len(txt) >= 120 and "executed locally in zero-data mode" not in txt.lower():
            return txt
    return ""


def _build_rich_deterministic_prompt(base: str, domains: List[str], ctx: Dict[str, Any]) -> str:
    """Rich, scene-aware fallback prompt if all LLMs are offline—strictly faithful to user input & live scene."""
    low = base.lower()
    is_night = any(k in low for k in ("night", "cyber", "neon", "noir", "dark", "rain", "moon", "alley"))
    is_full_render = any(k in low for k in ("full render", "render pipeline", "final production", "texture", "material"))

    lines = [f"PRODUCTION BRIEF — {base}", ""]
    lines.append("1. INTENT & SCENE CONTINUITY")
    if ctx["meshes"]:
        lines.append(
            f"   • Preserve all {len(ctx['meshes'])} existing Blender 5.2 meshes ({', '.join(m.split(' ')[0] for m in ctx['meshes'][:12])}). Do NOT wipe the scene."
        )
        if ctx["unshaded"]:
            lines.append(f"   • Priority unshaded meshes ({len(ctx['unshaded'])}): {', '.join(ctx['unshaded'][:12])}.")
    else:
        lines.append(f"   • Construct the complete 3D scene for '{base}' from scratch in real-world metric scale grounded cleanly on Z=0.")
    if ctx["attached_names"]:
        lines.append(f"   • Follow attached pipeline files strictly: {', '.join(ctx['attached_names'][:8])}.")

    lines.append("")
    lines.append("2. GEOMETRY, PROPORTIONS & SPATIAL LAYOUT")
    lines.append("   • Hero focal structures with crisp bevels (0.01–0.03m), clean quads/smooth shading, and layered foreground/midground/background depth.")
    lines.append("   • Place all secondary props deterministically via `solve_spatial_constraints` (zero floating or interpenetrating meshes).")

    lines.append("")
    lines.append("3. UVs & MULTI-LAYER PBR MATERIALS")
    lines.append("   • Run `unwrap_and_prep_uvs` across all target meshes before shading.")
    lines.append("   • Author physically accurate Principled BSDF materials per object class with Base Color variation, Noise/Multifractal Roughness maps, Bump/Normal micro-detail, Metallic/IOR calibration, and emissive/glass accents where appropriate (zero unshaded grey meshes).")

    lines.append("")
    lines.append("4. LIGHTING, ATMOSPHERE & MOOD")
    if is_night:
        lines.append("   • Night/dramatic lighting: deep cool ambient sky, motivated warm/cyan practical accent lights, soft shadow falloff, subtle volumetric haze, and specular wet-surface reflections.")
    else:
        lines.append("   • Physically plausible golden-hour or studio key/fill/rim lighting with `MULTIPLE_SCATTERING` sky, crisp long soft shadows, and balanced contrast.")

    lines.append("")
    lines.append("5. CAMERA, RENDER & VERIFICATION")
    lines.append(f"   • Frame a hero 32–50mm cinema camera with subtle Depth of Field, AgX color management, compositor glare, and {'full Cycles/EEVEE production render settings' if is_full_render else 'clean viewport/render setup'}.")
    lines.append(f"   • Designated Domains: {', '.join(domains)} | Final Pass: run `audit_scene_spatial_qa` and `run_vlm_visual_verification`.")
    return "\n".join(lines)


def research_web_design_context(query: str) -> Dict[str, Any]:
    """Generate an accurate visual prototype via User Reference / Gemini Desktop Bridge (:8090) / Nano Banana 3."""
    q = (query or "").strip()
    if not q:
        return {"ok": False, "design_notes": [], "preview_image_path": "", "preview_source": ""}
    preview_path, preview_source = generate_vision_prototype_image(q)
    return {
        "ok": bool(preview_path),
        "design_notes": [],
        "preview_image_path": preview_path,
        "preview_source": preview_source,
    }


def run_smart_vision(
    raw_prompt: str,
    provider_id: str = "",
    model_id: str = "",
    fetch_web: bool = True,
) -> Dict[str, Any]:
    """Deep Smart Vision Engine: analyzes user prompt + live Blender scene + attachments and generates a complete production prompt."""
    base = (raw_prompt or "").strip() or "Inspect and polish the active Blender scene"
    domains = classify_prompt_domains(base)
    ctx = _gather_deep_scene_context()
    web = research_web_design_context(base) if fetch_web else {"preview_image_path": "", "preview_source": ""}

    # Build rich context snapshot for the Creative Director LLM
    ctx_parts = [f"USER INPUT: {base}", f"DESIGNATED DOMAINS: {', '.join(domains)}", f"RENDER ENGINE: {ctx['engine']}"]
    if ctx["meshes"]:
        ctx_parts.append(f"EXISTING BLENDER MESHES ({len(ctx['meshes'])}): " + "; ".join(ctx["meshes"][:16]))
    if ctx["unshaded"]:
        ctx_parts.append(f"CURRENTLY UNSHADED MESHES ({len(ctx['unshaded'])}): " + ", ".join(ctx["unshaded"][:16]))
    if ctx["lights"]:
        ctx_parts.append("EXISTING LIGHTS: " + ", ".join(ctx["lights"]))
    if ctx["cameras"]:
        ctx_parts.append("EXISTING CAMERAS: " + ", ".join(ctx["cameras"]))
    if ctx["selected"]:
        ctx_parts.append("USER SELECTED: " + ", ".join(ctx["selected"]))
    if ctx["attached_snippets"]:
        ctx_parts.append("ATTACHED PIPELINE CONTENT:\n" + "\n\n".join(ctx["attached_snippets"]))
    context_blob = "\n".join(ctx_parts)

    director_sys = (
        "You are Aether's Senior 3D Creative Director & Technical Pipeline Architect for Blender 5.2. "
        "Transform the user's input, existing scene objects, and attached pipeline files into a REAL, "
        "comprehensive, production-ready Blender 5.2 execution prompt.\n"
        "RULES:\n"
        "- Faithfully honor EVERY detail of the user's intent. If EXISTING BLENDER MESHES are present, reference "
        "those exact object names directly (never wipe or invent an unrelated scene).\n"
        "- Specify concrete technical details: metric scale/proportions, bevels, spatial placement, per-object "
        "Principled BSDF PBR recipes (exact albedo colors, roughness ranges, metallic/IOR, noise/bump scale, "
        "emission/glass settings), lighting direction/Kelvin/intensity/shadows, camera lens/DoF, AgX, and compositor glare.\n"
        "- Output clean structured numbered sections (1. Vision & Scope, 2. Geometry & Spatial Layout, "
        "3. UVs & Per-Object PBR Materials, 4. Lighting & Atmosphere, 5. Camera, Render & QA). No JSON wrapper."
    )

    refined = ""
    used_provider = "deterministic"

    # Tier 1: Direct Local Runtime (:9931) pure-text director completion (fast, zero JSON-schema truncation!)
    try:
        from ..runtime import LOCAL_RUNTIME

        if LOCAL_RUNTIME.health_check().get("ready"):
            lr = LOCAL_RUNTIME.chat_completion(
                system_prompt=director_sys,
                user_prompt=context_blob,
                temperature=0.35,
                max_tokens=1100,
                json_mode=False,
                enable_thinking=False,
                timeout=35.0,
            )
            txt = re.sub(r"<think>.*?</think>", "", str(lr.get("content") or ""), flags=re.DOTALL | re.IGNORECASE).strip()
            if lr.get("ok") and len(txt) >= 140:
                refined = txt
                used_provider = f"Local {getattr(LOCAL_RUNTIME.loaded_model, 'id', ':9931')}"
    except Exception as exc:
        STATE.log(f"Smart Vision local direct err: {exc}")

    # Tier 2: Direct Nous Portal Free model completion (if signed in & Local wasn't ready)
    if not refined:
        try:
            from ..providers.adapters import NOUS_INFERENCE_BASE, _read_nous_portal_token, discover_nous_portal_free_models

            tok = _read_nous_portal_token()
            free_models = discover_nous_portal_free_models()
            if tok and free_models:
                mid_free = free_models[0][0]
                body = json.dumps({
                    "model": mid_free,
                    "messages": [
                        {"role": "system", "content": director_sys},
                        {"role": "user", "content": context_blob},
                    ],
                    "temperature": 0.35,
                    "max_tokens": 1100,
                }).encode("utf-8")
                req = urllib.request.Request(
                    f"{NOUS_INFERENCE_BASE}/chat/completions",
                    data=body,
                    headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json", "User-Agent": "hermes-cli"},
                    method="POST",
                )
                with _NO_PROXY_OPENER.open(req, timeout=25.0) as resp:
                    nd = json.loads(resp.read().decode("utf-8", errors="ignore"))
                txt = str(((nd.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
                txt = re.sub(r"<think>.*?</think>", "", txt, flags=re.DOTALL | re.IGNORECASE).strip()
                if len(txt) >= 140:
                    refined = txt
                    used_provider = f"Nous Free ({mid_free})"
        except Exception as exc:
            STATE.log(f"Smart Vision Nous err: {exc}")

    # Tier 3: Active provider ReAct fallback
    if not refined:
        pid = provider_id or STATE.active_provider or "gemini_api"
        mid = model_id or STATE.active_model or ""
        if pid not in ("builtin_autonomous", "gemini_desktop"):
            try:
                prov = PROVIDER_REGISTRY.get(pid)
                turn = prov.chat_turn(
                    [{"role": "user", "content": director_sys + "\n\n" + context_blob}],
                    {"engine": ctx["engine"], "object_count": len(ctx["meshes"])},
                    [],
                    model_id=mid,
                )
                extracted = _extract_expanded_prompt_text(turn)
                if extracted:
                    refined = extracted
                    used_provider = pid
            except Exception as exc:
                STATE.log(f"Smart Vision provider fallback ({pid}): {exc}")

    if not refined:
        refined = _build_rich_deterministic_prompt(base, domains, ctx)

    proto = {
        "ok": True,
        "raw_prompt": base,
        "refined_prompt": refined,
        "domains": domains,
        "design_notes": [],
        "preview_image_path": web.get("preview_image_path", ""),
        "preview_source": web.get("preview_source", "") or f"Smart Vision ({used_provider})",
        "confirmed": False,
        "timestamp": time.time(),
    }
    STATE.vision_prototype = proto
    STATE.refined_prompt_text = refined
    return proto
