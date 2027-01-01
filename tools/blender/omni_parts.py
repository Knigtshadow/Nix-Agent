"""Runs inside Blender: the parts real products are made of, and the ways a professional film reveals them.

panel   a rounded outline with holes, given a thickness: shells, lids, screens, trims, windows
cyc     a photo studio's curved backdrop
reveal  dissolve, scan, blocks (shader masks) and voxels (cubes fly in and become the object)
"""
import math
import random

import bmesh
import bpy
from mathutils import Matrix, Vector
from mathutils.noise import noise

FACING = {"top": Matrix.Identity(4), "front": Matrix.Rotation(math.pi / 2, 4, "X"),
          "side": Matrix.Rotation(math.pi / 2, 4, "Z") @ Matrix.Rotation(math.pi / 2, 4, "X")}


def plain(where, key, usual):
    """The number under this key. Models also write "soft" or "0.1": a word gives the usual value and a note, never a failed scene."""
    value = where.get(key, usual)
    try:
        return float(value)
    except (TypeError, ValueError):
        if value is not None:
            print(f"ORION note {key} must be a number, not {str(value)[:40]!r}; {usual} was used", flush=True)
        return float(usual)


def rounded(points, corner):
    """The outline with every corner replaced by an arc. corner: one radius, or one for each point."""
    made, n = [], len(points)
    for i, here in enumerate(points):
        here, before, after = Vector(here), Vector(points[i - 1]), Vector(points[(i + 1) % n])
        radius = corner[i % len(corner)] if isinstance(corner, list) and corner else corner or 0
        a, b = (before - here), (after - here)
        room = min(a.length, b.length) / 2
        a.normalize()
        b.normalize()
        half = a.angle(b, math.pi) / 2
        cut = min(room, radius / max(math.tan(half), 1e-4)) if radius > 0 else 0
        if cut < 1e-4 or half > math.pi / 2 - .01:
            made.append(here)
            continue
        radius = cut * math.tan(half)
        middle = here + (a + b).normalized() * radius / math.sin(half)
        start, end = here + a * cut - middle, here + b * cut - middle
        sweep = start.angle_signed(end)
        steps = max(4, int(abs(sweep) / math.pi * 32))
        for k in range(steps + 1):
            turn = -sweep * k / steps
            made.append(middle + Vector((start.x * math.cos(turn) - start.y * math.sin(turn), start.x * math.sin(turn) + start.y * math.cos(turn))))
    return made


def outline(o):
    if isinstance(o.get("outline"), list) and len(o["outline"]) >= 3:
        points = [(float(p[0]), float(p[1])) for p in o["outline"][:200]]
    else:
        w, h = [float(v) for v in (o.get("size") or [1, 1])[:2]]
        points = [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]
    x, y = (o.get("at") if o.get("hole") else None) or (0, 0)
    return [p + Vector((x, y)) for p in rounded(points, o.get("corner"))]


