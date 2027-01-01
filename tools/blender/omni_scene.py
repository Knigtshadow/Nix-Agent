"""Runs inside Blender: builds a whole scene from a description and renders it, or hands its meshes to Omni Studio.

    blender --background --factory-startup --python omni_scene.py -- job.json
It says how far it is on lines that start with ORION, so the studio can show each object and frame as it appears.
"""
import json
import math
import os
import random
import sys
import time

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import omni_forms as forms  # noqa: E402
import omni_looks as looks  # noqa: E402
import omni_parts as pieces  # noqa: E402
import omni_physics as physics  # noqa: E402
import omni_shapes as shapes  # noqa: E402

job = json.load(open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8"))
if job["output"] == "live":   # a live model stands whole and closed: the studio layer opens, explodes and builds it
    job.pop("explode", None)
    job["objects"] = [{k: v for k, v in o.items() if k not in ("keys", "spin", "reveal", "light_up")} for o in job["objects"] if o.get("type") not in ("steam", "liquid")]
random.seed(7)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
FPS, SECONDS, FILM = job["fps"], job["seconds"], job["output"] == "film"
LAST = max(1, round(FPS * SECONDS))


def say(kind, *words):
    print("ORION", kind, *words, flush=True)


def ray_card():
    """The kind of graphics card that can trace rays here, switched on for Cycles; '' when there is none."""
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for kind in ("OPTIX", "CUDA", "HIP", "ONEAPI"):
        try:
            prefs.compute_device_type = kind
            prefs.get_devices()
        except TypeError:
            continue
        if any(d.type == kind for d in prefs.devices):
            for d in prefs.devices:
                d.use = d.type == kind
            return kind
    return ""


CARD = ray_card()
TOP = job.get("quality") == "studio"
# measured on an RTX 5050 at draft size: 16 traced samples take .4 s and look like the final film; the quick engine takes 1.1 s and does not
TRACED = TOP or job.get("quality") == "best" or bool(CARD) and job.get("engine") != "quick"


def rgb(value, fallback="#cccccc"):
    text = str(value or fallback).lstrip("#")
    parts = [int(text[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in parts]


def number(value, fallback, low, high):
    return min(high, max(low, float(value))) if isinstance(value, (int, float)) and not isinstance(value, bool) else fallback


def three(value, fallback):
    if isinstance(value, (int, float)):
        return [float(value)] * 3
    return [float(v) for v in value[:3]] if isinstance(value, list) and len(value) >= 3 else list(fallback)


# ---------- materials ----------
KINDS = {"metal": (1, .2), "gold": (1, .18), "glass": (0, .04), "plastic": (0, .32), "glow": (0, .5), "matte": (0, .9), "holo": (1, .15), "skin": (0, .5), "brushed": (1, .32), "frosted": (0, .38), "screen": (0, .06), "paint": (0, .38)}


def material(m, name, size=1.0):
    m = m if isinstance(m, dict) else {"color": m} if isinstance(m, str) and m.startswith("#") else {"kind": m} if m else {}
    if m.get("kind") in looks.LOOKS:
        if looks.LOOKS[m["kind"]][4].get("glass") and not job.get("background") and not TRACED:
            m = {"color": looks.LOOKS[m["kind"]][0], **m, "kind": "glass"}   # the quick engine cannot refract what is not there yet
        else:
            return looks.build(m, name, job, size)
    kind = m.get("kind") if m.get("kind") in KINDS else "plastic"
    metal, rough = KINDS[kind]
    colour = [*rgb(m.get("color"), "#ffc65c" if kind == "gold" else "#d9e4ff" if kind in ("glass", "frosted") else "#05070c" if kind == "screen" else "#c9ced6" if kind == "brushed" else "#cccccc"), 1]
    airy = lambda c: [v + (1 - v) * (.55 if job.get("background") else 0) for v in c[:3]] + [1]   # refracting glass colours light twice, so a full tint turns nearly black
    tint = colour
    if kind == "glass":
        colour = airy(colour)
    made = bpy.data.materials.new(name)
    made.use_nodes = True
    nodes, links = made.node_tree.nodes, made.node_tree.links
    shader = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
    put = lambda slot, value: shader.inputs[slot].__setattr__("default_value", value) if slot in shader.inputs else None
    put("Base Color", colour)
    put("Metallic", number(m.get("metal"), metal, 0, 1))
    put("Roughness", number(m.get("rough"), rough, 0, 1))
    if kind == "glass":
        put("IOR", 1.4)
        if job.get("background"):
            put("Transmission Weight", 1.0)
            made.use_raytrace_refraction = True
        else:   # nothing behind it to refract: clear where it faces the camera, denser at its edges, so the video shows through
            edge, dense = nodes.new("ShaderNodeLayerWeight"), nodes.new("ShaderNodeMapRange")
            edge.inputs["Blend"].default_value = .45
            dense.inputs["To Min"].default_value, dense.inputs["To Max"].default_value = .5 * number(m.get("opacity"), 1.0, 0, 1), .95
            links.new(edge.outputs["Facing"], dense.inputs["Value"])
            links.new(dense.outputs["Result"], shader.inputs["Alpha"])
            made.surface_render_method = "BLENDED"
            made.use_transparency_overlap = False
    if kind == "frosted":   # milky glass: light gets through, shapes behind it blur
        put("IOR", 1.3)
        put("Transmission Weight", number(m.get("clear"), .86, 0, 1))
        put("Subsurface Weight", .08)
        made.use_raytrace_refraction = True
    if m.get("fade") and kind not in ("glass", "frosted"):   # a plain floor melts into the background too, instead of ending in a hard line
        spot, far, soft = nodes.new("ShaderNodeNewGeometry"), nodes.new("ShaderNodeVectorMath"), nodes.new("ShaderNodeMapRange")
        far.operation, soft.interpolation_type, reach = "LENGTH", "SMOOTHERSTEP", number(m["fade"], 6, 1, 60)
        links.new(spot.outputs["Position"], far.inputs[0])
        links.new(far.outputs["Value"], soft.inputs["Value"])
        for slot, value in (("From Min", reach * .35), ("From Max", reach), ("To Min", 1.0), ("To Max", 0.0)):
            soft.inputs[slot].default_value = value
        links.new(soft.outputs["Result"], shader.inputs["Alpha"])
    if kind == "screen":
        put("Coat Weight", 1.0)
        put("Coat Roughness", .03)
    if kind == "paint":   # moulded instrument shell: satin under a thin clear coat
        put("Coat Weight", .35)
        put("Coat Roughness", .22)
    if kind == "brushed":   # fine lines along one direction, as on machined aluminium
        spot, stretch, grain, level = (nodes.new("ShaderNode" + n) for n in ("TexCoord", "Mapping", "TexNoise", "MapRange"))
        stretch.inputs["Scale"].default_value = {"x": (.6, 90, 90), "y": (90, .6, 90)}.get(m.get("lines"), (90, 90, .6))
        grain.inputs["Scale"].default_value, grain.inputs["Detail"].default_value = 3, 3
        wide = number(m.get("rough"), rough, 0, 1)
        level.inputs["To Min"].default_value, level.inputs["To Max"].default_value = wide * .72, min(1, wide * 1.35)
        links.new(spot.outputs["Object"], stretch.inputs[0])
        links.new(stretch.outputs[0], grain.inputs["Vector"])
        links.new(grain.outputs["Fac"], level.inputs["Value"])
        links.new(level.outputs["Result"], shader.inputs["Roughness"])
        bump = nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value, bump.inputs["Distance"].default_value = .05, .01
        links.new(grain.outputs["Fac"], bump.inputs["Height"])
        links.new(bump.outputs[0], shader.inputs["Normal"])
        put("Anisotropic", .55)
    if kind == "plastic":
        put("Coat Weight", .6)
        put("Coat Roughness", .1)
    if kind == "holo":
        put("Thin Film Thickness", 480.0)
        put("Thin Film IOR", 1.7)
    if kind == "skin":
        put("Subsurface Weight", .5)
    glow = number(m.get("glow"), 1.6 if kind == "glow" else 0.0, 0, 200)
    if kind == "glass" and not glow:
        glow = .12 if job.get("background") else .3   # a transparent film has nothing behind the glass to light it
    put("Emission Color", tint)
    put("Emission Strength", glow)
    opacity = number(m.get("opacity"), 1.0, 0, 1)
    if kind == "glass":
        opacity = 1.0   # it is see-through already; blending would switch refraction off
    if opacity < 1:
        put("Alpha", opacity)
        made.surface_render_method = "BLENDED"
    source = None
    if m.get("picture"):
        source = nodes.new("ShaderNodeTexImage")
        source.image = bpy.data.images.load(m["picture"], check_existing=True)
        links.new(source.outputs["Alpha"], shader.inputs["Alpha"])
        put("Emission Strength", glow or .7)
    elif m.get("color2"):   # from color2 at the bottom to color at the top
        where, split, source = nodes.new("ShaderNodeTexCoord"), nodes.new("ShaderNodeSeparateXYZ"), nodes.new("ShaderNodeValToRGB")
        links.new(where.outputs["Generated"], split.inputs[0])
        links.new(split.outputs[{"x": "X", "y": "Y"}.get(m.get("axis"), "Z")], source.inputs[0])
        low = [*rgb(m["color2"]), 1]
        source.color_ramp.elements[0].color = airy(low) if kind == "glass" else low
        source.color_ramp.elements[1].color = colour
    if source:
        links.new(source.outputs["Color"], shader.inputs["Base Color"])
        links.new(source.outputs["Color"], shader.inputs["Emission Color"])
    made.diffuse_color = colour
    return made


# ---------- shapes ----------
def mesh_by(op, **kw):
    getattr(bpy.ops.mesh, op)(**kw)
    return bpy.context.object


def empty(name):
    made = bpy.data.objects.new(name, None)
    bpy.context.collection.objects.link(made)
    return made


def line(points, thick, closed=False, name="line"):
    curve = bpy.data.curves.new(name, "CURVE")
    curve.dimensions, curve.bevel_depth, curve.bevel_resolution, curve.use_fill_caps = "3D", thick, 5, True
    spline = curve.splines.new("NURBS" if len(points) > 3 else "POLY")
    spline.points.add(len(points) - 1)
    for p, co in zip(spline.points, points):
        p.co = (*co, 1)
    spline.use_cyclic_u = closed
    if spline.type == "NURBS":
        spline.order_u, spline.use_endpoint_u = 4, True
    return shapes.add(curve, name)


def stand(made):   # flat things are drawn lying down; turn them to face the front
    made.data.transform(Matrix.Rotation(math.pi / 2, 4, "X"))
    return made


def text(o):
    curve = bpy.data.curves.new("text", "FONT")
    curve.body = str(o.get("text") or "TEXT")[:300]
    curve.align_x, curve.align_y = "CENTER", "CENTER"
    if o.get("font"):
        curve.font = bpy.data.fonts.load(o["font"], check_existing=True)
    curve.size = number(o.get("size"), 1.0, .01, 100)
    curve.extrude = number(o.get("depth"), .2, 0, 20) / 2
    curve.bevel_depth, curve.bevel_resolution, curve.resolution_u = number(o.get("bevel"), .02, 0, 1), 4, 10
    curve.space_character = number(o.get("spacing"), 1.0, .2, 5)
    draft = shapes.add(curve, "draft")
    mesh = bpy.data.meshes.new_from_object(draft.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    bpy.data.objects.remove(draft)
    return stand(shapes.add(mesh, "text"))


def spiral(o, phase=0.0):
    r, tall, turns = number(o.get("radius"), 1.0, .01, 100), number(o.get("height"), 4.0, .01, 200), number(o.get("turns"), 3.0, .1, 60)
    n = max(8, int(turns * 24))
    at = lambda i: (r * math.cos(phase + i / n * turns * math.tau), r * math.sin(phase + i / n * turns * math.tau), tall * (i / n - .5))
    return at, n


def dna(o, name):
    """Two strands with paired rungs. material: strand one, material2: strand two, rungs share both."""
    home, thick = empty(name), number(o.get("thickness"), .1, .005, 5)
    a, b = material(o.get("material") or {"kind": "plastic", "color": "#3aa7ff"}, "strand"), material(o.get("material2") or {"kind": "plastic", "color": "#8b5cff"}, "strand 2")
    (one, n), (two, _) = spiral(o), spiral(o, math.pi)
    parts = []
    for at, look in ((one, a), (two, b)):
        parts.append(line([at(i) for i in range(n + 1)], thick, name="strand"))
        parts[-1].data.materials.append(look)
    balls = {}
    steps = max(2, int(number(o.get("rungs"), max(4, number(o.get("turns"), 3.0, .1, 60) * 9), 2, 300)))
    for k in range(steps):
        i = (k + .5) / steps * n
        p, q = Vector(one(i)), Vector(two(i))
        for start, end, look in ((p, (p + q) / 2, a), (q, (p + q) / 2, b)):
            parts.append(line([start, end], thick * .5, name="rung"))
            parts[-1].data.materials.append(look)
        for spot, look in ((p, a), (q, b)):
            if look not in balls:   # one mesh each, used many times
                balls[look] = mesh_by("primitive_uv_sphere_add", radius=thick * 1.7, segments=20, ring_count=12)
                balls[look].data.materials.append(look)
                balls[look].data.polygons.foreach_set("use_smooth", [True] * len(balls[look].data.polygons))
                ball = balls[look]
            else:
                ball = shapes.add(balls[look].data, "base")
            ball.location = spot
            parts.append(ball)
    for part in parts:
        part.parent = home
    return home, parts


def scatter(o, name):
    """Many small copies floating in a box: particles, bubbles, dust, confetti."""
    home, parts = empty(name), []
    base = shape({"type": o.get("shape") or "sphere", "smooth": o.get("smooth")}, name)[0]
    look = material(o.get("material"), name)
    room, (low, high) = three(o.get("area"), (8, 6, 5)), (o.get("size") if isinstance(o.get("size"), list) and len(o["size"]) == 2 else (.05, .16))
    drift = number(o.get("drift"), .4, 0, 20)
    base.data.materials.clear()
    base.data.materials.append(look)
    for i in range(int(number(o.get("count"), 60, 1, 600))):
        one = base if i == 0 else base.copy()
        if i:
            one.animation_data_clear()   # or every copy would follow the first one's path
            bpy.context.collection.objects.link(one)
        spot = Vector([(random.random() - .5) * v for v in room])
        one.scale, one.parent = [random.uniform(low, high)] * 3, home
        turn = [random.uniform(0, math.tau) for _ in range(3)]
        for share in (0, .5, 1):   # ends where it began, so it loops
            one.location = spot + (Vector([random.uniform(-1, 1) for _ in range(3)]) * drift if share == .5 else Vector())
            one.rotation_euler = [t + share * math.tau * (1 if k == 2 else 0) for k, t in enumerate(turn)]
            one.keyframe_insert("location", frame=1 + share * LAST)
            one.keyframe_insert("rotation_euler", frame=1 + share * LAST)
        parts.append(one)
    return home, parts


SIMPLE = {"cube": ("primitive_cube_add", {"size": 1}), "sphere": ("primitive_uv_sphere_add", {"radius": .5, "segments": 64, "ring_count": 32}),
          "ico": ("primitive_ico_sphere_add", {"radius": .5, "subdivisions": 2}), "cylinder": ("primitive_cylinder_add", {"radius": .5, "depth": 1, "vertices": 64}),
          "cone": ("primitive_cone_add", {"radius1": .5, "depth": 1, "vertices": 64}), "torus": ("primitive_torus_add", {"major_radius": .5, "minor_radius": .16, "major_segments": 64, "minor_segments": 24}),
          "plane": ("primitive_plane_add", {"size": 1}), "floor": ("primitive_plane_add", {"size": 60})}


def shape(o, name):
    """(the object to move, the objects that carry a material)"""
    kind = o.get("type")
    if kind in SIMPLE:
        op, kw = SIMPLE[kind]
        made = mesh_by(op, **kw)
        if kind in ("sphere", "torus") or o.get("smooth") and kind != "cube":
            made.data.polygons.foreach_set("use_smooth", [True] * len(made.data.polygons))
        return made, [made]
    if kind == "text":
        made = text(o)
        return made, [made]
    if kind == "helix":
        at, n = spiral(o)
        made = line([at(i) for i in range(n + 1)], number(o.get("thickness"), .1, .005, 5), name=name)
        return made, [made]
    if kind == "curve":
        points = [three(p, (0, 0, 0)) for p in (o.get("points") or [])[:400]]
        if len(points) < 2:
            raise ValueError("a curve needs at least two points")
        made = line(points, number(o.get("thickness"), .05, .002, 5), o.get("closed") is True, name)
        return made, [made]
    if kind == "panel":
        made = pieces.panel(o, shapes.add)
        return made, [made]
    if kind == "heart":
        made = pieces.heart(shapes.add)
        return made, [made]
    if kind == "cyc":
        made = pieces.cyc(o, shapes.add)
        return made, [made]
    if kind == "group":   # an empty: a hinge, a turntable, a carrier for other objects
        return empty(name), []
    if kind == "dna":
        return dna(o, name)
    if kind == "scatter":
        return scatter(o, name)
    if kind == "pour":
        return physics.pour(o, name, shapes.add, empty, built, say)
    if kind == "steam":
        return (made := physics.steam(o, name, shapes.add, FPS, LAST, rgb)), [made]
    if kind == "liquid":
        import omni_liquid

        made = omni_liquid.stand_in(name, shapes.add)
        made.data.materials.append(omni_liquid.look(o, name, rgb))
        return made, [made]
    if kind in physics.PROFILES or kind == "lathe":
        made = physics.turned(o, shapes.add, name)
        return made, [made]
    if kind == "logo":   # a picture's outline as a solid shape
        shapes.job.update(src=o["src"], depth=number(o.get("depth"), .14, .01, 2), bevel=min(.02, number(o.get("bevel"), .012, 0, .1)))
        made = stand(shapes.extrude()[0])
        return made, [made]
    if kind == "form":   # one layer of a picture, rounded into a solid that keeps the picture's colours
        fine = {"draft": 180, "best": 460, "studio": 560}.get(job.get("quality"), 320)
        made = forms.form(o["maps"], shapes.add, number(o.get("depth"), .28, .02, 3), number(o.get("back"), .45, 0, 1), 130 if job["output"] == "live" else fine, name)
        m = o.get("material")
        m = m if isinstance(m, dict) else {"kind": m} if isinstance(m, str) and not m.startswith("#") else {}
        kept = m.get("kind") if m.get("kind") in looks.LOOKS else {"metal": "steel", "gold": "satin_gold", "glass": "lacquer", "holo": "iridescent", "matte": "clay"}.get(m.get("kind"), "enamel")
        o["material"] = {**m, "kind": kept, "maps": o["maps"]}
        return made, [made]
    if kind == "picture":
        made = stand(mesh_by("primitive_plane_add", size=1))
        image = bpy.data.images.load(o["src"], check_existing=True)
        w, h = image.size
        made.data.transform(Matrix.Diagonal((w / max(w, h), 1, h / max(w, h), 1)))
        o["material"] = {"kind": "matte", **(o["material"] if isinstance(o.get("material"), dict) else {}), "picture": o["src"]}
        return made, [made]
    if kind == "file":
        shapes.job.update(src=o["src"])
        before = set(bpy.data.objects)
        meshes = shapes.bring_in()
        home, fresh = empty(name), [x for x in bpy.data.objects if x not in before]
        bpy.context.view_layer.update()
        points = [m.matrix_world @ Vector(c) for m in meshes if m in fresh for c in m.bound_box]
        low, high = Vector([min(p[i] for p in points) for i in range(3)]), Vector([max(p[i] for p in points) for i in range(3)])
        size = max(high - low) or 1
        for top in [x for x in fresh if x is not home and x.parent is None]:
            top.matrix_world = Matrix.Scale(1 / size, 4) @ Matrix.Translation(-(low + high) / 2) @ top.matrix_world
            top.parent = home
        return home, [m for m in meshes if m in fresh] if o.get("material") else []
    raise ValueError(f"unknown object type '{kind}'")


# ---------- movement ----------
def ease(kind):
    bpy.context.preferences.edit.keyframe_new_interpolation_type = {"linear": "LINEAR", "bounce": "BOUNCE", "back": "BACK", "elastic": "ELASTIC", "step": "CONSTANT", "expo": "EXPO", "quint": "QUINT", "cubic": "CUBIC", "circ": "CIRC", "sine": "SINE"}.get(kind, "BEZIER")


def keys(target, path, items, turn=lambda v: v):
    for item in (items or [])[:300]:
        if isinstance(item, list) and len(item) >= 2:
            setattr(target, path, turn(item[1]))
            target.keyframe_insert(path, frame=1 + number(item[0], 0, 0, 3600) * FPS)


DEG = lambda v: [math.radians(x) for x in three(v, (0, 0, 0))]


def move(made, parts, o):
    made.location, made.rotation_euler, made.scale = three(o.get("at"), (0, 0, 0)), DEG(o.get("turn")), three(o.get("scale"), (1, 1, 1))
    k = o.get("keys") if isinstance(o.get("keys"), dict) else {}
    ease(o.get("ease"))
    keys(made, "location", k.get("at"), lambda v: three(v, (0, 0, 0)))
    keys(made, "rotation_euler", k.get("turn"), DEG)
    keys(made, "scale", k.get("scale"), lambda v: three(v, (1, 1, 1)))
    for part in parts:
        if part.type == "CURVE" and k.get("grow"):
            keys(part.data, "bevel_factor_end", k["grow"], lambda v: number(v, 1, 0, 1))
        for slot in {s.material for s in part.material_slots if s.material} if k.get("glow") else ():
            shader = next(n for n in slot.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
            keys(shader.inputs["Emission Strength"], "default_value", k["glow"], lambda v: number(v, 0, 0, 200))
    if o.get("spin"):   # degrees a second around each axis
        ease("linear")
        first = list(made.rotation_euler)
        for frame in (1, 1 + LAST):
            made.rotation_euler = [a + math.radians(b) * (frame - 1) / FPS for a, b in zip(first, three(o["spin"], (0, 0, 0)) if isinstance(o["spin"], list) else (0, 0, float(o["spin"])))]
            made.keyframe_insert("rotation_euler", frame=frame)
    ease("")


def shapeup(parts, o, built):
    for part in parts:
        if part.type != "MESH":
            continue
        if o.get("cut") and built.get(o["cut"]):
            tool = built[o["cut"]][1][0]
            m = part.modifiers.new("cut", "BOOLEAN")
            m.object, m.operation = tool, "DIFFERENCE"
            tool.hide_render = True
        if o.get("bevel") and o.get("type") not in ("text", "logo"):
            m = part.modifiers.new("bevel", "BEVEL")
            m.width, m.segments = number(o["bevel"], .05, 0, 5), 5
            part.data.polygons.foreach_set("use_smooth", [True] * len(part.data.polygons))
        if o.get("lumpy"):
            m = part.modifiers.new("detail", "SUBSURF")
            m.levels = m.render_levels = 2
            noise = bpy.data.textures.new("lumps", "CLOUDS")
            noise.noise_scale = .35
            m = part.modifiers.new("lumpy", "DISPLACE")
            m.texture, m.strength = noise, number(o["lumpy"], .2, -5, 5)
            part.data.polygons.foreach_set("use_smooth", [True] * len(part.data.polygons))
        elif o.get("smooth") and o.get("type") in ("cube", "ico", "cone"):
            m = part.modifiers.new("smooth", "SUBSURF")
            m.levels = m.render_levels = 3
            part.data.polygons.foreach_set("use_smooth", [True] * len(part.data.polygons))
        if o.get("twist"):
            m = part.modifiers.new("twist", "SIMPLE_DEFORM")
            m.deform_method, m.deform_axis, m.angle = "TWIST", "Z", math.radians(number(o["twist"], 0, -3600, 3600))
        if o.get("wire"):
            part.modifiers.new("wire", "WIREFRAME").thickness = number(o["wire"], .02, .001, 2)


def family(top):
    return [top, *top.children_recursive]


def repeat(made, parts, o, name):
    """copies: {"count","offset","turn"} in a row, or {"count","ring": radius} around a circle"""
    c = o.get("copies")
    if not isinstance(c, dict):
        return made, parts
    home, count = empty(name), int(number(c.get("count"), 3, 1, 200))
    grid = [int(number(v, 1, 1, 60)) for v in c["grid"][:3]] if isinstance(c.get("grid"), list) else None
    if grid:   # {"grid": [across, back, up], "offset": [x, y, z]}
        grid += [1] * (3 - len(grid))
        count = min(1200, grid[0] * grid[1] * grid[2])
    everything = []
    bpy.context.view_layer.update()
    corners = [x.matrix_world @ Vector(p) for x in parts for p in x.bound_box]
    if corners and not c.get("ring"):   # say it when copies run into each other: in the picture they look like one block
        factor = three(o.get("scale"), (1, 1, 1))
        size = [(max(p[i] for p in corners) - min(p[i] for p in corners)) * factor[i] for i in range(3)]
        step = three(c.get("offset"), (.2, .2, .2) if grid else (1.5, 0, 0))
        hit = [i for i in range(3) if grid[i] > 1 and size[i] > abs(step[i]) + 1e-3] if grid else [i for i in range(3) if size[i] > abs(step[i]) + 1e-3] if count > 1 and all(size[i] > abs(step[i]) + 1e-3 for i in range(3)) and not c.get("turn") else []
        if hit:
            i = max(hit, key=lambda i: size[i] - abs(step[i]))
            say("note", f"The copies of {name} overlap: each is {size[i]:.2f} along {'xyz'[i]}, but the step is {abs(step[i]):.2f}. Make the offset larger than the size, or the size smaller.")
    made.scale, o["scale"] = three(o.get("scale"), (1, 1, 1)), 1   # each copy is that size; the spacing stays as written
    for i in range(count):
        spot = empty(f"{name} {i + 1}")
        spot.parent = home
        if grid:
            cell = (i % grid[0], i // grid[0] % grid[1], i // (grid[0] * grid[1]))
            spot.location = [(cell[k] - (grid[k] - 1) / 2) * v for k, v in enumerate(three(c.get("offset"), (.2, .2, .2)))]
        elif c.get("ring"):
            angle = i / count * math.tau
            spot.location = (math.cos(angle) * float(c["ring"]), math.sin(angle) * float(c["ring"]), 0)
            spot.rotation_euler = (0, 0, angle)
        else:
            spot.location = [(i - (count - 1) / 2) * v for v in three(c.get("offset"), (1.5, 0, 0))]
            spot.rotation_euler = [i * v for v in DEG(c.get("turn"))]
        table = {}
        for x in family(made):
            table[x] = x if i == 0 else x.copy()
            if i:
                bpy.context.collection.objects.link(table[x])
            if x in parts:
                everything.append(table[x])
        for x, y in table.items():
            y.parent = table.get(x.parent, spot if x is made else x.parent)
    return home, everything


# ---------- the scene ----------
built, order = {}, []
for i, o in enumerate(job["objects"]):
    name = str(o.get("id") or f"object-{i + 1}")
    try:
        made, parts = shape(o, name)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:   # the agent can only mend what it can find
        raise ValueError(f"object {o.get('id') or name} (type {o.get('type')}): {exc}") from exc
    if o.get("type") not in ("dna", "scatter", "steam") and (o.get("material") or o.get("type") not in ("logo", "liquid")) and not (o.get("type") == "file" and not o.get("material")):
        if o.get("type") == "floor" and job.get("background"):
            m = o.get("material")
            o["material"] = {"fade": 9, **(m if isinstance(m, dict) else {"color": m} if isinstance(m, str) and m.startswith("#") else {"kind": m} if m else {})}
        if o.get("type") == "floor" and (o["material"].get("kind") if isinstance(o.get("material"), dict) else o.get("material")) == "wood":
            o["material"] = {**(o["material"] if isinstance(o["material"], dict) else {"kind": "wood"}), "lies": True}
        look = material(o.get("material"), name, max(abs(v) for v in three(o.get("scale"), (1, 1, 1))) or 1)
        for part in parts:
            part.data.materials.clear()
            part.data.materials.append(look)
    shapeup(parts, o, built)
    if o.get("type") in ("form", "logo") and job["output"] != "live":
        ease(o.get("ease"))
        forms.bends(made, o, keys, number)
        ease("")
    many, everything = repeat(made, parts, o, name)
    move(many, everything, o)
    many.name = name
    built[name] = (many, everything)
    order.append((name, o, [*family(many), *(everything if o.get("type") == "pour" else ())]))
for name, o, _ in order:
    if o.get("parent") in built and o["parent"] != name:
        built[name][0].parent = built[o["parent"]][0]
bpy.context.view_layer.update()


# ---------- physics: run once, then plain keys ----------
ran = physics.simulate(job, order, built, FPS, LAST, say, pieces.curves, shapes.add)
if ran and job["output"] != "film":   # one picture shows how it all came to rest
    scene.frame_set(LAST)
if ran:
    say("physics", json.dumps(ran))


# ---------- exploded views, reveals and waves of light ----------
def smooth_out(target):   # those curves start gently unless told otherwise; designers want them to land gently
    for curve in pieces.curves(target):
        for key in curve.keyframe_points:
            if key.interpolation in ("EXPO", "QUINT", "CUBIC", "CIRC", "SINE"):
                key.easing = "EASE_OUT"


for name, o, group in order:
    if physics.kind_of(o) == "fall":
        continue
    if o.get("ease") in ("expo", "quint", "cubic", "circ", "sine"):
        for x in group:
            smooth_out(x)

if isinstance(job.get("explode"), dict):   # every object with its own "explode": [x, y, z] moves apart and back together
    ease("quint" if not job["explode"].get("ease") else job["explode"]["ease"])
    loose = [(name, o) for name, o, _ in order if o.get("explode")]
    for i, (name, o) in enumerate(loose):
        part = built[name][0]
        home, way = part.location.copy(), Vector(three(o["explode"], (0, 0, 0)))
        wait = number(job["explode"].get("stagger"), .05, 0, 2) * (len(loose) - 1 - i if job["explode"].get("last_first") else i)
        for t, amount in (job["explode"].get("keys") or [[0, 1], [1.2, 0]])[:40]:
            part.location = home + way * number(amount, 0, -10, 10)
            part.keyframe_insert("location", frame=1 + (number(t, 0, 0, 3600) + wait) * FPS)
        smooth_out(part)
    ease("")


def bounds(things):
    graph = bpy.context.evaluated_depsgraph_get()
    spots = [x.evaluated_get(graph).matrix_world @ Vector(c) for x in things for c in x.bound_box]
    return Vector([min(p[i] for p in spots) for i in range(3)]) - Vector((.01,) * 3), Vector([max(p[i] for p in spots) for i in range(3)]) + Vector((.01,) * 3)


def solid(names):
    return [x for name, o, group in order if name in names and o.get("type") not in ("floor", "cyc", "scatter", "steam") for x in group if x.type in ("MESH", "CURVE") and not x.hide_render]


def below(name):   # an object and everything carried by it
    found, more = {name}, True
    while more:
        extra = {n for n, o, _ in order if o.get("parent") in found} - found
        more = bool(extra)
        found |= extra
    return found


def surfaces(things):
    return {s.material for x in things for s in x.material_slots if s.material}


extra_objects = []
if job["output"] != "live":
    plans = [({n for n, o, _ in order}, job["reveal"])] if isinstance(job.get("reveal"), dict) else []
    plans += [(below(name), o["reveal"]) for name, o, _ in order if isinstance(o.get("reveal"), dict)]
    waves = [(below(name), o["light_up"]) for name, o, _ in order if isinstance(o.get("light_up"), dict)]
    for n, (names, how) in enumerate(plans[:20]):
        things, how = solid(names), {**how, "type": how.get("type") if how.get("type") in ("dissolve", "scan", "blocks", "voxels") else "dissolve"}
        if not things:
            continue
        first, last = number(how.get("from"), 0, -10, 3600), number(how.get("to"), 1.4, 0, 3600)
        scene.frame_set(int(1 + (first if how.get("out") else last) * FPS))   # measured where it stands when it is whole
        low, high = bounds(things)
        plain = {}
        wait = 0.0
        if how["type"] == "voxels":
            def plain_copy(look):
                if look not in plain:
                    plain[look] = look.copy()
                return plain[look]
            holder = built[how["with"]][0] if how.get("with") in built else None
            carrier = empty("voxels")
            before = set(bpy.data.objects)
            total, how["size"], fly = pieces.voxels(things, how, low, high, FPS, carrier, plain_copy)
            extra_objects += [x for x in bpy.data.objects if x not in before]
            if holder:
                carrier.parent, carrier.matrix_parent_inverse = holder, holder.matrix_world.inverted()
            wait = fly + .08
        span = [(first + wait, -.05), (last + (.2 if wait else 0), 1.05)]
        if how.get("out"):
            span = [(first, 1.05), (last - wait, -.05)]
        now = pieces.clock(f"reveal {n}", span, FPS, "linear" if wait else "sine")
        for look in surfaces(things):
            pieces.mask(look, now, low, high, how, rgb)
    for n, (names, how) in enumerate(waves[:20]):
        things = solid(names)
        if not things:
            continue
        first, last = number(how.get("from"), 0, -10, 3600), number(how.get("to"), 1.4, 0, 3600)
        scene.frame_set(int(1 + last * FPS))
        low, high = bounds(things)
        now = pieces.clock(f"light {n}", [(first, -.05), (last, 1.2)], FPS)
        for look in surfaces(things):
            pieces.light_up(look, now, low, high, how, rgb)
    scene.frame_set(1)

if job["output"] == "live":
    shapes.job.update(out=job["out"], name=job["file"], budget=int(number(job.get("detail"), 26000, 2000, 120000)))
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=job["blend"])   # the editable scene, before it is flattened for the studio
    graph, flat = bpy.context.evaluated_depsgraph_get(), []
    parents = {name: o.get("parent") for name, o, _ in order}
    detail = {name: o for name, o, _ in order}
    for own, o, group in order:
        if o.get("type") in ("floor", "cyc"):
            continue
        way, hinge, at = Vector(), None, own
        while at in detail:   # it moves with everything that carries it
            way += Vector(three(detail[at].get("explode"), (0, 0, 0)))
            if detail[at].get("opens") and not hinge:
                hinge = [*built[at][0].matrix_world.translation, *DEG(detail[at]["opens"])]
            at = parents.get(at)
        for x in group:
            if x.type in ("MESH", "CURVE") and not x.hide_render:
                flat.append((bpy.data.meshes.new_from_object(x.evaluated_get(graph)), x.matrix_world.copy(), own, way, hinge))
    meshes = []
    for mesh, place, own, way, hinge in flat:
        meshes.append(shapes.add(mesh))
        meshes[-1]["part"] = own
        if way.length:
            meshes[-1]["way"] = list(way)
        if hinge:
            meshes[-1]["hinge"] = hinge
        meshes[-1].matrix_world = place
    bpy.context.view_layer.update()
    shapes.write(meshes, True)
    sys.exit(0)

width, height = job["size"]
cam = job.get("camera") if isinstance(job.get("camera"), dict) else {}
scene.render.fps, scene.frame_start, scene.frame_end = FPS, 1, LAST
target = empty("look at")
if ran:   # framed for where things end up, not for where they are dropped from
    scene.frame_set(LAST)
graph = bpy.context.evaluated_depsgraph_get()
points = [x.evaluated_get(graph).matrix_world @ Vector(c) for _, o, group in order if o.get("type") not in ("floor", "cyc", "scatter", "steam", "liquid") for x in group if x.type in ("MESH", "CURVE") for c in x.bound_box]
middle = Vector([(min(p[i] for p in points) + max(p[i] for p in points)) / 2 for i in range(3)]) if points else Vector()
target.location = three(cam.get("look"), middle)
if ran and FILM:
    scene.frame_set(1)
data = bpy.data.cameras.new("camera")
data.lens, data.sensor_fit = number(cam.get("lens"), 50, 8, 400), "VERTICAL" if height > width else "HORIZONTAL"
camera = shapes.add(data, "camera")
if cam.get("at"):
    camera.location = three(cam["at"], (0, -9, 1))
else:   # far enough back to see everything
    half = data.sensor_height / 2 / data.lens if height > width else data.sensor_width / 2 / data.lens
    tall = half if height > width else half * height / width
    wide = tall * width / height
    far = max((max(abs(p.x - middle.x) / wide, abs(p.z - middle.z) / tall) + abs(p.y - middle.y) for p in points), default=8) * 1.25
    camera.location = middle + Vector((0, -far, far * .06))
follow = camera.constraints.new("TRACK_TO")
follow.target, follow.track_axis, follow.up_axis = target, "TRACK_NEGATIVE_Z", "UP_Y"
moves = cam.get("keys") if isinstance(cam.get("keys"), dict) else {}
ease(cam.get("ease"))
keys(camera, "location", moves.get("at"), lambda v: three(v, (0, -9, 1)))
keys(target, "location", moves.get("look"), lambda v: three(v, (0, 0, 0)))
keys(data, "lens", moves.get("lens"), lambda v: number(v, 50, 8, 400))
if cam.get("orbit"):   # degrees around the subject over the whole film
    pivot = empty("orbit")
    pivot.location = target.location
    bpy.context.view_layer.update()
    camera.parent, camera.matrix_parent_inverse = pivot, pivot.matrix_world.inverted()
    half = math.radians(number(cam["orbit"], 40, -3600, 3600)) / 2
    for frame, angle in ((1, -half), (1 + LAST, half)):
        pivot.rotation_euler = (0, 0, angle)
        pivot.keyframe_insert("rotation_euler", frame=frame)
if cam.get("blur_background"):
    data.dof.use_dof, data.dof.focus_object, data.dof.aperture_fstop = True, target, number(cam["blur_background"], 2.0, .1, 64)
scene.camera = camera
ease("")
if points and not cam.get("at"):
    from bpy_extras.object_utils import world_to_camera_view

    scene.render.resolution_x, scene.render.resolution_y = width, height
    bpy.context.view_layer.update()
    seen = [world_to_camera_view(scene, camera, p) for p in points]
    across, up = (min(1.0, max(p[i] for p in seen)) - max(0.0, min(p[i] for p in seen)) for i in (0, 1))
    if max(across, up) > 0 and min(across, up) < .34:
        small = "height" if up < across else "width"
        say("note", f"The subject fills {across:.0%} of the frame's width and {up:.0%} of its height. Use the empty {small}: stack or turn the objects, come closer with camera.at, or put words there.")

palette = [c for c in job.get("palette") or [] if isinstance(c, str)] or ["#ffffff", "#8fb4ff", "#c08bff"]
SETS = {"studio": [((-4, -5, 6), 900, "#ffffff", 4), ((6, -4, 2), 350, "#dfe8ff", 5), ((1, 6, 5), 700, "#ffffff", 3)],
        "neon": [((-5, -3, 2), 900, palette[0], 3), ((5, -3, 1), 900, palette[-1], 3), ((0, 6, 6), 900, palette[len(palette) // 2], 4)],
        "soft": [((0, -6, 7), 900, "#ffffff", 9), ((0, 5, 6), 300, "#ffffff", 8)],
        "dramatic": [((-6, 1, 5), 1600, "#ffffff", 1.5), ((6, 5, 2), 350, palette[-1], 2)]}
hall = looks.sets(palette)
light_set = job.get("lights") if isinstance(job.get("lights"), str) else ""
SETS.update({name: listed for name, (listed, _, _) in hall.items()})
lights = job.get("lights")
if not isinstance(lights, list):
    lights = [{"at": list(at), "power": power, "color": colour, "size": size} for at, power, colour, size in SETS.get(lights, SETS["studio"])]
reach = max(1.0, (camera.matrix_world.translation - target.location).length / 9) if not isinstance(job.get("lights"), list) else 1
for i, item in enumerate(x for x in lights[:12] if isinstance(x, dict)):
    kind = str(item.get("type") or "area").upper()
    lamp = bpy.data.lights.new(f"light {i + 1}", kind if kind in ("AREA", "POINT", "SUN", "SPOT") else "AREA")
    lamp.energy = number(item.get("power"), 800, 0, 1e6) * reach ** 2
    lamp.color = rgb(item.get("color"), "#ffffff")
    if light_set in hall:
        lamp.energy *= .55
    if lamp.type == "AREA":
        if isinstance(item.get("size"), list) and len(item["size"]) == 2:   # a long strip light gives metal its clean bright edge
            lamp.shape = "RECTANGLE"
            lamp.size, lamp.size_y = (number(v, 3, .01, 100) * reach for v in item["size"])
        else:
            lamp.size = number(item.get("size"), 3, .01, 100) * reach
    held = shapes.add(lamp, f"light {i + 1}")
    held.visible_camera = False
    held.location = Vector(three(item.get("at"), (0, -4, 5))) * reach + (target.location if reach > 1 else Vector())
    aim = held.constraints.new("TRACK_TO")
    aim.target, aim.track_axis, aim.up_axis = target, "TRACK_NEGATIVE_Z", "UP_Y"
    more = item.get("keys") if isinstance(item.get("keys"), dict) else {}
    keys(held, "location", more.get("at"), lambda v: three(v, (0, -4, 5)))
    keys(lamp, "energy", more.get("power"), lambda v: number(v, 0, 0, 1e6))

world = bpy.data.worlds.new("world")
scene.world = world
world.use_nodes = True
nodes, links = world.node_tree.nodes, world.node_tree.links
back = next(n for n in nodes if n.type == "BACKGROUND")
sky, where, split = nodes.new("ShaderNodeValToRGB"), nodes.new("ShaderNodeTexCoord"), nodes.new("ShaderNodeSeparateXYZ")
near, far_ = rgb(job.get("background"), "#1a2238"), rgb(palette[0])
if not job.get("background") and '"glass"' in json.dumps(job["objects"]):   # clear glass in a dark room looks black
    near, far_ = [.12 + v * .3 for v in far_], [.3 + v * .5 for v in far_]
if job.get("ambient"):   # the colour of the room itself; near white keeps a white product white
    far_ = rgb(job["ambient"])
    near = [v * .55 for v in far_]
sky.color_ramp.elements[0].color, sky.color_ramp.elements[1].color = [*near, 1], [*(c * .8 for c in far_), 1]
# metal and glass need something to reflect
links.new(where.outputs["Generated"], split.inputs[0])
height_ = nodes.new("ShaderNodeMath")   # a direction's height runs from -1 to 1: brightest from slightly above eye level up
height_.operation, height_.inputs[1].default_value, height_.inputs[2].default_value = "MULTIPLY_ADD", .7, .55
links.new(split.outputs["Z"], height_.inputs[0])
links.new(height_.outputs[0], sky.inputs[0])
links.new(sky.outputs["Color"], back.inputs[0])
back.inputs[1].default_value = number(job.get("ambient_power"), .9, 0, 20)
place = job.get("room") or (hall[light_set][1] if light_set in hall else "")
if place:   # a real place in the reflections
    looks.room(nodes, links, back, place, number(job.get("ambient_power"), hall[light_set][2] if light_set in hall else .5, 0, 20), number(job.get("room_turn"), 0, -360, 360))
if job.get("background"):   # but the camera itself sees one plain colour, so it matches the brand exactly
    plain, ray, mix = nodes.new("ShaderNodeBackground"), nodes.new("ShaderNodeLightPath"), nodes.new("ShaderNodeMixShader")
    plain.inputs[0].default_value = [*rgb(job["background"]), 1]
    links.new(ray.outputs["Is Camera Ray"], mix.inputs[0])
    links.new(back.outputs[0], mix.inputs[1])
    links.new(plain.outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], next(n for n in nodes if n.type == "OUTPUT_WORLD").inputs[0])

render = scene.render
render.resolution_x, render.resolution_y, render.film_transparent = width, height, not job.get("background")
render.image_settings.file_format, render.image_settings.color_mode = "PNG", "RGBA"
render.use_persistent_data = True
render.use_motion_blur = job.get("motion_blur") is True and FILM
if render.use_motion_blur:   # blur shows that something moves; longer than the thing itself it hides what it is
    moving = [x for _, o, group in order if o.get("type") not in ("floor", "cyc", "steam", "liquid", "text") for x in group if x.type in ("MESH", "CURVE")][:400]
    sizes = {x.name: max(x.matrix_world.to_scale()) * max(x.bound_box[6][i] - x.bound_box[0][i] for i in range(3)) for x in moving}
    hurry, was, now_at = [], {}, scene.frame_current
    for f in range(1, LAST + 1, max(1, LAST // 30)):
        for part in (f, f + 1):
            scene.frame_set(part)
            here = {x.name: x.matrix_world.translation.copy() for x in moving if not x.hide_render}
            if part == f + 1:
                hurry += [(here[n] - was[n]).length / max(sizes[n], 1e-3) for n in here if n in was and sizes[n] > 0 and (here[n] - was[n]).length > .03 * sizes[n]]
            was = here
    scene.frame_set(now_at)
    fast = sorted(hurry)[int(len(hurry) * .8)] if hurry else 0
    render.motion_blur_shutter = number(job.get("shutter"), max(.04, min(.5, .3 / fast)) if fast else .5, .01, 2)
top = TOP
scene.view_settings.view_transform = "AgX" if job.get("filmic") else "Khronos PBR Neutral" if top and job.get("filmic") is None else "Standard"   # neutral keeps brand colours true; AgX looks like film
if scene.view_settings.view_transform == "AgX" and top:
    scene.view_settings.look = "AgX - Medium High Contrast"
scene.view_settings.exposure = number(job.get("exposure"), 0, -5, 5)
if job.get("background"):
    plain.inputs[0].default_value = [*looks.true_colour(scene, job["background"]), 1]
if number(job.get("haze"), 0, 0, 1) and job.get("background"):
    looks.haze(number(job["haze"], 0, 0, 1), target.location, (camera.matrix_world.translation - target.location).length)
if number(job.get("bloom"), .25 if top else 0, 0, 1):
    looks.finish(scene, number(job.get("bloom"), .25, 0, 1))
if TRACED:   # real rays: true reflections, soft shadows and light that bounces, at every quality
    render.engine, scene.cycles.device = "CYCLES", "GPU" if CARD else "CPU"
    big = max(width, height) > 2400   # four times the pixels hide noise: a third of the samples gives no more flicker than full HD
    samples, loose = {"studio": (36, .035) if big else (96, .02), "best": (24, .05) if big else (48, .03), "good": (32, .04)}.get(job.get("quality"), (16, .08))
    scene.cycles.samples, scene.cycles.use_denoising = int(number(job.get("samples"), samples, 8, 1024)), True
    scene.cycles.use_adaptive_sampling, scene.cycles.adaptive_threshold = True, loose
    scene.cycles.max_bounces, scene.cycles.transmission_bounces, scene.cycles.transparent_max_bounces = 16 if top else 10, 12 if top else 8, 24
    scene.cycles.film_transparent_glass = True   # clear glass stays clear on a transparent layer
    scene.cycles.sample_clamp_indirect, scene.cycles.blur_glossy = 6, .6   # no white specks
    scene.cycles.denoising_use_gpu = True
    if hasattr(scene.cycles, "volume_biased"):   # steam and haze: a third less time, no difference to see
        scene.cycles.volume_biased, scene.cycles.volume_step_rate = True, 1 if top else 4
else:
    render.engine = "BLENDER_EEVEE"
    scene.eevee.taa_render_samples = 12 if job.get("quality") == "draft" else 32
    scene.eevee.use_raytracing = True
quick = scene.eevee.taa_render_samples
render.image_settings.compression = 0 if FILM else 15   # the frames are joined and thrown away

bpy.ops.file.pack_all()
bpy.ops.wm.save_as_mainfile(filepath=job["blend"])

if FILM and not cam.get("exact"):   # what the film is about has to be in the picture: measured, because not every model can see
    from bpy_extras.object_utils import world_to_camera_view

    scene.render.resolution_x, scene.render.resolution_y = width, height
    watched = {name: (o, [x for x in group if x.type in ("MESH", "CURVE", "FONT")]) for name, o, group in order if o.get("type") in ("text", "cup", "bowl", "plate", "vase") and not o.get("exact")}
    inside = {name: [] for name in watched}
    for part in (.05, .25, .45, .65, .85, .98):
        scene.frame_set(max(1, round(LAST * part)))
        bpy.context.view_layer.update()
        graph = bpy.context.evaluated_depsgraph_get()
        for name, (o, group) in watched.items():
            if spots := [x.evaluated_get(graph).matrix_world @ Vector(c) for x in group for c in x.evaluated_get(graph).bound_box]:
                seen = [world_to_camera_view(scene, camera, p) for p in spots]
                inside[name].append(sum(-.02 <= p[0] <= 1.02 and -.02 <= p[1] <= 1.02 and p[2] > 0 for p in seen) / len(seen))
    for name, found in inside.items():
        if watched[name][0]["type"] == "text" and found and max(found) < 1:
            say("fault", f"the words of {name} are never whole in the picture. Move them or the camera, or make them a text layer with studio_act.")
        elif watched[name][0]["type"] != "text" and found and sorted(found)[len(found) // 2] < .6:
            say("fault", f"{name} is mostly outside the picture. Point camera.look at it and go farther away.")
if isinstance(job.get("only"), list):   # a few chosen moments at full quality, to judge a film before rendering it
    took = []
    for t in job["only"][:24]:
        began = time.time()
        scene.frame_set(int(1 + number(t, 0, 0, 3600) * FPS))
        render.filepath = f"{job['work']}/at-{number(t, 0, 0, 3600):06.2f}.png"
        bpy.ops.render.render(write_still=True)
        took.append(time.time() - began)
        say("step", render.filepath, f"A look at {t}s")
    say("speed", f"{min(took):.2f}")   # the first one also loads the scene
    sys.exit(0)

# ---------- show each object as it is added, then the real thing ----------
engine = render.engine
render.engine, render.resolution_percentage, scene.eevee.taa_render_samples = "BLENDER_EEVEE", 40, 6
scene.frame_set(max(1, round(LAST * .45)))
hidden = {x: x.hide_render for _, _, group in order for x in group}
if len(order) > 1 and job.get("show_building", True):   # the parts arriving one by one, worth seeing once
    for x in hidden:
        x.hide_render = True
    every = max(1, math.ceil(len(order) / 12))
    for i, (name, o, group) in enumerate(order):
        for x in group:
            x.hide_render = hidden[x]
        if i % every == 0 or i == len(order) - 1:
            render.filepath = f"{job['work']}/step-{i:03d}.png"
            bpy.ops.render.render(write_still=True)
            say("step", render.filepath, f"Added {name} ({o.get('type')})")
render.engine, render.resolution_percentage, scene.eevee.taa_render_samples = engine, 100, quick
if FILM:
    render.filepath = f"{job['work']}/f-####"
    bpy.app.handlers.render_write.append(lambda s, *_: say("frame", s.frame_current, s.render.frame_path(frame=s.frame_current)))
    bpy.ops.render.render(animation=True)
else:
    if ran:
        scene.frame_set(LAST)
    render.filepath = job["out"]
    bpy.ops.render.render(write_still=True)
say("done")
