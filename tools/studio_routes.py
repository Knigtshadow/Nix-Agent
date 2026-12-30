"""The studios' API, kept out of server.py. Each handler returns (payload, status).

`ctx` carries what only the server knows: run_folder(), uploads, and resolve(path), which applies the
same file limits as /api/media/file.
"""
from __future__ import annotations

from pathlib import Path

import image_studio
import storyboard
import video_studio

_MEDIA = set().union(*video_studio.KINDS.values())


def _source(ctx, src) -> Path:
    """A timeline file the server is allowed to read."""
    try:
        path = ctx.resolve(str(src or ""))
    except (PermissionError, OSError) as exc:
        raise ValueError(f"not allowed: {src}") from exc
    if path.suffix.lower() not in _MEDIA or not path.is_file():
        raise ValueError(f"not a media file: {src}")
    return path


def get(path: str, ctx):
    if path == "/api/studio/ae":
        import ae_engine

        try:
            return {"effects": ae_engine.catalog()}, 200
        except (ValueError, OSError) as exc:
            return {"effects": [], "error": str(exc)[:600]}, 200
    if path == "/api/studio/video":
        folder = ctx.run_folder()
        return {**video_studio.load(folder), "media": video_studio.media(folder, ctx.uploads)}, 200
    if path == "/api/studio/image":
        folder = ctx.run_folder()
        return {**image_studio.load(folder), "media": video_studio.media(folder, ctx.uploads)}, 200
    if path == "/api/studio/storyboard":
        folder = ctx.run_folder()
        found = storyboard.load(folder)
        score = storyboard.score(folder, found["storyboard"]) if found["storyboard"] else None
        return {**found, "score": score}, 200
    return None


def post(path: str, body: dict, ctx):
    try:
        if path == "/api/studio/video":
            return video_studio.save(ctx.run_folder(), body.get("timeline")), 200
        if path == "/api/studio/image":
            return image_studio.save(ctx.run_folder(), body.get("document")), 200
        if path == "/api/studio/storyboard":
            folder = ctx.run_folder()
            saved = storyboard.save(folder, body.get("storyboard"))
            return {**saved, "score": storyboard.score(folder, saved["storyboard"])}, 200
        if path == "/api/studio/storyboard/build":
            return storyboard.build(ctx.run_folder(), body.get("storyboard")), 200
        if path == "/api/studio/preview":
            import studio_vision

            folder = ctx.run_folder()
            data = body.get("timeline") or video_studio.load(folder)["timeline"]
            return studio_vision.review(folder, data, lambda src: _source(ctx, src)), 200
        if path == "/api/studio/ae/render":
            import time

            import ae_engine

            folder = ctx.run_folder()
            data = video_studio.clean(body.get("timeline") or video_studio.load(folder)["timeline"])
            scene, lost = ae_engine.from_timeline(data)
            for layer in scene["layers"]:
                if layer.get("src"):
                    layer["src"] = str(_source(ctx, layer["src"]))
            name = f"video/exports/orion-ae-{time.strftime('%Y-%m-%d-%H-%M-%S')}.mp4"
            made = ae_engine.render(scene, Path(name), folder)
            return {"path": name, "skipped": made["skipped"], "lost": lost}, 200
        if path == "/api/studio/render":
            import video_render

            return video_render.render(ctx.run_folder(), body.get("timeline"),
                                       lambda src: _source(ctx, src)), 200
        if path == "/api/studio/captions":
            import media_tools

            return {"captions": media_tools.transcribe(media_tools.samples(_source(ctx, body.get("src"))))}, 200
    except (ValueError, OSError, RuntimeError) as exc:
        return {"error": str(exc)[:600]}, 400
    return None
