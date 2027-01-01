"""Real liquids for a Blender scene: poured, standing in a vessel, splashed by what falls in. Blender's own fluid solver (Mantaflow, FLIP).

The liquid is simulated once and its surface saved beside the scene. A new colour, light or camera uses the saved surface,
so only a change to the vessel, the stream or what falls in costs the simulation again.
"""
import hashlib
import json
import math
import random
import time
from pathlib import Path

import bmesh
import bpy
import omni_physics as physics
from mathutils import Matrix, Vector

num, vec = physics.num, physics.vec
# colour, how clear, how it bends light, how rough, how much light scatters inside, how thick it runs
LIQUIDS = {"water": ("#eef8ff", 1, 1.33, .0, 0, 0), "milk": ("#f6f1e6", 0, 1.35, .16, .6, 0), "cream": ("#fbf2df", 0, 1.35, .2, .6, .02), "coffee": ("#1d0c05", .12, 1.33, .03, 0, 0), "tea": ("#a4470f", .92, 1.33, .0, 0, 0),
           "juice": ("#ff8a12", .35, 1.34, .05, .3, 0), "wine": ("#5a0616", .75, 1.34, .0, 0, 0), "beer": ("#e59a1c", .95, 1.33, .0, 0, 0), "oil": ("#f2c230", .95, 1.47, .0, 0, .004), "honey": ("#f29a11", .85, 1.49, .02, .15, .12),
           "syrup": ("#7a2c08", .8, 1.45, .02, 0, .06), "caramel": ("#b8621b", .3, 1.45, .08, .3, .12), "chocolate": ("#3a1a0d", 0, 1.45, .16, .08, .1), "paint": ("#2f6bff", 0, 1.5, .18, .05, .05), "lava": ("#ff4a0a", 0, 1.4, .5, 0, .2)}
SAME = {"espresso": "coffee", "orange juice": "juice", "lemonade": "juice", "sauce": "caramel", "ink": "paint", "melted chocolate": "chocolate", "maple syrup": "syrup", "olive oil": "oil"}
LAG = .55   # seconds a source keeps feeding after it is told to stop (measured)
CELLS = {"draft": 34, "good": 48, "best": 60, "studio": 72}   # across the vessel


def which(o) -> str:
    said = str(o.get("liquid") or o.get("kind") or "water").lower()
    return said if said in LIQUIDS else SAME.get(said, next((k for k in LIQUIDS if k in said), "water"))


def look(o, name, rgb):
    """How it looks: clear, milky or thick."""
    base, clear, bend, rough, soft, _ = LIQUIDS[which(o)]
    made = bpy.data.materials.new(name)
    made.use_nodes = True
    put = made.node_tree.nodes["Principled BSDF"].inputs
    colour = [*rgb(o.get("color"), base), 1]
    put["Base Color"].default_value, put["Transmission Weight"].default_value = colour, num(o.get("clear"), clear, 0, 1)
    put["IOR"].default_value, put["Roughness"].default_value = bend, rough
    if soft:
        put["Subsurface Weight"].default_value, put["Subsurface Scale"].default_value = soft, .06
        put["Subsurface Radius"].default_value = [max(.1, c) for c in colour[:3]]
    if which(o) == "lava":
        put["Emission Color"].default_value, put["Emission Strength"].default_value = colour, 4
    return made


def stand_in(name, add):
    """What the scene holds until the liquid is there."""
    return add(bpy.data.meshes.new(name), name)


def _line(o):
    """The middle line of a turned vessel's wall, bottom to rim, in its own size."""
    return [(max(0.0, float(r)), float(z)) for r, z in (o.get("profile") or physics.PROFILES.get(o.get("type")) or physics.PROFILES["bowl"])]


def _reach(line, height, wall):
    """How far the inside goes out at this height."""
    for (r1, z1), (r2, z2) in zip(line, line[1:]):
        if z1 <= height <= z2 and z2 > z1:
            return max(0.0, r1 + (r2 - r1) * (height - z1) / (z2 - z1) - wall)
    return max(0.0, line[-1][0] - wall) if height > line[-1][1] else 0.0


