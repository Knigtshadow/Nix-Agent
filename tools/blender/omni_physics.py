"""Real physics for a Blender scene: things fall, hit, pile up and pour; cloth hangs and drapes; steam rises.

The bodies are simulated once, frame by frame, and written down as ordinary keys. So a look at one moment shows the same
pile as the whole film, motion blur is right, and the .blend file can be edited without running anything again.
"""
import math
import random

import bmesh
import bpy
from mathutils import Matrix, Quaternion, Vector

# how heavy for its size, how much it grips, how much it bounces
STUFF = {"metal": (7.0, .45, .15), "gold": (9.0, .4, .1), "chrome": (7.0, .3, .2), "steel": (7.0, .4, .2), "gunmetal": (7.0, .45, .15), "titanium": (4.5, .4, .2), "satin_gold": (9.0, .4, .1),
         "rose_gold": (9.0, .4, .1), "copper": (8.0, .45, .12), "bronze": (8.0, .45, .12), "anodized": (2.7, .4, .2), "brushed": (2.7, .4, .2), "hammered": (7.0, .5, .1),
         "glass": (2.5, .25, .25), "crystal": (2.7, .25, .3), "ice": (.9, .05, .15), "ceramic": (2.3, .4, .2), "marble": (2.7, .5, .15), "concrete": (2.4, .8, .05),
         "wood": (.7, .6, .3), "rubber": (1.1, .95, .78), "silicone": (1.1, .9, .6), "clay": (1.8, .9, .02), "wax": (.9, .6, .1), "leather": (.9, .8, .15), "velvet": (.3, .95, .02), "fabric": (.3, .95, .02)}
PLAIN = (1.1, .5, .3)
GRAVITY = 9.81
PROFILES = {"bowl": ((0, .02), (.2, .02), (.36, .1), (.46, .24), (.5, .38)), "cup": ((0, .02), (.3, .02), (.36, .08), (.42, .5), (.44, .8)),
            "plate": ((0, .02), (.3, .02), (.42, .05), (.5, .09)), "vase": ((0, .02), (.2, .02), (.34, .3), (.3, .62), (.15, .85), (.2, 1.0))}


def num(value, usual, low, high):
    return min(high, max(low, float(value))) if isinstance(value, (int, float)) and not isinstance(value, bool) else usual


def vec(value, usual=(0, 0, 0)):
    return Vector([float(v) for v in value[:3]]) if isinstance(value, list) and len(value) >= 3 and all(isinstance(v, (int, float)) for v in value[:3]) else Vector(usual)


def kind_of(o):
    """'' when the object has no physics; otherwise fall, solid or cloth."""
    p = o.get("physics")
    name = str(p.get("type") or "fall") if isinstance(p, dict) else str(p or "")
    return {"falls": "fall", "active": "fall", "dynamic": "fall", "passive": "solid", "static": "solid", "fixed": "solid"}.get(name, name) if p else ""


