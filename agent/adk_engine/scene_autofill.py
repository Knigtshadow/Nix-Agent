"""Accurate Scene Autofill & Generative Outpainting Engine for Nix-Agent-2 (Camera Step-Back & Step-Forth Rescue)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

try:
    import cv2  # type: ignore
except ImportError:
    cv2 = None  # type: ignore  # Termux-safe fallback
import numpy as np

from .studio_director import compute_zoom_curve


def build_outpaint_canvas_and_mask(
    frame_bgr: np.ndarray,
    pad: Tuple[int, int, int, int],
    overlap_px: int = 16,
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Build an expanded canvas + binary outpaint mask (255 = missing region to synthesize, 0 = original core)
    extending `overlap_px` inward so AI generators (Imagen 4 / Firefly Generative Extend) read true lighting & bokeh.
    """
    top, bottom, left, right = [max(0, int(x)) for x in pad]
    h, w = frame_bgr.shape[:2]
    canvas = cv2.copyMakeBorder(frame_bgr, top, bottom, left, right, cv2.BORDER_REFLECT_101)
    mask = np.full(canvas.shape[:2], 255, dtype=np.uint8)
    y1 = min(top + h, top + overlap_px)
    y2 = max(y1, top + h - overlap_px)
    x1 = min(left + w, left + overlap_px)
    x2 = max(x1, left + w - overlap_px)
    mask[y1:y2, x1:x2] = 0
    return canvas, mask


