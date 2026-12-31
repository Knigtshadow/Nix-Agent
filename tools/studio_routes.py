"""The studios' API, kept out of server.py. Each handler returns (payload, status).

`ctx` carries what only the server knows: run_folder(), uploads, and resolve(path), which applies the
same file limits as /api/media/file.
"""
from __future__ import annotations

from pathlib import Path

import image_studio
import omni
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
    if path == "/api/studio/templates":
        import template_library

        try:
            return template_library.listing(), 200
        except (ValueError, OSError) as exc:
            return {"templates": [], "selection": {}, "error": str(exc)[:600]}, 200
    if path == "/api/studio/ae":
        import ae_engine

        try:
            return {"effects": ae_engine.catalog()}, 200
        except (ValueError, OSError) as exc:
            return {"effects": [], "error": str(exc)[:600]}, 200
    if path == "/api/studio/omni":
        folder = ctx.run_folder()
        return {**omni.state(folder), "media": video_studio.media(folder, ctx.uploads),
                "cut": (folder / video_studio.TIMELINE).is_file()}, 200
    if path == "/api/studio/omni/effects":
        return {"effects": omni.effects(waiting=True)}, 200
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


def _omni(what: str, body: dict, ctx):
    """Omni Studio's own actions. The user's clicks come through here, an agent's through studio_act."""
    folder = ctx.run_folder()
    if what == "act":
        return omni.act(folder, body.get("actions"), "You")
    if what == "poll":   # only what is new since the studio last asked
        since = body.get("since") if isinstance(body.get("since"), int) else 0
        now = omni.live(folder)
        import omni_make

        out = {"seq": now["seq"], "ideas": omni.ideas(folder), "story": storyboard.load(folder)["rev"], "work": omni_make.lines(folder)}
        if now["seq"] != since:
            fresh = omni.state(folder)
            out.update(seq=fresh["seq"], comp=fresh["comp"], events=[e for e in fresh["events"] if e["seq"] > since])
        return out
    if what == "import":
        timeline = video_studio.load(folder)["timeline"]
        if not timeline:
            raise ValueError("there is no cut timeline to bring in")
        actions, done = omni.from_timeline(timeline), []
        for i in range(0, len(actions), omni.MAX_ACTIONS):
            done += omni.act(folder, actions[i:i + omni.MAX_ACTIONS], "You")["problems"]
        return {"problems": done}
    if what == "drop":   # the user takes a made effect out of the studio
        omni.drop_effect(str(body.get("name") or ""))
        return {"ok": True}
    if what == "scene":
        import omni_make

        omni_make.scene(folder, body.get("scene") if isinstance(body.get("scene"), dict) else {}, "Blender")
        return {"ok": True}
    if what == "swarm":
        import omni_swarm

        if body.get("stop") is True:
            return {"stopped": omni_swarm.stop(folder)}
        return {"workers": omni_swarm.run(folder, {"goal": body.get("goal"), "rounds": 2}, "You").total}
    if what == "sound":
        import omni_sound

        return omni_sound.place(folder, {k: body.get(k) for k in ("music", "drop", "bpm", "list") if body.get(k)}, "You")
    if what == "idea":
        if body.get("id"):
            return omni.answer_idea(folder, str(body["id"]), str(body.get("answer") or ""), body.get("yes") is True)
        with omni.locked(folder):
            return omni.add_idea(folder, body.get("text"))
    if what == "model":
        path = ctx.resolve(str(body.get("src") or ""))
        if path.suffix != ".json" or path.parent.name != "models" or path.parent.parent.name != "omni" or not path.is_file():
            raise ValueError("not a studio model")
        import json

        return json.loads(path.read_text(encoding="utf-8"))
    if what == "build":
        import omni_model

        try:
            source = ctx.resolve(str(body.get("src") or ""))
        except (PermissionError, OSError) as exc:
            raise ValueError("not allowed: that file") from exc
        return omni_model.build(folder, source, str(body.get("mode") or "extrude"), video_studio._number(body.get("depth"), 0.14, 0.01, 1))
    import omni_export

    if what == "frames":
        return omni_export.frames(body.get("job"), body.get("first"), body.get("images"))
    if what == "cancel":
        return omni_export.cancel(body.get("job"))
    if what == "snapshot":
        return omni_export.snapshot(folder, body.get("image"), body.get("problems"))
    if what == "export":
        return omni_export.finish(folder, body.get("comp"), body.get("job"), lambda src: _source(ctx, src))
    if what == "ae":
        import time

        import ae_engine

        scene, lost = omni_export.to_after_effects(body.get("comp") or omni.load(folder), lambda src: _source(ctx, src))
        name = f"omni/exports/omni-ae-{time.strftime('%Y-%m-%d-%H-%M-%S')}.mp4"
        made = ae_engine.render(scene, Path(name), folder)
        return {"path": name, "skipped": made["skipped"], "lost": lost}
    return None


def post(path: str, body: dict, ctx):
    try:
        if path.startswith("/api/studio/omni/"):
            out = _omni(path.rsplit("/", 1)[1], body, ctx)
            return (out, 200) if out is not None else None
        if path == "/api/studio/templates/select":
            import template_library

            return template_library.confirm(body.get("key")), 200
        if path == "/api/studio/templates/broll":
            import template_library

            return template_library.set_broll(body.get("path")), 200
        if path == "/api/studio/templates/video":
            import template_library

            return template_library.set_video(body.get("path")), 200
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