# ---------- shapes that physics needs ----------
def turned(o, add, name):
    """A shape turned on a wheel: bowl, cup, plate, vase, or the user's own profile [[radius, height], ...]."""
    points = [(max(0.0, float(r)), float(z)) for r, z in (o.get("profile") or PROFILES.get(o.get("type")) or PROFILES["bowl"])][:60]
    if len(points) < 2:
        raise ValueError("a profile needs at least two [radius, height] points")
    wall, outside = num(o.get("wall"), .035, .002, .5) / 2, num(o.get("outside"), 0, 0, 2)
    fine = []
    for i in range(len(points) - 1):   # a smooth line through the points
        a, b, c, d = (Vector((*points[min(len(points) - 1, max(0, i + k))], 0)) for k in (-1, 0, 1, 2))
        for s in range(8):
            t = s / 8
            fine.append(.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t ** 3))
    fine.append(Vector((*points[-1], 0)))
    sides = [[], []]
    for i, p in enumerate(fine):
        along = (fine[min(i + 1, len(fine) - 1)] - fine[max(i - 1, 0)]).normalized()
        out = Vector((along.y, -along.x, 0))
        sides[0].append(p + out * (wall + outside))
        sides[1].append(p - out * wall)
    along = (fine[-1] - fine[-2]).normalized()
    lip = [fine[-1] + Vector((along.y, -along.x, 0)) * wall * math.cos(a) + along * wall * math.sin(a) for a in (math.pi / 6 * k for k in range(1, 6))]
    ring, around = [(max(0.0, p.x), p.y) for p in [*sides[0], *lip, *reversed(sides[1])]], 96
    mesh, made = bpy.data.meshes.new(name), bmesh.new()
    rows = [[made.verts.new((r * math.cos(k / around * math.tau), r * math.sin(k / around * math.tau), z)) for k in range(around)] for r, z in ring]
    for low, high in zip(rows, rows[1:]):
        for k in range(around):
            made.faces.new((low[k], low[(k + 1) % around], high[(k + 1) % around], high[k]))
    bmesh.ops.remove_doubles(made, verts=made.verts, dist=1e-5)
    bmesh.ops.recalc_face_normals(made, faces=made.faces)
    made.to_mesh(mesh)
    made.free()
    mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
    return add(mesh, name)


def small(kind, add, name):
    """The thing that is poured: a coffee bean, a coin, a pebble or a plain shape, one unit long."""
    made = bmesh.new()
    if kind == "coin":
        bmesh.ops.create_cone(made, cap_ends=True, segments=40, radius1=.5, radius2=.5, depth=.09)
        bmesh.ops.bevel(made, geom=[e for e in made.edges if len(e.link_faces) == 2 and e.calc_face_angle(0) > .8], offset=.015, segments=2, affect="EDGES")
    elif kind == "cube":
        bmesh.ops.create_cube(made, size=1)
        bmesh.ops.bevel(made, geom=list(made.edges), offset=.06, segments=3, affect="EDGES")
    else:
        bmesh.ops.create_uvsphere(made, u_segments=28, v_segments=16, radius=.5)
        for v in made.verts:
            if kind == "bean":   # long, rounded back, flat face with its groove
                x, y, z = v.co.x, v.co.y * .72, v.co.z * .56
                if z > 0:
                    z = z * .55 - .09 * math.exp(-((y - .02 * math.sin(x * 7)) / .045) ** 2) * max(0.0, 1 - (x / .46) ** 2)
                v.co = (x, y, z)
            elif kind == "pebble":
                v.co = (v.co.x, v.co.y * .8, v.co.z * .6)
    mesh = bpy.data.meshes.new(name)
    made.to_mesh(mesh)
    made.free()
    if kind not in ("cube", "coin"):
        mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
    return add(mesh, name)


def stream(count, wide, size, dice):
    """Places in a falling column where no piece touches another: (x, y, how far up)."""
    found, apart = [], size * .86
    for _ in range(count):
        best = None
        for _ in range(12):   # the lowest of a few tries keeps the column short
            angle, far = dice.uniform(0, math.tau), math.sqrt(dice.random()) / 2
            x, y, up = math.cos(angle) * far * wide[0], math.sin(angle) * far * wide[1], 0.0
            for a, b, c in found[-120:]:
                flat = (a - x) ** 2 + (b - y) ** 2
                if flat < apart * apart:
                    up = max(up, c + math.sqrt(apart * apart - flat))
            if best is None or up < best[2]:
                best = (x, y, up)
        found.append(best)
    return sorted(found, key=lambda v: v[2])