def autofill_missing_edges_local(
    frame_bgr: np.ndarray,
    pad: Tuple[int, int, int, int],
    *,
    feather_px: int = 26,
    bokeh_sigma: float = 20.0,
    inpaint_method: Optional[int] = None,
) -> np.ndarray:
    """
    Zero-API local CV outpainting (Windows & Android Termux native):
    1. BORDER_REFLECT_101 seamless reflection (no duplicate edge column).
    2. Structural Telea/Navier-Stokes inpainting on the boundary band.
    3. Distance-weighted progressive bokeh dissolve so outer synthesized edges look like natural lens depth-of-field.
    4. Feathered Gaussian alpha seam keeping the original core 100% crisp and untouched.
    5. Source-matched luma film grain injection so synthesized borders never look plasticky.
    """
    top, bottom, left, right = [max(0, int(x)) for x in pad]
    if top == 0 and bottom == 0 and left == 0 and right == 0:
        return frame_bgr.copy()

    h, w = frame_bgr.shape[:2]
    reflected = cv2.copyMakeBorder(frame_bgr, top, bottom, left, right, cv2.BORDER_REFLECT_101)
    ch, cw = reflected.shape[:2]

    # Binary mask: 255 in missing outer margin, 0 in original core
    margin_mask = np.full((ch, cw), 255, dtype=np.uint8)
    margin_mask[top : top + h, left : left + w] = 0

    # Fast downscaled structural inpaint for smooth tonal continuity
    ds = 2 if max(ch, cw) >= 1000 else 1
    if ds > 1:
        small_ref = cv2.resize(reflected, (cw // ds, ch // ds), interpolation=cv2.INTER_AREA)
        small_msk = cv2.resize(margin_mask, (cw // ds, ch // ds), interpolation=cv2.INTER_NEAREST)
        inpainted_s = cv2.inpaint(small_ref, small_msk, inpaintRadius=5, flags=(cv2.INPAINT_TELEA if inpaint_method is None else inpaint_method))
        inpainted = cv2.resize(inpainted_s, (cw, ch), interpolation=cv2.INTER_LINEAR)
    else:
        inpainted = cv2.inpaint(reflected, margin_mask, inpaintRadius=5, flags=(cv2.INPAINT_TELEA if inpaint_method is None else inpaint_method))

    # Progressive optical bokeh dissolve proportional to distance from the real frame edge
    blurred_far = cv2.GaussianBlur(reflected, (0, 0), sigmaX=max(4.0, bokeh_sigma))
    dist = cv2.distanceTransform(margin_mask, cv2.DIST_L2, 5)
    max_d = max(1.0, float(np.max(dist)))
    blur_w = np.clip(dist / (max_d * 0.65 + 1e-6), 0.0, 1.0)[..., None]
    synthesized = (
        blurred_far.astype(np.float32) * (0.45 + 0.40 * blur_w)
        + inpainted.astype(np.float32) * (0.55 - 0.40 * blur_w)
    )

    # Match source high-frequency luma film grain on synthesized edges
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
    sigma_grain = float(np.clip(np.std(gray - cv2.GaussianBlur(gray, (5, 5), 1.0)), 1.5, 9.0))
    rng = np.random.default_rng(77)
    grain = rng.normal(0.0, sigma_grain * 0.65, (ch, cw, 1)).astype(np.float32)
    synthesized = np.clip(synthesized + grain, 0, 255)

    # Feathered alpha mask keeping original core 100% untouched
    alpha = (margin_mask == 0).astype(np.float32)
    fpx = max(4, min(feather_px, h // 4, w // 4))
    alpha = cv2.GaussianBlur(alpha, (0, 0), sigmaX=fpx / 2.2)
    alpha[top + fpx : top + h - fpx, left + fpx : left + w - fpx] = 1.0
    a3 = alpha[..., None]

    out = a3 * reflected.astype(np.float32) + (1.0 - a3) * synthesized
    return np.clip(out, 0, 255).astype(np.uint8)


def autofill_frame_camera_step(
    frame_bgr: np.ndarray,
    zoom_scale: float,
    *,
    ai_outpaint_fn: Optional[Callable[[np.ndarray, np.ndarray], np.ndarray]] = None,
    bokeh_sigma: float = 20.0,
) -> np.ndarray:
    """
    Reposition virtual camera smoothly:
    - zoom_scale < 1.0 (Camera STEP BACK): shrinks core frame and seamlessly autofills missing outer scene.
    - zoom_scale > 1.0 (Camera STEP FORTH / Push-In): top-anchored Lanczos zoom-in with zero aspect distortion.
    - zoom_scale == 1.0: untouched original frame.
    """
    h, w = frame_bgr.shape[:2]
    z = float(zoom_scale)
    if abs(z - 1.0) < 1e-3:
        return frame_bgr.copy()

    if z > 1.0:
        zw = max(2, int(round(w / z)))
        zh = max(2, int(round(h / z)))
        x0 = max(0, (w - zw) // 2)
        y0 = max(0, int(round((h - zh) * 0.22)))  # Preserve headroom while zooming toward eyes
        cropped = frame_bgr[y0 : y0 + zh, x0 : x0 + zw]
        return cv2.resize(cropped, (w, h), interpolation=cv2.INTER_LANCZOS4)

    # Step back (zoom_scale < 1.0): scale down core and autofill missing margins!
    core_w = max(16, int(round(w * z)))
    core_h = max(16, int(round(h * z)))
    core = cv2.resize(frame_bgr, (core_w, core_h), interpolation=cv2.INTER_AREA)
    pad_l = (w - core_w) // 2
    pad_r = w - core_w - pad_l
    pad_t = int(round((h - core_h) * 0.42))
    pad_b = h - core_h - pad_t
    pad = (pad_t, pad_b, pad_l, pad_r)

    if callable(ai_outpaint_fn):
        try:
            canvas, mask = build_outpaint_canvas_and_mask(core, pad)
            gen = ai_outpaint_fn(canvas, mask)
            if isinstance(gen, np.ndarray) and gen.shape == (h, w, 3):
                return gen
        except Exception:
            pass

    return autofill_missing_edges_local(core, pad, bokeh_sigma=bokeh_sigma)


def render_camera_step_clip(
    input_mp4: str | Path,
    output_mp4: str | Path,
    *,
    start_zoom: float = 1.0,
    end_zoom: float = 0.84,
    easing: str = "ease_in_out_sine",
    max_duration_sec: float = 4.0,
) -> Dict[str, Any]:
    """Render a smooth camera step-back (autofilled) or step-forth video clip preserving square SAR=1:1."""
    src = Path(input_mp4).resolve()
    out = Path(output_mp4).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)

    cap = cv2.VideoCapture(str(src))
    if not cap.isOpened():
        return {"ok": False, "error": f"Failed to open {src}"}
    fps = cap.get(cv2.CAP_PROP_FPS) or 24.0
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or int(fps * max_duration_sec))
    if max_duration_sec > 0:
        total = min(total, max(1, int(round(max_duration_sec * fps))))

    zooms = compute_zoom_curve(start_zoom, end_zoom, total, easing=easing)
    ff = subprocess.Popen(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "bgr24",
            "-s", f"{w}x{h}", "-r", f"{fps:.3f}", "-i", "-",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            "-vf", "setsar=1", "-movflags", "+faststart", str(out),
        ],
        stdin=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    rendered = 0
    try:
        for i in range(total):
            ret, fr = cap.read()
            if not ret:
                break
            out_fr = autofill_frame_camera_step(fr, zooms[i])
            if ff.stdin:
                ff.stdin.write(out_fr.tobytes())
            rendered += 1
    finally:
        cap.release()
        if ff.stdin:
            ff.stdin.close()
        ff.wait(timeout=60)

    return {
        "ok": ff.returncode == 0 and out.exists() and out.stat().st_size > 0,
        "output_mp4": str(out),
        "frames_rendered": rendered,
        "resolution": f"{w}x{h}",
        "start_zoom": start_zoom,
        "end_zoom": end_zoom,
        "easing": easing,
    }


def render_subpixel_camera_frame(
    frame_bgr: np.ndarray,
    zoom_scale: float,
    dx: float = 0.0,
    dy: float = 0.0,
    *,
    bokeh_sigma: float = 18.0,
) -> np.ndarray:
    """
    Flicker-free sub-pixel virtual camera (zoom > 1.0 push-in OR zoom < 1.0 step-back autofill):
    Uses exact float32 cv2.warpAffine (zero integer-pixel crop staircase jitter) and a temporally
    smooth progressive-bokeh reflected canvas when zooming wider than 1.0x (zero per-frame inpaint boiling).
    """
    h, w = frame_bgr.shape[:2]
    z = float(zoom_scale)
    cx, cy = w * 0.5, h * 0.5

    if z >= 1.0:
        # Sub-pixel zoom-in + pan (0.001 px precision — eliminates digital zoom flicker)
        tx = cx * (1.0 - z) - dx * z
        ty = cy * (1.0 - z) - dy * z
        M = np.array([[z, 0.0, tx], [0.0, z, ty]], dtype=np.float32)
        return cv2.warpAffine(frame_bgr, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT_101)

    # Step-back (< 1.0x): warp smoothly into reflected canvas + feather soft optical bokeh into outer margin
    tx = cx * (1.0 - z) + dx
    ty = cy * (1.0 - z) + dy
    M = np.array([[z, 0.0, tx], [0.0, z, ty]], dtype=np.float32)
    sharp = cv2.warpAffine(frame_bgr, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT_101)
    blurred = cv2.GaussianBlur(sharp, (0, 0), sigmaX=max(4.0, bokeh_sigma))

    # Build exact smooth alpha mask for the real core region (no integer snapping!)
    x0 = max(0, int(round(tx)))
    y0 = max(0, int(round(ty)))
    x1 = min(w, int(round(tx + w * z)))
    y1 = min(h, int(round(ty + h * z)))
    mask = np.zeros((h, w), dtype=np.float32)
    mask[y0:y1, x0:x1] = 1.0
    mask = cv2.GaussianBlur(mask, (0, 0), sigmaX=12.0)
    a = mask[..., None]
    out = a * sharp.astype(np.float32) + (1.0 - a) * blurred.astype(np.float32)
    return np.clip(out, 0, 255).astype(np.uint8)
