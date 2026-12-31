"""Orion Motion Studio: turn a JSON shot list into a rendered movie with Blender 5.2.

Runs inside Blender:
    blender -b --factory-startup --python orionfilm.py -- film.json OUT_DIR check|preview|final

check   builds every shot and reports problems without rendering (seconds)
preview renders small, low-sample frames into OUT_DIR/preview.mp4
final   renders at the spec's resolution into OUT_DIR/film.mp4, plus one .blend per shot

World: Z is up, the default camera sits at -Y looking toward +Y. Times are seconds.
Custom scripts may `import orionfilm` and reuse the helpers below.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

# ---------------------------------------------------------------- easing
EASE = {
    "linear": lambda t: t,
    "in": lambda t: t ** 3,
    "out": lambda t: 1 - (1 - t) ** 3,
    "in_out": lambda t: 4 * t ** 3 if t < .5 else 1 - (-2 * t + 2) ** 3 / 2,
    "out_expo": lambda t: 1.0 if t >= 1 else 1 - 2 ** (-10 * t),
    "out_back": lambda t: 1 + 2.70158 * (t - 1) ** 3 + 1.70158 * (t - 1) ** 2,
    "out_elastic": lambda t: t if t in (0, 1) else 2 ** (-10 * t) * math.sin((t * 10 - .75) * 2.0944) + 1,
}
PROPS = {"location": "location", "rotation": "rotation_euler", "scale": "scale"}
SHAPES = ("cube", "sphere", "cylinder", "cone", "torus", "plane", "monkey", "text", "empty")


def color(value, default=(0.8, 0.8, 0.8)):
    """'#RRGGBB' (sRGB) or [r, g, b] to linear RGBA."""
    if isinstance(value, str) and value.startswith("#") and len(value) == 7:
        rgb = [int(value[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        rgb = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in rgb]
    else:
        rgb = list(value or default)[:3]
    return (*rgb, 1.0)


def material(name, spec):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    base = color(spec.get("color"))
    bsdf.inputs["Base Color"].default_value = base
    bsdf.inputs["Metallic"].default_value = float(spec.get("metallic", 0.0))
    bsdf.inputs["Roughness"].default_value = float(spec.get("roughness", 0.4))
    if spec.get("emission"):
        bsdf.inputs["Emission Color"].default_value = base
        bsdf.inputs["Emission Strength"].default_value = float(spec["emission"])
    return mat


def link(obj):
    bpy.context.scene.collection.objects.link(obj)
    return obj


def add_object(spec, index=0):
    """Create one object from its spec and return it."""
    kind = spec.get("type", "cube")
    name = spec.get("name") or f"{kind}_{index}"
    if kind == "text":
        curve = bpy.data.curves.new(name, "FONT")
        curve.body = str(spec.get("text", name))
        curve.size = float(spec.get("size", 1.0))
        curve.align_x, curve.align_y = "CENTER", "CENTER"
        curve.extrude = float(spec.get("extrude", 0.03))
        curve.bevel_depth = float(spec.get("bevel", 0.006))
        if spec.get("font"):
            curve.font = bpy.data.fonts.load(spec["font"])
        obj = link(bpy.data.objects.new(name, curve))
        base_rotation = (math.pi / 2, 0, 0)  # stand up and face the default camera
    elif kind == "empty":
        obj = link(bpy.data.objects.new(name, None))
        base_rotation = (0, 0, 0)
    else:
        ops = bpy.ops.mesh
        add = {"cube": lambda: ops.primitive_cube_add(size=2),
               "sphere": lambda: ops.primitive_uv_sphere_add(segments=64, ring_count=32),
               "cylinder": lambda: ops.primitive_cylinder_add(vertices=64),
               "cone": lambda: ops.primitive_cone_add(vertices=64),
               "torus": lambda: ops.primitive_torus_add(major_segments=96, minor_segments=24),
               "plane": lambda: ops.primitive_plane_add(size=2),
               "monkey": lambda: ops.primitive_monkey_add()}
        if kind not in add:
            raise ValueError(f"unknown object type {kind!r}; use one of {', '.join(SHAPES)}")
        add[kind]()
        obj = bpy.context.object
        obj.name = name
        if kind in ("sphere", "torus", "monkey"):
            for poly in obj.data.polygons:
                poly.use_smooth = True
        if spec.get("bevel"):
            mod = obj.modifiers.new("bevel", "BEVEL")
            mod.width, mod.segments = float(spec["bevel"]), 4
        base_rotation = (0, 0, 0)
    if obj.data is not None:
        obj.data.materials.append(material(name, spec))
    obj.location = spec.get("location", (0, 0, 0))
    extra = [math.radians(a) for a in spec.get("rotation", (0, 0, 0))]
    obj.rotation_euler = [b + e for b, e in zip(base_rotation, extra)]
    scale = spec.get("scale", 1)
    obj.scale = [scale] * 3 if isinstance(scale, (int, float)) else scale
    obj["base_rotation"] = base_rotation
    return obj


def animate(obj, prop, keys, fps, ease="in_out"):
    """Key every frame between [time, value] pairs, so easing needs no curve editing."""
    path = PROPS[prop]
    base = obj.get("base_rotation", (0, 0, 0))

    def value(v):
        v = [v] * 3 if isinstance(v, (int, float)) else list(v)
        if prop == "rotation":
            v = [math.radians(a) + base[i] for i, a in enumerate(v)]
        return v

    keys = sorted(([float(t), value(v)] for t, v in keys), key=lambda k: k[0])
    for (t0, a), (t1, b) in zip(keys, keys[1:]):
        f0, f1 = round(t0 * fps) + 1, round(t1 * fps) + 1
        for frame in range(f0, f1 + 1):
            k = EASE.get(ease, EASE["in_out"])((frame - f0) / max(1, f1 - f0))
            setattr(obj, path, [x + (y - x) * k for x, y in zip(a, b)])
            obj.keyframe_insert(path, frame=frame)


def entrance(obj, preset, at, length, fps):
    """Ready-made motion-graphics entrances."""
    loc, scl = list(obj.location), list(obj.scale)
    rot = [math.degrees(r - b) for r, b in zip(obj.rotation_euler, obj["base_rotation"])]
    end = at + length
    if preset == "pop":
        animate(obj, "scale", [[at, 0.001], [end, scl]], fps, "out_back")
    elif preset == "rise":
        animate(obj, "location", [[at, [loc[0], loc[1], loc[2] - 1.2]], [end, loc]], fps, "out_expo")
        animate(obj, "scale", [[at, 0.001], [at + length * .4, scl]], fps, "out")
    elif preset in ("slide_left", "slide_right"):
        off = -9 if preset == "slide_left" else 9
        animate(obj, "location", [[at, [loc[0] + off, loc[1], loc[2]]], [end, loc]], fps, "out_expo")
    elif preset == "spin":
        animate(obj, "rotation", [[at, [rot[0], rot[1], rot[2] - 180]], [end, rot]], fps, "out_expo")
        animate(obj, "scale", [[at, 0.001], [end, scl]], fps, "out_back")
    else:
        raise ValueError(f"unknown entrance {preset!r}; use pop, rise, slide_left, slide_right or spin")


def camera_move(spec, frames, fps):
    cam_data = bpy.data.cameras.new("camera")
    cam_data.lens = float(spec.get("lens", 50))
    cam = link(bpy.data.objects.new("camera", cam_data))
    target = link(bpy.data.objects.new("camera_target", None))
    target.location = spec.get("target", (0, 0, 0))
    track = cam.constraints.new("TRACK_TO")
    track.target, track.track_axis, track.up_axis = target, "TRACK_NEGATIVE_Z", "UP_Y"
    start = spec.get("from", (0, -12, 2))
    cam.location = start
    cam["base_rotation"] = (0, 0, 0)
    if spec.get("to"):
        animate(cam, "location", [[0, start], [(frames - 1) / fps, spec["to"]]], fps, spec.get("ease", "in_out"))
    if spec.get("focus_blur"):
        cam_data.dof.use_dof = True
        cam_data.dof.focus_object = target
        cam_data.dof.aperture_fstop = float(spec["focus_blur"])
    bpy.context.scene.camera = cam
    return cam


def three_point_lights(strength=1.0):
    for name, pos, power, tint, size in (("key", (-5, -6, 6), 900, (1, .96, .9), 4),
                                         ("fill", (6, -4, 2), 300, (.82, .88, 1), 6),
                                         ("rim", (3, 5, 5), 700, (1, 1, 1), 3)):
        data = bpy.data.lights.new(name, "AREA")
        data.energy, data.color, data.size = power * strength, tint, size
        light = link(bpy.data.objects.new(name, data))
        light.location = pos
        light.rotation_euler = (-Vector(pos)).to_track_quat("-Z", "Y").to_euler()


def reset_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    return bpy.context.scene


def build_shot(shot, film):
    scene = reset_scene()
    fps = int(film.get("fps", 24))
    frames = max(2, round(float(shot.get("duration", 3)) * fps))
    scene.render.fps = fps
    scene.frame_start, scene.frame_end = 1, frames
    world = bpy.data.worlds.new("world")
    world.use_nodes = True
    bg = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs["Color"].default_value = color(shot.get("background") or film.get("background", "#0b0d12"))
    scene.world = world
    cam = camera_move(shot.get("camera", {}), frames, fps)
    three_point_lights(float(shot.get("light_strength", film.get("light_strength", 1.0))))
    if shot.get("ground"):
        add_object({"type": "plane", "name": "ground", "scale": 40, "color": shot.get("ground"),
                    "location": (0, 0, float(shot.get("ground_height", -1.5))), "roughness": 0.6})
    objects = []
    for i, spec in enumerate(shot.get("objects", [])):
        obj = add_object(spec, i)
        objects.append((obj, spec))
        enter = spec.get("enter")
        if enter:
            enter = {"preset": enter} if isinstance(enter, str) else enter
            entrance(obj, enter.get("preset", "pop"), float(enter.get("at", 0)), float(enter.get("length", .7)), fps)
        for anim in spec.get("animate", []):
            animate(obj, anim["property"], anim["keys"], fps, anim.get("ease", "in_out"))
    return scene, cam, objects, frames


def check_shot(name, scene, cam, objects, frames):
    """Problems a text-only agent cannot see: empty, off-screen or late content."""
    warnings = []
    if not objects:
        warnings.append(f"{name}: no objects")
    scene.frame_set(max(1, round(frames * .8)))
    bpy.context.view_layer.update()
    for obj, spec in objects:
        if obj.data is None:
            continue
        points = [world_to_camera_view(scene, cam, obj.matrix_world @ Vector(c)) for c in obj.bound_box]
        xs, ys = [p.x for p in points], [p.y for p in points]
        if all(p.z <= 0 for p in points) or max(xs) < 0 or min(xs) > 1 or max(ys) < 0 or min(ys) > 1:
            warnings.append(f"{name}: '{obj.name}' is outside the frame")
        elif spec.get("type") == "text":
            if min(xs) < .03 or max(xs) > .97:
                warnings.append(f"{name}: text '{obj.name}' runs past the side of the frame; lower its size")
            elif max(ys) - min(ys) < .025:
                warnings.append(f"{name}: text '{obj.name}' is too small to read")
        elif min(xs) < -.02 or max(xs) > 1.02 or min(ys) < -.02 or max(ys) > 1.02:
            warnings.append(f"{name}: '{obj.name}' is cut off by the frame; lower its scale or move the camera back")
        for anim in spec.get("animate", []):
            if max(k[0] for k in anim["keys"]) * scene.render.fps > frames:
                warnings.append(f"{name}: '{obj.name}' animates past the end of the shot")
    return warnings


def render_settings(scene, film, mode):
    width, height = film.get("resolution", (1920, 1080))
    final = mode == "final"
    if not final:
        width, height = width // 4 * 2 // 2, height // 4 * 2 // 2
    scene.render.resolution_x, scene.render.resolution_y = width, height
    scene.render.resolution_percentage = 100
    if film.get("engine") == "cycles" and final:
        scene.render.engine = "CYCLES"
        scene.cycles.samples = int(film.get("samples", 96))
        scene.cycles.use_denoising = True
    else:
        scene.render.engine = "BLENDER_EEVEE"
        scene.eevee.taa_render_samples = int(film.get("samples", 64)) if final else 8


def render_frames(scene, folder):
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.png"):
        old.unlink()
    scene.render.image_settings.media_type = "IMAGE"
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = str(folder / "f_")
    bpy.ops.render.render(animation=True)
    return sorted(folder.glob("*.png"))


def assemble(sequences, film, mode, output, audio=None):
    """Edit the rendered shots together (with cross-fades) into an H.264 movie."""
    scene = reset_scene()
    render_settings(scene, film, mode)
    scene.render.fps = int(film.get("fps", 24))
    scene.view_settings.view_transform = "Standard"  # frames are already graded
    editor = scene.sequence_editor_create()
    fade = round(float(film.get("crossfade", 0.4)) * scene.render.fps)
    start, previous = 1, None
    for i, frames in enumerate(sequences):
        overlap = min(fade, len(frames) // 2, len(sequences[i - 1]) // 2) if i else 0
        start -= overlap
        strip = editor.strips.new_image(f"shot{i}", str(frames[0]), channel=1 + i % 2, frame_start=start)
        for path in frames[1:]:
            strip.elements.append(path.name)
        if overlap:
            editor.strips.new_effect(f"fade{i}", "CROSS", channel=3, frame_start=start, length=overlap,
                                     input1=previous, input2=strip)
        previous, start = strip, start + len(frames)
    scene.frame_start, scene.frame_end = 1, start - 1
    if audio:
        editor.strips.new_sound("soundtrack", str(audio), channel=4, frame_start=1)
        scene.render.ffmpeg.audio_codec = "AAC"
    image = scene.render.image_settings
    image.media_type = "VIDEO"
    image.file_format = "FFMPEG"
    scene.render.ffmpeg.format = "MPEG4"
    scene.render.ffmpeg.codec = "H264"
    scene.render.ffmpeg.constant_rate_factor = "HIGH"
    scene.render.filepath = str(output)
    bpy.ops.render.render(animation=True)
    return (start - 1) / scene.render.fps


def make_film(film, out_dir, mode="preview"):
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    shots = film.get("shots") or []
    if not shots:
        raise ValueError("the film has no shots")
    warnings, sequences, seconds = [], [], 0.0
    for i, shot in enumerate(shots):
        name = shot.get("name") or f"shot_{i + 1:02d}"
        scene, cam, objects, frames = build_shot(shot, film)
        render_settings(scene, film, mode)
        warnings += check_shot(name, scene, cam, objects, frames)
        seconds += frames / scene.render.fps
        if mode == "check":
            continue
        if mode == "final":
            bpy.ops.wm.save_as_mainfile(filepath=str(out / f"{i + 1:02d}_{Path(name).name}.blend"))
        sequences.append(render_frames(scene, out / "frames" / mode / f"{i + 1:02d}"))
    report = {"ok": True, "mode": mode, "shots": len(shots), "seconds": round(seconds, 2), "warnings": warnings}
    if sequences:
        output = out / ("film.mp4" if mode == "final" else "preview.mp4")
        audio = film.get("audio")
        if audio and not Path(audio).is_file():
            warnings.append(f"soundtrack not found: {audio}")
            audio = None
        report["seconds"] = round(assemble(sequences, film, mode, output, audio), 2)
        report["movie"] = str(output)
    return report


def main(argv):
    spec_path, out_dir = argv[0], argv[1]
    mode = argv[2] if len(argv) > 2 else "preview"
    try:
        film = json.loads(Path(spec_path).read_text(encoding="utf-8-sig"))
        if film.get("audio"):  # relative to the spec file
            film["audio"] = str((Path(spec_path).resolve().parent / film["audio"]))
        report = make_film(film, out_dir, mode)
    except Exception as exc:  # noqa: BLE001 - the caller needs the reason as data
        report = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    print("ORIONFILM " + json.dumps(report))


if __name__ == "__main__" and "--" in sys.argv:
    main(sys.argv[sys.argv.index("--") + 1:])