def pour(o, name, add, empty, built, say=print):
    """Many pieces in a falling stream: each is set free as it passes the pouring point, already moving."""
    source = built.get(o.get("of"))
    shape = str(o.get("shape") or "bean")
    base = None
    if source and source[1]:
        base = add(source[1][0].data.copy(), name)
        size = max(source[1][0].dimensions) or 1
        base.data.transform(Matrix.Scale(1 / size, 4))
        for x in source[1]:
            x.hide_render = True
    else:
        base = small(shape, add, name)
    low, high = o["size"] if isinstance(o.get("size"), list) and len(o["size"]) == 2 else (num(o.get("size"), .22, .01, 5),) * 2
    wide = o["area"] if isinstance(o.get("area"), list) and len(o["area"]) >= 2 else [num(o.get("area"), .6, .01, 40)] * 2
    at, count = vec(o.get("at"), (0, 0, 4)), int(num(o.get("count"), 80, 1, 400))
    start, end = num(o.get("from"), 0, 0, 3600), num(o.get("to"), 1.5, 0, 3600)
    dice, parts = random.Random(str(o.get("id") or name)), []
    spots = stream(count, [float(v) for v in wide], float(high), dice)
    tall = max(spots[-1][2], .01)
    speed = tall / max(.1, end - start)
    if speed > 9:   # nothing poured goes faster than a fall of four units
        say("note", f"{count} pieces of this size cannot pass a {float(wide[0]):g} wide opening in {end - start:g}s: {name} now takes {tall / 9:.1f}s. Use fewer or smaller pieces, a wider \"area\" or a later \"to\" to choose yourself.")
        speed = 9.0
    elif speed < 1.5:
        spots, speed = [(x, y, up * 1.5 / speed) for x, y, up in spots], 1.5
    for i, (x, y, up) in enumerate(spots):
        one = base if i == 0 else base.copy()
        if i:
            bpy.context.collection.objects.link(one)
        one.location = at + Vector((x, y, 0))
        one.rotation_euler = [dice.uniform(0, math.tau) for _ in range(3)]
        one.scale = [dice.uniform(float(low), float(high))] * 3
        one["let_go"], one["speed"] = start + up / speed, speed
        parts.append(one)
    return empty(name), parts


def steam(o, name, add, fps, last, rgb):
    """Steam or smoke: a soft column of moving mist, wider and thinner as it rises. It is a look, not a fluid simulation."""
    size = o["size"] if isinstance(o.get("size"), list) and len(o["size"]) >= 2 else [1.4, 3]
    bpy.ops.mesh.primitive_cube_add(size=1)
    box = bpy.context.object
    box.data.transform(Matrix.Translation((0, 0, .5)))
    box.data.transform(Matrix.Diagonal((float(size[0]), float(size[0]), float(size[1]), 1)))
    look = bpy.data.materials.new(name)
    look.use_nodes = True
    nodes, links = look.node_tree.nodes, look.node_tree.links
    nodes.clear()
    new = lambda kind: nodes.new("ShaderNode" + kind)

    def calc(op, a, b=0.0, c=0.0):
        node = new("Math")
        node.operation = op
        for slot, value in enumerate((a, b, c)):
            if isinstance(value, (int, float)):
                node.inputs[slot].default_value = value
            else:
                links.new(value, node.inputs[slot])
        return node.outputs[0]

    where, place, noise, split, mist, out = new("TexCoord"), new("Mapping"), new("TexNoise"), new("SeparateXYZ"), new("VolumePrincipled"), new("OutputMaterial")
    links.new(where.outputs["Object"], place.inputs["Vector"])
    links.new(place.outputs[0], noise.inputs["Vector"])
    links.new(where.outputs["Object"], split.inputs[0])
    wide, tall = float(size[0]), float(size[1])
    place.inputs["Scale"].default_value = (1, 1, .55)   # drawn out upwards
    noise.noise_dimensions = "4D"
    noise.inputs["Scale"].default_value, noise.inputs["Detail"].default_value = 3.2 / wide, 4
    if "Distortion" in noise.inputs:
        noise.inputs["Distortion"].default_value = .9
    bpy.context.preferences.edit.keyframe_new_interpolation_type = "LINEAR"
    rise = num(o.get("rise"), .7, 0, 20)
    for frame in (1, 1 + last):
        seconds = (frame - 1) / fps
        place.inputs["Location"].default_value = (0, 0, -rise * seconds * .55)
        noise.inputs["W"].default_value = seconds * .35
        place.inputs["Location"].keyframe_insert("default_value", frame=frame)
        noise.inputs["W"].keyframe_insert("default_value", frame=frame)
    bpy.context.preferences.edit.keyframe_new_interpolation_type = "BEZIER"
    up = calc("DIVIDE", split.outputs["Z"], tall)
    sway = calc("MULTIPLY", calc("SINE", calc("MULTIPLY", up, 5.0)), .07 * wide)
    side = calc("SUBTRACT", split.outputs["X"], sway)
    far = calc("SQRT", calc("ADD", calc("MULTIPLY", side, side), calc("MULTIPLY", split.outputs["Y"], split.outputs["Y"])))
    edge = calc("SUBTRACT", 1.0, calc("DIVIDE", far, calc("MULTIPLY", calc("ADD", .3, calc("MULTIPLY", up, .65)), wide / 2)))
    edge = calc("MAXIMUM", edge, 0.0)
    ends = calc("MULTIPLY", calc("MINIMUM", calc("MULTIPLY", up, 7.0), 1.0), calc("POWER", calc("MAXIMUM", calc("SUBTRACT", 1.0, up), 0.0), 1.4))
    wisps = calc("MAXIMUM", calc("MULTIPLY", calc("SUBTRACT", noise.outputs[0], .47), 5.0), 0.0)
    thick, begins = 5.0 * num(o.get("density"), 1, .01, 40), num(o.get("from"), 0, 0, 3600)
    strength = new("Value")
    strength.outputs[0].default_value = thick
    if begins > 0:
        for seconds, value in ((begins, 0.0), (begins + 1.2, thick)):
            strength.outputs[0].default_value = value
            strength.outputs[0].keyframe_insert("default_value", frame=1 + round(seconds * fps))
    links.new(calc("MULTIPLY", calc("MULTIPLY", calc("MULTIPLY", wisps, edge), ends), strength.outputs[0]), mist.inputs["Density"])
    mist.inputs["Color"].default_value = [*rgb(o.get("color"), "#ffffff"), 1]
    mist.inputs["Anisotropy"].default_value = .35
    links.new(mist.outputs[0], out.inputs["Volume"])
    box.data.materials.append(look)
    box.visible_shadow = o.get("shadow") is True
    return box