def panel(o, add):
    curve = bpy.data.curves.new("panel", "CURVE")
    edge = max(0.0, plain(o, "edge", .02))
    thick = max(.002, plain(o, "depth", .1))
    edge = min(edge, thick / 2 - 1e-4)
    curve.dimensions, curve.fill_mode = "2D", "BOTH"
    curve.extrude, curve.bevel_depth, curve.bevel_resolution, curve.offset = thick / 2 - edge, edge, 4, -edge
    for ring in [outline(o), *(outline({**h, "hole": True}) for h in (o.get("holes") or [])[:40])]:
        spline = curve.splines.new("POLY")
        spline.points.add(len(ring) - 1)
        for p, co in zip(spline.points, ring):
            p.co = (co.x, co.y, 0, 1)
        spline.use_cyclic_u = True
    draft = add(curve, "draft")
    mesh = bpy.data.meshes.new_from_object(draft.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    bpy.data.objects.remove(draft)
    taper = o.get("taper")   # how much narrower the far face is than the near one, e.g. 0.96 or [0.96, 0.9]
    if taper:
        tx, ty = taper if isinstance(taper, list) else (taper, taper)
        for v in mesh.vertices:
            share = v.co.z / thick + .5
            v.co.x *= 1 + (tx - 1) * share
            v.co.y *= 1 + (ty - 1) * share
    work = bmesh.new()
    work.from_mesh(mesh)
    bmesh.ops.remove_doubles(work, verts=work.verts, dist=1e-4)
    work.to_mesh(mesh)
    work.free()
    mesh.transform(FACING.get(o.get("facing"), FACING["front"]))
    made = add(mesh, "panel")
    for p in mesh.polygons:
        p.use_smooth = True
    mesh.set_sharp_from_angle(angle=math.radians(34))
    return made


def heart(add):
    """A full, rounded heart about one unit wide, facing the front."""
    rings, steps, verts = 40, 72, []
    for i in range(rings + 1):
        v = math.pi * i / rings
        for k in range(steps):
            u = math.tau * k / steps
            verts.append((math.sin(v) * (15 * math.sin(u) - 4 * math.sin(3 * u)) / 34, 8 * math.cos(v) / 34,
                          math.sin(v) * (15 * math.cos(u) - 5 * math.cos(2 * u) - 2 * math.cos(3 * u) - math.cos(4 * u)) / 34 + .06))
    faces = [(i * steps + k, i * steps + (k + 1) % steps, (i + 1) * steps + (k + 1) % steps, (i + 1) * steps + k) for i in range(rings) for k in range(steps)]
    mesh = bpy.data.meshes.new("heart")
    mesh.from_pydata(verts, [], faces)
    work = bmesh.new()
    work.from_mesh(mesh)
    bmesh.ops.remove_doubles(work, verts=work.verts, dist=1e-3)
    bmesh.ops.recalc_face_normals(work, faces=work.faces)
    work.to_mesh(mesh)
    work.free()
    for p in mesh.polygons:
        p.use_smooth = True
    return add(mesh, "heart")


def cyc(o, add):
    """Floor and wall in one sweep, so there is no horizon line."""
    wide, deep, high, bend = plain(o, "width", 60), plain(o, "deep", 9), plain(o, "high", 26), plain(o, "bend", 5)
    side = [(-40.0, 0.0), (deep - bend, 0.0)]
    side += [(deep - bend + bend * math.sin(a), bend - bend * math.cos(a)) for a in [k / 24 * math.pi / 2 for k in range(1, 25)]] + [(deep, high)]
    verts = [(x, y, z) for x in (-wide / 2, wide / 2) for y, z in side]
    n = len(side)
    mesh = bpy.data.meshes.new("cyc")
    mesh.from_pydata(verts, [], [(i, n + i, n + i + 1, i + 1) for i in range(n - 1)])
    for p in mesh.polygons:
        p.use_smooth = True
    return add(mesh, "cyc")


# ---------- the measure every mask shares: 0 where a reveal starts, 1 where it ends ----------
def measure(nodes, links, low, high, how):
    """A socket that runs 0..1 along the reveal's axis, roughened by noise or by whole blocks."""
    def maths(op, a, b=None, c=None):
        node = nodes.new("ShaderNodeMath")
        node.operation = op
        for slot, v in zip(node.inputs, (a, b, c)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                slot.default_value = v
            else:
                links.new(v, slot)
        return node.outputs[0]

    place = nodes.new("ShaderNodeNewGeometry").outputs["Position"]
    size = max(.005, (plain(how, "size", .16) or .16))
    if how.get("type") in ("blocks", "voxels"):
        snap = nodes.new("ShaderNodeVectorMath")
        snap.operation = "SNAP"
        links.new(place, snap.inputs[0])
        snap.inputs[1].default_value = (size,) * 3
        place = snap.outputs[0]
        rough = nodes.new("ShaderNodeTexWhiteNoise")
        links.new(place, rough.inputs["Vector"])
        rough, share = rough.outputs["Value"], .35 if how.get("type") == "blocks" else .06
    else:
        cloud = nodes.new("ShaderNodeTexNoise")
        cloud.inputs["Scale"].default_value, cloud.inputs["Detail"].default_value = .5 / size, 4
        links.new(place, cloud.inputs["Vector"])
        rough, share = cloud.outputs["Fac"], {"scan": 0.0, "light": .06}.get(how.get("type"), .62)
    axis = str(how.get("axis") or "z").lower()
    split = nodes.new("ShaderNodeSeparateXYZ")
    links.new(place, split.inputs[0])
    if axis == "out":   # from the middle outwards
        far = nodes.new("ShaderNodeVectorMath")
        far.operation = "DISTANCE"
        links.new(place, far.inputs[0])
        far.inputs[1].default_value = (low + high) / 2
        along = maths("DIVIDE", far.outputs["Value"], max(.01, (high - low).length / 2))
    else:
        i = "xyz".index(axis[-1]) if axis[-1] in "xyz" else 2
        along = maths("DIVIDE", maths("SUBTRACT", split.outputs[i], low[i]), max(.01, high[i] - low[i]))
        if axis.startswith("-"):
            along = maths("SUBTRACT", 1.0, along)
    return maths("ADD", maths("MULTIPLY", along, 1 - share), maths("MULTIPLY", rough, share)), maths


def clock(name, items, fps, easing="linear"):
    """One node group holding one animated number, so every material follows the same reveal."""
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    group.interface.new_socket("Now", in_out="OUTPUT", socket_type="NodeSocketFloat")
    value, out = group.nodes.new("ShaderNodeValue"), group.nodes.new("NodeGroupOutput")
    group.links.new(value.outputs[0], out.inputs[0])
    for t, v in items:
        value.outputs[0].default_value = v
        value.outputs[0].keyframe_insert("default_value", frame=1 + t * fps)
    for curve in curves(group):
        for key in curve.keyframe_points:
            key.interpolation = "LINEAR" if easing == "linear" else "SINE"
            key.easing = "EASE_IN_OUT"
    return group


def curves(owner):
    data = owner.animation_data
    if not data or not data.action:
        return []
    return [c for layer in data.action.layers for strip in layer.strips for bag in strip.channelbags for c in bag.fcurves]


def mask(material, now, low, high, how, rgb):
    """Hide the material where the reveal has not arrived, with a bright edge where it is."""
    nodes, links = material.node_tree.nodes, material.node_tree.links
    end = next((n for n in nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None)
    if not end or not end.inputs[0].links:
        return
    before = end.inputs[0].links[0].from_socket
    where, maths = measure(nodes, links, low, high, how)
    tick = nodes.new("ShaderNodeGroup")
    tick.node_tree = now
    gap = maths("SUBTRACT", tick.outputs[0], where)
    shown = maths("GREATER_THAN", gap, 0.0)
    band = (plain(how, "edge", .045) or .045)
    rim = maths("MULTIPLY", maths("SUBTRACT", 1.0, maths("MINIMUM", maths("DIVIDE", maths("ABSOLUTE", gap), band), 1.0)), (plain(how, "glow", 9) or 9))
    light, add, clear, mix = nodes.new("ShaderNodeEmission"), nodes.new("ShaderNodeAddShader"), nodes.new("ShaderNodeBsdfTransparent"), nodes.new("ShaderNodeMixShader")
    light.inputs[0].default_value = [*rgb(how.get("color"), "#7ac2c9"), 1]
    links.new(rim, light.inputs[1])
    links.new(before, add.inputs[0])
    links.new(light.outputs[0], add.inputs[1])
    links.new(shown, mix.inputs[0])
    links.new(clear.outputs[0], mix.inputs[1])
    links.new(add.outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], end.inputs[0])


def light_up(material, now, low, high, how, rgb):
    """The material starts to glow as a wave passes: wells filling, channels flowing, keys lighting."""
    nodes, links = material.node_tree.nodes, material.node_tree.links
    end = next((n for n in nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None)
    if not end or not end.inputs[0].links:
        return
    before = end.inputs[0].links[0].from_socket
    where, maths = measure(nodes, links, low, high, {**how, "type": how.get("type") if how.get("type") in ("blocks",) else "light"})
    tick = nodes.new("ShaderNodeGroup")
    tick.node_tree = now
    gap = maths("DIVIDE", maths("SUBTRACT", tick.outputs[0], where), .12)
    on = maths("MINIMUM", maths("MAXIMUM", gap, 0.0), 1.0)
    crest = maths("MAXIMUM", maths("SUBTRACT", 1.0, maths("ABSOLUTE", maths("SUBTRACT", gap, 1.0))), 0.0)
    power = maths("MULTIPLY", maths("ADD", on, maths("MULTIPLY", crest, 1.5)), (plain(how, "glow", 4) or 4))
    light, add, ramp = nodes.new("ShaderNodeEmission"), nodes.new("ShaderNodeAddShader"), nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = [*rgb(how.get("color"), "#a173c4"), 1]
    ramp.color_ramp.elements[1].color = [*rgb(how.get("color2") or how.get("color"), "#7ac2c9"), 1]
    links.new(where, ramp.inputs[0])
    links.new(ramp.outputs[0], light.inputs[0])
    links.new(power, light.inputs[1])
    links.new(before, add.inputs[0])
    links.new(light.outputs[0], add.inputs[1])
    links.new(add.outputs[0], end.inputs[0])


# ---------- voxels ----------
def cells(meshes, size, most):
    """Which cubes of a grid the surface passes through, and the material in each."""
    graph, found = bpy.context.evaluated_depsgraph_get(), {}
    for item in meshes:
        shape = item.evaluated_get(graph)
        mesh = shape.to_mesh()
        mesh.calc_loop_triangles()
        place = shape.matrix_world
        spots = [place @ v.co for v in mesh.vertices]
        for tri in mesh.loop_triangles:
            a, b, c = (spots[i] for i in tri.vertices)
            area = ((b - a).cross(c - a)).length / 2
            look = item.material_slots[tri.material_index].material if tri.material_index < len(item.material_slots) else None
            for _ in range(min(4000, 1 + int(area / (size * size) * 5))):
                u, v = random.random(), random.random()
                if u + v > 1:
                    u, v = 1 - u, 1 - v
                p = a + (b - a) * u + (c - a) * v
                found.setdefault(tuple(math.floor(q / size) for q in p), look)
        shape.to_mesh_clear()
    if len(found) > most:   # coarser cubes instead of missing ones
        return cells(meshes, size * max(1.12, (len(found) / most) ** .5), most)
    return found, size


def voxels(meshes, how, low, high, fps, holder, copy):
    """Cubes swirl in, lock into the object's shape from one side to the other, and shrink away as the real surface appears."""
    start, end = plain(how, "from", 0), (plain(how, "to", 1.4) or 1.4)
    found, size = cells(meshes, (plain(how, "size", .16) or .16), int(min(2600, max(60, how.get("count") or 1500))))
    axis, middle, blocks = str(how.get("axis") or "z")[-1], (low + high) / 2, {}
    i = "xyz".index(axis) if axis in "xyz" else 2
    span, fly = end - start, min(.7, (end - start) * .5)
    out = how.get("out") is True   # the same film backwards: the object breaks up and leaves
    for cell, look in found.items():
        base = blocks.get(look)
        if base is None:
            bpy.ops.mesh.primitive_cube_add(size=size * .94)
            base = bpy.context.object
            bevel = base.modifiers.new("edge", "BEVEL")
            bevel.width, bevel.segments = size * .07, 2
            base.data = bpy.data.meshes.new_from_object(base.evaluated_get(bpy.context.evaluated_depsgraph_get()))
            base.modifiers.clear()
            base.data.materials.clear()
            if look:
                base.data.materials.append(copy(look))
            blocks[look], one = base, base
        else:
            one = bpy.data.objects.new("voxel", base.data)
            bpy.context.collection.objects.link(one)
        goal = (Vector(cell) + Vector((.5, .5, .5))) * size
        share = (goal[i] - low[i]) / max(.01, high[i] - low[i])
        land = start + fly + (span - fly) * min(1, max(0, share * .86 + random.random() * .14))
        away = goal - middle
        swirl = Vector((away.x * math.cos(1.5) - away.y * math.sin(1.5), away.x * math.sin(1.5) + away.y * math.cos(1.5), away.z))
        drift = Vector([noise(goal * .7 + Vector((k * 9.1, 0, 0))) for k in range(3)])
        far = middle + swirl * random.uniform(1.5, 2.3) + drift * 2.2 + Vector((0, 0, random.uniform(-.6, 1.4)))
        turn = [random.uniform(-3, 3) for _ in range(3)]
        steps = [(land - fly, far, 0.0, 1), (land - fly * .8, far.lerp(goal, .12), 1.0, .85), (land, goal, 1.0, 0), (land + .16, goal, 1.0, 0), (land + .3, goal, 0.0, 0)]
        for t, at, big, spin in steps:
            if out:
                t = start + end - t
            frame = 1 + t * fps
            one.location, one.scale, one.rotation_euler = at, [big] * 3, [v * spin for v in turn]
            for path in ("location", "scale", "rotation_euler"):
                one.keyframe_insert(path, frame=frame)
        one.parent = holder
        for curve in curves(one):
            for key in curve.keyframe_points:
                key.interpolation, key.easing = "CUBIC", "EASE_IN_OUT"
    return len(found), size, fly