def _body(line, wall, level, add, name):
    """What stands in the vessel up to a level: a turned solid just inside the wall."""
    low, tall = line[0][1] + wall, line[-1][1]
    top = low + (tall - low) * level
    steps = [low + (top - low) * i / 24 for i in range(25)]
    made, mesh = bmesh.new(), bpy.data.meshes.new(name)
    rows = [[made.verts.new((max(.002, _reach(line, z, wall)) * math.cos(k / 48 * math.tau), max(.002, _reach(line, z, wall)) * math.sin(k / 48 * math.tau), z)) for k in range(48)] for z in steps]
    for a, b in zip(rows, rows[1:]):
        for k in range(48):
            made.faces.new((a[k], a[(k + 1) % 48], b[(k + 1) % 48], b[k]))
    made.faces.new(rows[0][::-1])
    made.faces.new(rows[-1])
    made.to_mesh(mesh)
    made.free()
    return add(mesh, name)


def _room(line, wall, level):
    """How much fits up to a level (in the vessel's own size)."""
    low, tall = line[0][1] + wall, line[-1][1]
    rows = [low + (tall - low) * level * (i + .5) / 200 for i in range(200)]
    return sum(math.pi * _reach(line, z, wall) ** 2 for z in rows) * (tall - low) * level / 200


def _box(things):
    graph = bpy.context.evaluated_depsgraph_get()
    spots = [x.evaluated_get(graph).matrix_world @ Vector(c) for x in things for c in x.bound_box]
    return Vector([min(p[i] for p in spots) for i in range(3)]), Vector([max(p[i] for p in spots) for i in range(3)])


def _fluid(x, kind):
    m = x.modifiers.new("liquid", "FLUID")
    m.fluid_type = kind
    return m


def _bake(box, cells, until, cache, thick, slow, wild):
    """A box of fluid, simulated from the first frame to the last one needed. Returns the box object."""
    low, high = box
    bpy.ops.mesh.primitive_cube_add(size=1)
    domain = bpy.context.object
    domain.data.transform(Matrix.Translation((low + high) / 2) @ Matrix.Diagonal((*(high - low), 1)))
    for face in domain.data.polygons:
        face.use_smooth = True
    d = _fluid(domain, "DOMAIN").domain_settings
    d.domain_type, d.resolution_max = "LIQUID", cells
    d.cache_directory, d.cache_type, d.cache_frame_start, d.cache_frame_end = str(cache), "ALL", 1, until
    for side in ("left", "right", "front", "back", "top"):   # what splashes out flies away; only the ground holds
        setattr(d, f"use_collision_border_{side}", False)
    d.use_collision_border_bottom = True
    d.use_fractions = False   # measured: with them a third of the milk is gone a second after it lands
    d.use_adaptive_timesteps, d.timesteps_max, d.cfl_condition = True, 16 if wild > 1 else 8 if wild else 4, 1 if wild > 1 else 1.5 if wild else 3   # 6 and 2 make the solver diverge and crash in a splash
    d.time_scale, d.flip_ratio = slow, .9
    d.use_mesh, d.mesh_scale, d.mesh_particle_radius = True, 2, 2.6
    d.mesh_smoothen_pos, d.mesh_smoothen_neg = 4, 4
    if thick:
        d.use_viscosity, d.viscosity_value = True, thick
    bpy.ops.object.select_all(action="DESELECT")
    domain.select_set(True)
    bpy.context.view_layer.objects.active = domain
    bpy.ops.fluid.bake_all()
    return domain


def _volume(domain):
    graph = bpy.context.evaluated_depsgraph_get()
    seen = domain.evaluated_get(graph)
    made = bmesh.new()
    made.from_mesh(seen.to_mesh())
    amount = abs(made.calc_volume()) if len(made.verts) > 8 else 0.0
    seen.to_mesh_clear()
    made.free()
    return amount