# ---------- the simulation ----------
def stuff(o):
    m = o.get("material")
    return STUFF.get(m.get("kind") if isinstance(m, dict) else m if isinstance(m, str) else "", PLAIN)


def _loose(x):
    """Free of whatever carried it, standing exactly where it stood."""
    place = x.matrix_world.copy()
    x.parent = None
    x.matrix_world = place


def _centred(x):
    """A body turns around its origin, so the origin has to sit in its middle."""
    middle = sum((Vector(c) for c in x.bound_box), Vector()) / 8
    if middle.length > 1e-4 and x.data.users == 1:
        place = x.matrix_world @ Matrix.Translation(middle)
        x.data.transform(Matrix.Translation(-middle), shape_keys=True)
        x.matrix_world = place


WAYS = [Vector((a, b, c)).normalized() for a in (-1, -.4, .4, 1) for b in (-1, -.4, .4, 1) for c in (-1, -.4, .4, 1)]


def _light(x, kept):
    """The same outline in a few dozen points: as exact for falling things, and many times faster."""
    graph = bpy.context.evaluated_depsgraph_get()
    key = x.data if not x.modifiers else x
    if key not in kept:
        full = x.evaluated_get(graph).to_mesh()
        points = [v.co.copy() for v in full.vertices]
        x.evaluated_get(graph).to_mesh_clear()
        made = bmesh.new()
        for spot in {tuple(round(v, 5) for v in max(points, key=way.dot)) for way in WAYS}:
            made.verts.new(spot)
        bmesh.ops.convex_hull(made, input=made.verts)
        mesh = bpy.data.meshes.new("stand-in")
        made.to_mesh(mesh)
        made.free()
        kept[key] = mesh
    return kept[key]


def _bodies(objects, kind):
    bpy.ops.object.select_all(action="DESELECT")
    for x in objects:
        x.select_set(True)
    bpy.context.view_layer.objects.active = objects[0]
    bpy.ops.rigidbody.objects_add(type=kind)