def _plunge(x, heavy, level, floor, inside, middle, fps, last, curves):
    """What falls into standing liquid is braked by it: heavy things sink slowly, light ones come back up and float.
    Returns (frame, place, speed, radius) of the hit, or None when it never gets there."""
    scene, path = bpy.context.scene, []
    for f in range(1, last + 1):
        scene.frame_set(f)
        path.append(x.matrix_world.copy())
    low, high = _box([x])
    half = (high.z - low.z) / 2
    hit = next((i for i, m in enumerate(path) if i and m.translation.z - half < level and math.dist(m.translation[:2], middle[:2]) < inside), None)
    if hit is None or path[0].translation.z - half < level:
        return None
    speed = (path[hit].translation - path[hit - 1].translation) * fps
    at, rest = path[hit].translation.copy(), level + half * (.9 - 1.8 * min(1, heavy)) if heavy < 1 else floor + half
    turn, size = path[hit].to_quaternion(), path[hit].to_scale()
    rows, go = [], speed.copy()
    for i, m in enumerate(path):
        if i > hit:   # the liquid takes most of the speed in a tenth of a second
            pull = Vector((0, 0, max(-1.2, min(1.2, (rest - at.z) * 3)) if heavy < 1 else -.9 * min(1.6, heavy) ** .5))
            go += (pull - go) * min(1, 9 / fps)
            at = at + go / fps
            if heavy >= 1 and at.z < rest:
                at.z, go = rest, Vector()
            out = Vector((at.x - middle.x, at.y - middle.y, 0))
            if out.length > max(.01, inside - half):
                at -= out * (1 - max(.01, inside - half) / out.length)
            rows.append([i + 1, *at, *turn])
        else:
            rows.append([i + 1, *m.translation, *m.to_quaternion()])
    x.parent = None
    x.scale = size
    physics._write(x, rows, curves)
    return hit + 1, Vector((path[hit].translation.x, path[hit].translation.y, level)), abs(speed.z), half


def _not_the_box(surface):
    """Until the first drop is there the solver has no surface, and Blender hands over the box it works in (8 corners): show nothing then."""
    g = bpy.data.node_groups.new("no liquid yet", "GeometryNodeTree")
    g.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    start, end, size = g.nodes.new("NodeGroupInput"), g.nodes.new("NodeGroupOutput"), g.nodes.new("GeometryNodeAttributeDomainSize")
    few, drop = g.nodes.new("ShaderNodeMath"), g.nodes.new("GeometryNodeDeleteGeometry")
    few.operation, few.inputs[1].default_value = "LESS_THAN", 9
    g.links.new(start.outputs[0], size.inputs[0])
    g.links.new(size.outputs["Point Count"], few.inputs[0])
    g.links.new(start.outputs[0], drop.inputs["Geometry"])
    g.links.new(few.outputs[0], drop.inputs["Selection"])
    g.links.new(drop.outputs[0], end.inputs[0])
    surface.modifiers.new("not the box", "NODES").node_group = g