def _hold(x, curves, until=None):
    """Keys jump from one value to the next; only the way to the moment of letting go is a steady glide. until: that frame, 0 when all of it is."""
    for curve in curves(x):
        for key in curve.keyframe_points:
            key.interpolation = "LINEAR" if until is not None and curve.data_path == "location" and (not until or key.co.x >= until - 2) else "CONSTANT"


def _steady(target, path, frame, value):
    setattr(target, path, value)
    target.keyframe_insert(path, frame=frame)


def _write(x, rows, curves):
    """The path of one body as plain keys: place and turn on every frame."""
    x.animation_data_clear()
    x.rotation_mode = "QUATERNION"
    before = None
    for row in rows:   # the same turn can be written with two signs; stay on one side or it spins between frames
        turn = Quaternion(row[4:8])
        if before is not None and before.dot(turn) < 0:
            turn.negate()
            row[4:8] = turn
        before = turn
    x.location, x.rotation_quaternion = rows[0][1:4], rows[0][4:8]
    x.keyframe_insert("location", frame=1)
    x.keyframe_insert("rotation_quaternion", frame=1)
    for curve in curves(x):
        base = {"location": 1, "rotation_quaternion": 4}.get(curve.data_path)
        if base is None:
            continue
        flat = [v for row in rows for v in (row[0], row[base + curve.array_index])]
        curve.keyframe_points.add(len(rows) - 1)
        curve.keyframe_points.foreach_set("co", flat)
        for key in curve.keyframe_points:
            key.interpolation = "LINEAR"
        curve.update()


def simulate(job, order, built, fps, last, say, curves, add):
    """Run everything that has physics. Returns what was measured, or None when nothing has any."""
    falling = [(name, o) for name, o, _ in order if kind_of(o) == "fall" or o.get("type") == "pour"]
    cloths = [(name, o) for name, o, _ in order if kind_of(o) == "cloth"]
    liquids = [(name, o) for name, o, _ in order if o.get("type") == "liquid"]
    if not falling and not cloths and not liquids:
        return None
    scene, how = bpy.context.scene, job.get("physics") if isinstance(job.get("physics"), dict) else {}
    gravity = num(how.get("gravity"), 1, -5, 20)
    scene.use_gravity, scene.gravity = True, (0, 0, -GRAVITY * gravity)
    head = int(num(how.get("head_start"), 0, 0, 20) * fps) if falling else 0   # already lying there when the film begins
    solids = [(name, o) for name, o, _ in order if kind_of(o) == "solid" or o.get("type") in ("floor", "cyc")]
    bpy.context.view_layer.update()
    ground = []
    for name, o in solids:
        if o.get("type") == "floor":   # a thin sheet lets small fast things through; a thick slab does not
            top = built[name][0]
            bpy.ops.mesh.primitive_cube_add(size=1)
            slab = bpy.context.object
            slab.name, slab.hide_render = f"{name} slab", True
            slab.matrix_world = top.matrix_world @ Matrix.Translation((0, 0, -1)) @ Matrix.Diagonal((60, 60, 2, 1))
            ground.append((slab, o, top.matrix_world.translation.z))
    measured = {"bodies": 0, "lost": 0, "moving": 0.0, "cloths": len(cloths)}
    if falling:
        measured.update(_fall(job, falling, solids, ground, built, fps, last, head, gravity, how, say, curves))
    for name, o in cloths:
        _drape(job, name, o, solids, ground, built, fps, last, how, say)
    for slab, _, _ in ground:
        if not cloths:
            bpy.data.objects.remove(slab)
    if liquids:
        import omni_liquid

        for name, o in liquids:
            omni_liquid.pour(job, name, o, order, built, fps, last, say, add, curves)
        measured["liquids"] = len(liquids)
    scene.frame_set(1)
    return measured