def _hold_inside(surface, at, size, line, wall):
    """The drawn surface lies a little outside the liquid. Where it would come through a thin wall it is held in the middle of that wall."""
    g = bpy.data.node_groups.new("held inside", "GeometryNodeTree")
    g.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    link = g.links.new

    def sum_of(how, a, b=0.0):
        n = g.nodes.new("ShaderNodeMath")
        n.operation = how
        for slot, v in zip(n.inputs, (a, b)):
            if isinstance(v, (int, float)):
                slot.default_value = v
            else:
                link(v, slot)
        return n.outputs[0]

    start, end, move = g.nodes.new("NodeGroupInput"), g.nodes.new("NodeGroupOutput"), g.nodes.new("GeometryNodeSetPosition")
    axes, put, curve = g.nodes.new("ShaderNodeSeparateXYZ"), g.nodes.new("ShaderNodeCombineXYZ"), g.nodes.new("ShaderNodeFloatCurve")
    link(g.nodes.new("GeometryNodeInputPosition").outputs[0], axes.inputs[0])
    low, tall = line[0][1] + .5 * wall, line[-1][1]
    widest = max(r for r, _ in line)
    points = curve.mapping.curves[0].points
    for i in range(25):
        share = i / 24
        value = max(0.0, min(1.0, _reach(line, low + (tall - low) * share, .5 * wall) / widest))
        if i in (0, 24):
            points[0 if i == 0 else -1].location = (share, value)
        else:
            points.new(share, value)
    for spot in points:
        spot.handle_type = "VECTOR"
    curve.mapping.update()
    x, y = sum_of("SUBTRACT", axes.outputs[0], at.x), sum_of("SUBTRACT", axes.outputs[1], at.y)
    far = sum_of("MAXIMUM", sum_of("SQRT", sum_of("ADD", sum_of("MULTIPLY", x, x), sum_of("MULTIPLY", y, y))), 1e-5)
    height = sum_of("DIVIDE", sum_of("SUBTRACT", axes.outputs[2], at.z + low * size), (tall - low) * size)
    link(height, curve.inputs["Value"])
    room = sum_of("MULTIPLY", curve.outputs[0], widest * size)
    near = sum_of("MULTIPLY", sum_of("LESS_THAN", far, sum_of("ADD", room, 3 * wall * size)), sum_of("LESS_THAN", height, 1))   # what has really run over stays outside
    pull = sum_of("MINIMUM", sum_of("DIVIDE", room, far), 1)
    link(sum_of("ADD", sum_of("MULTIPLY", x, pull), at.x), put.inputs[0])
    link(sum_of("ADD", sum_of("MULTIPLY", y, pull), at.y), put.inputs[1])
    link(sum_of("MAXIMUM", axes.outputs[2], at.z + low * size), put.inputs[2])
    link(near, move.inputs["Selection"])
    link(start.outputs[0], move.inputs["Geometry"])
    link(put.outputs[0], move.inputs["Position"])
    link(move.outputs[0], end.inputs[0])
    surface.modifiers.new("held inside", "NODES").node_group = g


def _from_above(surface, at, low, high, goal, near):
    """Draw the straight part of the stream longer, so that it comes from above the picture. Simulating that height would take three times as long and look the same."""
    g = bpy.data.node_groups.new("stream from above", "GeometryNodeTree")
    g.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")

    def node(kind, **settings):
        n = g.nodes.new(kind)
        for k, v in settings.items():
            setattr(n, k, v)
        return n

    def sum_of(how, a, b):
        n = node("ShaderNodeMath", operation=how)
        for slot, v in zip(n.inputs, (a, b)):
            if isinstance(v, (int, float)):
                slot.default_value = v
            else:
                g.links.new(v, slot)
        return n.outputs[0]

    start, end, move = node("NodeGroupInput"), node("NodeGroupOutput"), node("GeometryNodeSetPosition")
    axes, lift = node("ShaderNodeSeparateXYZ"), node("ShaderNodeCombineXYZ")
    g.links.new(node("GeometryNodeInputPosition").outputs[0], axes.inputs[0])
    off = sum_of("ADD", sum_of("POWER", sum_of("SUBTRACT", axes.outputs[0], at.x), 2), sum_of("POWER", sum_of("SUBTRACT", axes.outputs[1], at.y), 2))
    above = sum_of("MAXIMUM", sum_of("SUBTRACT", axes.outputs[2], low), 0)
    g.links.new(sum_of("MULTIPLY", above, (goal - low) / max(1e-4, high - low) - 1), lift.inputs[2])
    g.links.new(sum_of("LESS_THAN", off, near * near), move.inputs["Selection"])
    g.links.new(start.outputs[0], move.inputs["Geometry"])
    g.links.new(lift.outputs[0], move.inputs["Offset"])
    g.links.new(move.outputs[0], end.inputs[0])
    surface.modifiers.new("from above", "NODES").node_group = g


def pour(job, name, o, order, built, fps, last, say, add, curves):
    """Simulate one liquid and give its surface to the object the scene already knows."""
    scene, began = bpy.context.scene, time.time()
    known = {n: x for n, x, _ in order}
    vessel = o.get("into") if o.get("into") in built else next((n for n, x, _ in order if x.get("type") in physics.PROFILES or x.get("type") == "lathe"), None)
    if vessel is None:
        raise ValueError(f"liquid {name} needs something to be poured into: add a cup, bowl, vase or lathe and name it in \"into\"")
    cup, place = known[vessel], built[vessel][0].matrix_world.copy()
    turned = cup.get("type") in physics.PROFILES or cup.get("type") == "lathe"
    size = sum(place.to_scale()) / 3
    bottom, top = _box(built[vessel][1])
    wide = max(top.x - bottom.x, top.y - bottom.y)
    middle = (bottom + top) / 2
    wall = num(cup.get("wall"), .035, .002, .5)
    thick = num(o.get("thick"), LIQUIDS[which(o)][5], 0, 5)
    start, end = num(o.get("from"), 0, 0, 3600), num(o.get("to"), 2, 0, 3600)
    poured = end > start and o.get("pour") is not False
    full, fill = num(o.get("full"), 0, 0, .95), num(o.get("fill"), .7, .05, .95)
    at = vec(o.get("at"), (middle.x, middle.y, top.z + .7 * wide))
    at.z = max(at.z, top.z + .15 * wide)
    rest = {n: _box(x) for n, (_, x) in built.items() if n not in (vessel, name) and known[n].get("type") not in ("floor", "cyc", "pour", "liquid", "steam", "scatter", "text") and x}

    def near(box, spot, reach):
        """Does this box come over a spot on the ground plan, within a reach?"""
        return all(box[0][i] < spot[i] + reach and box[1][i] > spot[i] - reach for i in (0, 1))

    # no height of its own counts unless it pours out of something that can be seen: a low source is simulated and the stream drawn longer
    from_far = poured and not o.get("exact") and not any(box[1].z > top.z + .1 * wide and near(box, at, .5 * wide) for box in rest.values())
    wanted = max(at.z, top.z + 2.8 * wide)
    if from_far:
        at.z = min(at.z, top.z + .7 * wide)
    until = max([1 + round(num(t, 0, 0, 3600) * fps) for t in job["only"]] or [last]) if isinstance(job.get("only"), list) else last
    until = min(last, max(until, 2)) if job["output"] == "film" else last
    slow = num(o.get("slow"), 1 if full else 1.3, .1, 3)   # a cup fills the screen but is small: small things move quicker
    hits = [(n, x) for n, x, _ in order if n not in (vessel, name) and (physics.kind_of(x) in ("fall", "solid") or x.get("keys") and x.get("splash")) and x.get("type") not in ("floor", "cyc", "pour", "liquid", "steam")
            and not (physics.kind_of(x) == "solid" and n in rest and (rest[n][1].z < bottom.z + .1 * (top.z - bottom.z) or not (near(rest[n], middle, wide / 2) or poured and near(rest[n], at, .2 * wide))))][:12]   # a coaster under the cup touches no liquid
    fine = CELLS.get(job.get("quality"), CELLS["good"])
    cell = wide / num(o.get("detail"), max(fine, 48) if hits else fine, 16, 128)   # a splash is all thin fingers
    roomy = (.45 if hits else .12) * wide
    low = Vector((bottom.x - roomy, bottom.y - roomy, bottom.z - .02 * wide))
    high = Vector((top.x + roomy, top.y + roomy, max(at.z + .17 * wide + 5 * cell if poured else 0, top.z + (.9 * wide if hits else .1 * wide))))
    if poured:
        low.x, low.y, high.x, high.y = min(low.x, at.x - .2 * wide), min(low.y, at.y - .2 * wide), max(high.x, at.x + .2 * wide), max(high.y, at.y + .2 * wide)
    asked = {k: v for k, v in o.items() if k not in ("material", "color", "clear", "light_up", "kind", "liquid")}
    others = [x for n, x in hits] + ([job.get("physics"), fps] if hits else [])
    key = hashlib.sha1(json.dumps([asked, thick, [cup.get(k) for k in ("type", "profile", "wall", "scale", "src")], [round(v, 4) for row in place for v in row], others, round(cell, 5), fps, 12], sort_keys=True, default=str).encode()).hexdigest()[:10]
    home = Path(job["blend"]).parent / "liquid"
    home.mkdir(parents=True, exist_ok=True)
    saved = next((f for f in sorted(home.glob(f"{key}-*.abc")) if int(f.stem.split("-")[1]) >= until), None)
    plunged = []
    if full and turned:   # before anything is saved: these new paths belong to the scene, not to the liquid
        line = _line(cup)
        level = place.translation.z + (line[0][1] + wall / 2 + (line[-1][1] - line[0][1] - wall / 2) * full) * size
        for n, x in hits:
            if physics.kind_of(x) == "fall" and len(built[n][1]) == 1 and built[n][1][0].type == "MESH":
                hit = _plunge(built[n][1][0], physics.stuff(x)[0], level, bottom.z + wall * size, _reach(line, (level - place.translation.z) / size, wall / 2) * size, middle, fps, last, curves)
                if hit:
                    plunged.append(hit)
    if saved is None:
        helpers, cache = [], Path(job["work"]) / f"liquid-{key}"
        bpy.context.preferences.edit.keyframe_new_interpolation_type = "CONSTANT"
        if turned:   # the same inside, but a wall thick enough that nothing slips through it
            shell = physics.turned({**cup, "outside": 3.2 * cell / size}, add, "liquid wall")
            shell.matrix_world = place
            walls = [shell]
            helpers.append(shell)
        else:
            walls = list(built[vessel][1])
        for x in walls:
            e = _fluid(x, "EFFECTOR").effector_settings
            e.surface_distance = 0 if turned else 1.0
        touched = [p for n, _ in hits for p in built[n][1] if p.type == "MESH"][:40]
        for x in touched:
            e = _fluid(x, "EFFECTOR").effector_settings
            e.subframes = 2
        line, source = _line(cup), None
        if full and turned:
            body = _body(line, wall / 2 + .3 * cell / size, full, add, "liquid standing")
            body.matrix_world = place
            f = _fluid(body, "FLOW").flow_settings
            f.flow_type, f.flow_behavior = "LIQUID", "GEOMETRY"
            helpers.append(body)
        for frame, where, hard, half in plunged:   # the crown: what the body pushes aside shoots up around it
            dice, force = random.Random(name), 1.5 * num(o.get("splash"), 1, 0, 2)
            jets = 16 if force else 0
            for k in range(jets):   # separate fingers, each a little different, opening outwards
                way = (k + dice.uniform(-.25, .25)) / jets * math.tau
                side, lift = Vector((math.cos(way), math.sin(way), 0)), dice.uniform(.75, 1.25) * (1.15 if k % 2 else .8)
                bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=8, radius=1.05 * cell, location=where + side * (half + .6 * cell))
                jet = bpy.context.object
                f = _fluid(jet, "FLOW").flow_settings
                f.flow_type, f.flow_behavior, f.use_initial_velocity = "LIQUID", "INFLOW", True
                f.velocity_coord = side * .2 * hard * force + Vector((0, 0, .5 * hard * force * lift))
                for at_, on in ((1, False), (frame, True), (frame + 2, False)):
                    f.use_inflow = on
                    f.keyframe_insert("use_inflow", frame=at_)
                helpers.append(jet)
        if poured:
            space = _room(line, wall / 2, fill) * size ** 3 if turned else .35 * wide ** 2 * (top.z - bottom.z) * fill
            space = max(.02 * space, space - (_room(line, wall / 2, full) * size ** 3 if full and turned else 0))
            speed = num(o.get("speed"), 1.6 if thick > .05 else 2.2, .2, 12)
            stop = max(start + .3 * (end - start), end - LAG)
            flow = space / (math.pi * 2.4 * slow * (stop - start + LAG))
            slim = max(1.5 * cell, min(num(o.get("width"), 0, 0, 5) / 2 or .05 * wide, .17 * wide) - .6 * cell)   # the drawn surface lies a little outside the source
            if not o.get("speed") and thick <= .05:   # a thin stream that runs faster fills the cup in the same time
                speed = max(speed, min(2.4 * speed, flow / slim ** 2))
            spout = min(.17 * wide, max(slim, math.sqrt(flow / speed)))
            if o.get("width"):   # a stream too thin to fill the cup in time is made wide enough, unless it must stay as it is
                spout = num(o.get("width"), 0, 0, 5) / 2 if o.get("exact") else max(num(o.get("width"), 0, 0, 5) / 2, spout)
            bpy.ops.mesh.primitive_uv_sphere_add(radius=max(1.5 * cell, spout), location=at)
            source = bpy.context.object
            f = _fluid(source, "FLOW").flow_settings
            f.flow_type, f.flow_behavior, f.use_initial_velocity, f.velocity_coord = "LIQUID", "INFLOW", True, (0, 0, -speed)
            for t, on in ((0, start <= 0), (start, True), (stop, False)):
                f.use_inflow = on
                f.keyframe_insert("use_inflow", frame=1 + round(t * fps))
            helpers.append(source)
        bpy.context.preferences.edit.keyframe_new_interpolation_type = "BEZIER"
        cells = int(min(256, max(high - low) / cell))
        say("step-words", f"Simulating the {which(o)}")
        domain = _bake((low, high), cells, until, cache, thick, slow, 2 if job.get("calm") else int(bool(plunged)))
        scene.frame_set(until)
        amount = _volume(domain)
        bpy.ops.object.select_all(action="DESELECT")
        domain.select_set(True)
        bpy.context.view_layer.objects.active = domain
        domain.name, domain.data.name = "liquid", "surface"   # its address in the saved file
        saved = home / f"{key}-{until}.abc"
        bpy.ops.wm.alembic_export(filepath=str(saved), start=1, end=until, selected=True, flatten=True, uvs=False, normals=False, face_sets=False, evaluation_mode="RENDER", use_instancing=False, export_custom_properties=False)
        bpy.data.objects.remove(domain)
        for x in helpers:
            bpy.data.objects.remove(x)
        for x in [*touched, *([] if turned else walls)]:
            for m in [m for m in x.modifiers if m.type == "FLUID"]:
                x.modifiers.remove(m)
        import shutil
        shutil.rmtree(cache, ignore_errors=True)
        for old in sorted(home.glob("*.abc"), key=lambda f: f.stat().st_mtime)[:-6]:
            old.unlink()
        whole = _room(line, wall / 2, 1) * size ** 3 if turned else 0
        found = {"seconds": round(time.time() - began, 1), "cells": cells, "frames": until, "volume": round(amount, 3), **({"filled": round(amount / whole, 2)} if whole else {})}
        say("liquid", json.dumps(found))
        if until >= (1 + end * fps if poured else 2) and whole and amount < .25 * whole * (fill if poured else full):
            say("note", f"{name}: little of the {which(o)} stayed in the {vessel}. Check that \"at\" is above its opening, or ask for more \"detail\".")
    surface = built[name][0]
    surface.parent = None   # the simulation is already in the scene's own places: "at" says where it pours from and must not move it again
    surface.animation_data_clear()
    surface.matrix_world = Matrix()
    bpy.ops.cachefile.open(filepath=str(saved))
    file = next(c for c in bpy.data.cache_files if Path(bpy.path.abspath(c.filepath)).name == saved.name)
    m = surface.modifiers.new("liquid", "MESH_SEQUENCE_CACHE")
    m.cache_file = file
    m.object_path = "/liquid/surface"
    _not_the_box(surface)
    m = surface.modifiers.new("calm", "SMOOTH")   # irons out the pits the grid leaves
    m.factor, m.iterations = .5, 4
    if from_far and not hits:
        _from_above(surface, at, top.z + .4 * wide, at.z + .1 * wide, wanted, .3 * wide)
    push = surface.modifiers.new("touch the glass", "DISPLACE")   # no thin line of air between the liquid and the wall
    push.strength, push.mid_level = num(o.get("touch"), .2 * cell + .2 * wall * size, 0, 1), 0
    if turned and place.to_quaternion().angle < .01:
        _hold_inside(surface, place.translation, size, _line(cup), wall)
    return surface