def _fall(job, falling, solids, ground, built, fps, last, head, gravity, how, say, curves):
    scene = bpy.context.scene
    bodies = []   # (object, its description, seconds it is held, velocity)
    for name, o in falling:
        p = o["physics"] if isinstance(o.get("physics"), dict) else {}
        parts = [x for x in built[name][1] if x.type == "MESH"]
        if not parts:
            say("note", f"{name} has no solid shape, so it cannot fall: give it a type such as cube, sphere, panel, form, logo, text or file.")
            continue
        if o.get("type") == "file" or not o.get("copies") and o.get("type") != "pour" and len(parts) > 1:   # one thing made of several meshes stays one thing
            main = max(parts, key=lambda x: max(x.dimensions))
            rest = [x for x in parts if x is not main]
            _loose(main)
            _centred(main)
            for x in rest:
                place = x.matrix_world.copy()
                x.parent = main
                x.matrix_world = place
            parts = [main]
        for x in parts:
            wait = x.get("let_go", num(p.get("from"), 0, 0, 3600))
            bodies.append((x, o, p, float(wait)))
    if not bodies:
        return {}
    holders = {o.get("id") or name: built[name][0] for name, o in falling}
    moving_first = {x for x, o, p, wait in bodies if wait and isinstance(o.get("keys"), dict) and not o.get("copies") and x is built.get(str(o.get("id")), (None,))[0]}
    for x, o, p, wait in bodies:
        if x not in moving_first:
            _loose(x)
            x.animation_data_clear()
            if not x.children:
                _centred(x)
    bpy.context.view_layer.update()
    bpy.ops.rigidbody.world_add()
    world = scene.rigidbody_world
    world.collection = world.collection or bpy.data.collections.new("bodies")
    smallest = min(min(v for v in x.dimensions if v > 1e-4) if any(v > 1e-4 for v in x.dimensions) else .1 for x, *_ in bodies)
    highest = max((x.matrix_world.translation.z for x, *_ in bodies), default=4) - min((g[2] for g in ground), default=-4)
    speed = math.sqrt(2 * GRAVITY * max(.2, abs(gravity)) * max(1.0, min(highest, 30)))
    world.substeps_per_frame = int(min(60, max(10, speed / fps / (.35 * smallest))))   # nothing may travel its own thickness in one step
    world.solver_iterations = 24
    world.time_scale = 1 / num(how.get("slow"), 1, .1, 20)
    world.point_cache.frame_start, world.point_cache.frame_end = 1, head + last + 2
    _bodies([x for x, *_ in bodies], "ACTIVE")
    weights = []
    for x, o, p, wait in bodies:
        heavy, grip, bounce = stuff(o)
        weights.append(num(p.get("weight"), heavy * max(1e-6, x.dimensions.x * x.dimensions.y * x.dimensions.z), 1e-6, 1e6))
    middle, stand_in, hulls = sorted(weights)[len(weights) // 2], {}, {}
    for (x, o, p, wait), weight in zip(bodies, weights):
        body, (_, grip, bounce) = x.rigid_body, stuff(o)
        body.mass = min(40, max(.05, weight / middle))   # a solver shakes when one thing is hundreds of times heavier than its neighbour
        body.friction, body.restitution = num(p.get("grip"), grip, 0, 1), num(p.get("bounce"), bounce, 0, 1)
        body.collision_shape = {"ball": "SPHERE", "box": "BOX", "hull": "CONVEX_HULL", "mesh": "MESH"}.get(p.get("shape"), "SPHERE" if o.get("type") == "sphere" or o.get("type") == "pour" and o.get("shape") == "sphere" else "BOX" if o.get("type") == "cube" and not o.get("bevel") else "CONVEX_HULL")
        body.use_margin, body.collision_margin = True, min(.02, .04 * smallest)
        body.linear_damping, body.angular_damping = .02, .12
        body.use_deactivation, body.deactivate_linear_velocity, body.deactivate_angular_velocity = True, .12, .2
        if body.collision_shape == "CONVEX_HULL":
            stand_in[x] = (x.data, [m for m in x.modifiers if m.show_viewport])
        let_go, push = max(0, round(wait * fps)), vec(p.get("push"))
        if push.length and not let_go:
            let_go = 2
        if let_go:
            go = 1 + let_go
            _steady(body, "kinematic", 1, True)
            _steady(body, "kinematic", go + 1, False)
            if x not in moving_first:
                spot, stream_ = x.location.copy(), o.get("type") == "pour"
                way = push + Vector((0, 0, -x["speed"])) if stream_ else push
                if way.length:
                    for back in ((go - 1, 0) if stream_ else (2, 1, 0)):
                        _steady(x, "location", go - back, spot - way * back / fps)
                _hold(x, curves, None if not way.length else 0 if stream_ else go)
    steps = world.substeps_per_frame
    hard = [(x, o) for name, o in solids if o.get("type") != "floor" for x in built[name][1] if x.type == "MESH"] + [(slab, o) for slab, o, _ in ground]
    if hard:
        _bodies([x for x, _ in hard], "PASSIVE")
        for x, o in hard:
            p, body, (_, grip, _) = o["physics"] if isinstance(o.get("physics"), dict) else {}, x.rigid_body, stuff(o)
            body.kinematic = True   # it may be moved by its own keys and push the others
            body.collision_shape = "BOX" if o.get("type") == "floor" else "MESH"
            body.mesh_source = "FINAL"
            body.friction, body.restitution = num(p.get("grip"), max(.5, grip), 0, 1), num(p.get("bounce"), 1, 0, 1)   # the two bounces multiply, so the falling thing decides
            body.use_margin, body.collision_margin = True, min(.02, .04 * smallest)
    if head and any(isinstance(o.get("keys"), dict) for _, o in solids):
        say("note", "head_start lets things settle before the film begins, but a solid object has keys: they run during that time too. Leave head_start out, or the keys.")
    if how.get("wind"):
        _wind(how, fps)
    light = {x: _light(x, hulls) for x in stand_in}
    for x, (_, tools) in stand_in.items():
        x.data, x.rigid_body.mesh_source = light[x], "BASE"
        for m in tools:
            m.show_viewport = False
    eased = []
    for x, o in hard:
        if x.rigid_body.collision_shape == "MESH" and len(x.data.polygons) > 3000:
            m = x.modifiers.new("lighter", "DECIMATE")
            m.ratio = 3000 / len(x.data.polygons)
            eased.append((x, m))
    paths = {x: [] for x, *_ in bodies}
    for frame in range(1, head + last + 2):
        scene.frame_set(frame)
        graph = bpy.context.evaluated_depsgraph_get()
        if frame <= head:
            continue
        for x in paths:
            place, turn, _ = x.evaluated_get(graph).matrix_world.decompose()
            paths[x].append([frame - head, *place, *turn])
    for x, (mesh, tools) in stand_in.items():
        x.data = mesh
        for m in tools:
            m.show_viewport = True
    for x, m in eased:
        x.modifiers.remove(m)
    sizes = {x: x.matrix_world.to_scale() for x in paths}
    bpy.ops.rigidbody.world_remove()
    lost, speeds, floor = 0, [], min((g[2] for g in ground), default=None)
    for x, o, p, wait in bodies:
        rows = paths[x]
        x.parent, x.scale = None, sizes[x]
        _write(x, rows, curves)
        end, near = Vector(rows[-1][1:4]), Vector(rows[max(0, len(rows) - 6)][1:4])
        lost += bool(floor is not None and end.z < floor - .5 or floor is None and end.z < -12)
        if len(rows) > 6:
            speeds.append((end - near).length / 5 * fps)
    moving = sum(speeds) / len(speeds) if speeds else 0.0
    if lost > .03 * len(bodies):   # one bean in a hundred squeezed under the table is never seen
        say("note", f"{lost} of {len(bodies)} pieces fell out of the scene. Give what should hold them \"physics\":\"solid\", add a floor, or pour over a smaller \"area\".")
    if moving > 1.2:
        say("note", f"The pieces are still moving at {moving:.1f} units a second when the shot ends. Start them earlier (\"from\"/\"to\") or make the shot longer if they should come to rest.")
    return {"bodies": len(bodies), "lost": lost, "moving": round(moving, 3), "substeps": steps, "floor": floor}


def _wind(how, fps):
    way = vec(how["wind"])
    if not way.length:
        return
    bpy.ops.object.effector_add(type="WIND")
    blower = bpy.context.object
    blower.rotation_mode = "QUATERNION"
    blower.rotation_quaternion = way.to_track_quat("Z", "Y")
    blower.location = -way.normalized() * 30
    blower.field.strength, blower.field.noise, blower.field.flow = way.length * 260, 2.5, .2


def _drape(job, name, o, solids, ground, built, fps, last, how, say):
    """A sheet that hangs, falls and folds over whatever is solid."""
    p = o["physics"] if isinstance(o.get("physics"), dict) else {}
    parts = [x for x in built[name][1] if x.type == "MESH"]
    if not parts:
        say("note", f"{name} has no surface, so it cannot be cloth: use plane, panel or picture.")
        return
    sheet = parts[0]
    bpy.context.view_layer.objects.active = sheet
    made, fine = bmesh.new(), {"draft": 40, "good": 64}.get(job.get("quality"), 90)
    made.from_mesh(sheet.data)
    bmesh.ops.subdivide_edges(made, edges=made.edges, cuts=fine, use_grid_fill=True)
    made.to_mesh(sheet.data)
    made.free()
    sheet.data.polygons.foreach_set("use_smooth", [True] * len(sheet.data.polygons))
    place = sheet.matrix_world
    spots = [place @ v.co for v in sheet.data.vertices]
    held, low, high = str(p.get("pin") or "none"), [min(s[i] for s in spots) for i in range(3)], [max(s[i] for s in spots) for i in range(3)]
    flat = high[2] - low[2] < 1e-3
    near = lambda a, b, i: abs(a - b) < .02 * max(1e-3, high[i] - low[i])
    test = {"top": lambda s: near(s[1], high[1], 1) if flat else near(s[2], high[2], 2), "left": lambda s: near(s[0], low[0], 0), "right": lambda s: near(s[0], high[0], 0),
            "corners": lambda s: (near(s[0], low[0], 0) or near(s[0], high[0], 0)) and (near(s[1], high[1], 1) if flat else near(s[2], high[2], 2))}.get(held)
    cloth = sheet.modifiers.new("cloth", "CLOTH")
    if test:
        group = sheet.vertex_groups.new(name="held")
        group.add([v.index for v, s in zip(sheet.data.vertices, spots) if test(s)], 1, "ADD")
        cloth.settings.vertex_group_mass = "held"
    stiff = {"silk": (.15, .05, 5), "leather": (.4, 80, 50), "rubber": (3, 25, 15)}.get(str(p.get("cloth") or ""), (.3, .5, 15))
    cloth.settings.mass, cloth.settings.bending_stiffness, cloth.settings.tension_stiffness = stiff
    cloth.settings.quality, cloth.collision_settings.collision_quality = 8, 3
    cloth.collision_settings.use_self_collision, cloth.collision_settings.distance_min, cloth.collision_settings.self_distance_min = True, .012, .01
    for x in [x for n, s in solids if s.get("type") != "floor" for x in built[n][1] if x.type == "MESH"] + [g[0] for g in ground]:
        if not any(m.type == "COLLISION" for m in x.modifiers):
            x.modifiers.new("solid", "COLLISION")
            x.collision.thickness_outer, x.collision.cloth_friction = .012, 12
    if how.get("wind") and not any(x.field and x.field.type == "WIND" for x in bpy.context.scene.objects):
        _wind(how, fps)
    soft = sheet.modifiers.new("smooth", "SUBSURF")
    soft.levels = soft.render_levels = 1
    cloth.point_cache.frame_start, cloth.point_cache.frame_end = 1, last + 1
    with bpy.context.temp_override(scene=bpy.context.scene, active_object=sheet, object=sheet, point_cache=cloth.point_cache):
        bpy.ops.ptcache.bake(bake=True)   # kept in the file, so any single moment can be shown
