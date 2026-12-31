"""Shared by Orion's Blender scripts: pictures and files into meshes, and meshes into the studio's model file. Runs inside Blender."""
import json
import math

import bpy
import numpy as np

job = {}   # the script that uses this fills it in


def pixels(path):
    image = bpy.data.images.load(path)
    w, h = image.size
    data = np.empty(w * h * 4, dtype=np.float32)
    image.pixels.foreach_get(data)
    return image, data.reshape(h, w, 4)   # row 0 is the bottom


def shrink(array, limit):
    step = max(1, math.ceil(max(array.shape[:2]) / limit))
    h, w = array.shape[0] // step * step, array.shape[1] // step * step
    return array[:h, :w].reshape(h // step, step, w // step, step, -1).mean(axis=(1, 3))


def cutout(rgba):
    """How solid each pixel is: the picture's own transparency, or its difference from a plain border."""
    if rgba[..., 3].min() < 0.9:
        return rgba[..., 3], True
    rgb = rgba[..., :3]
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    paper = np.median(border, axis=0)
    if np.abs(border - paper).max(axis=1).mean() > 0.12:   # a photo: no plain background to remove
        return np.ones(rgb.shape[:2], dtype=np.float32), False
    return np.clip(np.linalg.norm(rgb - paper, axis=2) * 4, 0, 1), True


def outlines(mask):
    """Closed outlines around the solid parts, by marching squares, in pixel units."""
    m = np.pad(mask, 1)
    links = {}
    solid = m > 0.5

    def cross(a, b):
        return float((0.5 - a) / (b - a)) if a != b else 0.5

    for y, x in zip(*np.nonzero(solid[:-1, :-1] | solid[1:, :-1] | solid[:-1, 1:] | solid[1:, 1:])):
        a, b, c, d = m[y, x], m[y, x + 1], m[y + 1, x + 1], m[y + 1, x]
        case = (a > .5) | (b > .5) << 1 | (c > .5) << 2 | (d > .5) << 3
        if case in (0, 15):
            continue
        bottom, right = ((x, y, 0), (x + cross(a, b), y)), ((x + 1, y, 1), (x + 1, y + cross(b, c)))
        top, left = ((x, y + 1, 0), (x + cross(d, c), y + 1)), ((x, y, 1), (x, y + cross(a, d)))
        # solid side always on the left, so every cut has exactly one next cut
        for start, end in {1: [(bottom, left)], 2: [(right, bottom)], 3: [(right, left)], 4: [(top, right)], 5: [(bottom, right), (top, left)],
                           6: [(top, bottom)], 7: [(top, left)], 8: [(left, top)], 9: [(bottom, top)], 10: [(left, bottom), (right, top)],
                           11: [(right, top)], 12: [(left, right)], 13: [(bottom, right)], 14: [(left, bottom)]}[int(case)]:
            links[start[0]] = (start[1], end[0])
    loops = []
    while links:
        key, points = next(iter(links)), []
        while key in links:
            at, key = links.pop(key)
            points.append((at[0] - 1, at[1] - 1))
        if len(points) >= 8:
            loops.append(np.array(points))
    return loops


def simplify(points, slack):
    """Fewer points on straight runs (Douglas-Peucker on a closed line)."""
    far = int(np.argmax(np.linalg.norm(points - points[0], axis=1)))
    keep = {0, far}
    work = [(0, far), (far, len(points))]
    ring = np.vstack([points, points[:1]])
    while work:
        a, b = work.pop()
        if b - a < 2:
            continue
        line = ring[b] - ring[a]
        size = np.linalg.norm(line) or 1
        off = np.abs(np.cross(line, ring[a + 1:b] - ring[a])) / size
        i = int(np.argmax(off))
        if off[i] > slack:
            keep.add(a + 1 + i)
            work += [(a, a + 1 + i), (a + 1 + i, b)]
    return points[sorted(keep)]


def area(p):
    return abs(np.dot(p[:, 0], np.roll(p[:, 1], -1)) - np.dot(p[:, 1], np.roll(p[:, 0], -1))) / 2


def add(mesh, name="shape"):
    made = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(made)
    return made


def extrude():
    image, full = pixels(job["src"])
    small = shrink(full, 360)
    mask, has_shape = cutout(small)
    h, w = mask.shape
    unit = max(w, h)
    loops = [p for p in outlines(mask) if area(p) > w * h * 0.0004]
    if not loops:
        raise ValueError("no shape found in this picture")
    curve = bpy.data.curves.new("outline", "CURVE")
    curve.dimensions, curve.fill_mode = "2D", "BOTH"
    curve.extrude, curve.bevel_depth, curve.bevel_resolution = job["depth"] / 2, job["bevel"], 3
    curve.offset = -job["bevel"]
    for loop in loops:
        loop = simplify(loop, 0.45)
        if len(loop) < 3:
            continue
        spline = curve.splines.new("POLY")
        spline.points.add(len(loop) - 1)
        for point, (x, y) in zip(spline.points, loop):
            point.co = ((x + .5 - w / 2) / unit, (y + .5 - h / 2) / unit, 0, 1)
        spline.use_cyclic_u = True
    outline = add(curve)
    mesh = bpy.data.meshes.new_from_object(outline.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    bpy.data.objects.remove(outline)
    made = add(mesh)
    uv = mesh.uv_layers.new(name="UVMap") if not mesh.uv_layers else mesh.uv_layers[0]
    for corner in mesh.loops:   # the picture is projected straight through, so sides carry the edge colour
        x, y, _ = mesh.vertices[corner.vertex_index].co
        uv.data[corner.index].uv = (x * unit / w * .985 + .5, y * unit / h * .985 + .5)
    paint(mesh, image, full)
    return [made]


def relief():
    """A photo pushed out by its own light and dark, like a carved panel."""
    image, full = pixels(job["src"])
    small = shrink(full, 160)
    h, w = small.shape[:2]
    unit = max(w, h)
    light = small[..., :3] @ np.array([.3, .59, .11])
    for _ in range(3):   # smooth, so film grain does not become spikes
        p = np.pad(light, 1, mode="edge")
        light = (p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:] + 4 * light) / 8
    light = (light - light.min()) / max(float(np.ptp(light)), 1e-6)
    verts = [((x + .5 - w / 2) / unit, (y + .5 - h / 2) / unit, float(light[y, x]) * job["depth"]) for y in range(h) for x in range(w)]
    faces = [(y * w + x, y * w + x + 1, (y + 1) * w + x + 1, (y + 1) * w + x) for y in range(h - 1) for x in range(w - 1)]
    mesh = bpy.data.meshes.new("relief")
    mesh.from_pydata(verts, [], faces)
    uv = mesh.uv_layers.new(name="UVMap")
    for corner in mesh.loops:
        i = corner.vertex_index
        uv.data[corner.index].uv = ((i % w + .5) / w, (i // w + .5) / h)
    made = add(mesh)
    for polygon in mesh.polygons:
        polygon.use_smooth = True
    paint(mesh, image, full)
    return [made]


def filled(rgb, weight):
    """Spread the picture's own colours into its transparent parts, so the sides of a cut-out are never see-through."""
    h, w = weight.shape
    if min(h, w) < 2:
        return np.broadcast_to((rgb * weight[..., None]).sum((0, 1)) / max(float(weight.sum()), 1e-6), rgb.shape)
    p, k = np.pad(rgb * weight[..., None], ((0, h % 2), (0, w % 2), (0, 0))), np.pad(weight, ((0, h % 2), (0, w % 2)))
    total = lambda a: a[::2, ::2] + a[1::2, ::2] + a[::2, 1::2] + a[1::2, 1::2]
    much = total(k)
    small = filled(total(p) / np.maximum(much, 1e-6)[..., None], np.minimum(much, 1))
    under = small.repeat(2, 0).repeat(2, 1)[:h, :w]
    return rgb * weight[..., None] + under * (1 - weight[..., None])


def paint(mesh, image, full):
    if full[..., 3].min() < .999:
        h, w = full.shape[:2]
        solid = np.ones_like(full)
        solid[..., :3] = filled(full[..., :3], np.clip(full[..., 3], 0, 1))
        image = bpy.data.images.new("picture", w, h)
        image.pixels.foreach_set(solid.ravel())
        image.pack()
    material = bpy.data.materials.new("picture")
    material.use_nodes = True
    nodes = material.node_tree
    texture = nodes.nodes.new("ShaderNodeTexImage")
    texture.image = image
    shader = next(n for n in nodes.nodes if n.type == "BSDF_PRINCIPLED")
    nodes.links.new(texture.outputs["Color"], shader.inputs["Base Color"])
    mesh.materials.clear()
    mesh.materials.append(material)


def bring_in():
    path = job["src"]
    kind = path.lower().rsplit(".", 1)[-1]
    if kind in ("glb", "gltf"):
        bpy.ops.import_scene.gltf(filepath=path)
    elif kind == "obj":
        bpy.ops.wm.obj_import(filepath=path)
    elif kind == "stl":
        bpy.ops.wm.stl_import(filepath=path)
    elif kind == "fbx":
        bpy.ops.import_scene.fbx(filepath=path)
    else:
        raise ValueError("3D files can be glb, gltf, obj, stl or fbx")
    return [o for o in bpy.context.scene.objects if o.type == "MESH"]


def look(material, folder):
    """A material's colour, and its picture if it has one."""
    out = {"color": [.8, .8, .8], "tex": "", "metal": 0.0, "rough": .45, "glow": [0, 0, 0], "clear": 0.0}
    if not material:
        return out
    out["color"] = list(material.diffuse_color)[:3]
    for node in material.node_tree.nodes if material.node_tree else []:
        if node.type == "BSDF_PRINCIPLED":
            slot = node.inputs["Base Color"]
            out["color"] = list(slot.default_value)[:3]
            power = min(6.0, node.inputs["Emission Strength"].default_value)
            ramp = slot.links[0].from_node if slot.links and slot.links[0].from_node.type == "VALTORGB" else None
            if ramp:   # a blend of two colours: the live view shows the middle
                out["color"] = [sum(e.color[i] for e in ramp.color_ramp.elements) / len(ramp.color_ramp.elements) for i in range(3)]
            tint = out["color"] if ramp else list(node.inputs["Emission Color"].default_value)[:3]
            out.update(metal=round(node.inputs["Metallic"].default_value, 3), rough=round(node.inputs["Roughness"].default_value, 3),
                       glow=[round(c * power, 3) for c in tint], clear=round(node.inputs["Transmission Weight"].default_value, 3))
            source = slot.links[0].from_node if slot.links else None
            if source and source.type == "TEX_IMAGE" and source.image:
                name = f"{job['name']}-{len(textures)}.png"
                if source.image.name not in textures:
                    copy = source.image.copy()
                    biggest = max(copy.size)
                    if biggest > 1024:
                        copy.scale(max(1, copy.size[0] * 1024 // biggest), max(1, copy.size[1] * 1024 // biggest))
                    copy.filepath_raw, copy.file_format = f"{folder}/{name}", "PNG"
                    copy.save()
                    textures[source.image.name] = name
                out["tex"], out["color"] = textures[source.image.name], [1, 1, 1]
    return out


textures = {}


def write(objects, upright):
    """All the meshes as one model file for the studio. upright: the scene uses Blender's up (z); the studio's up is y."""
    groups = {}
    graph = bpy.context.evaluated_depsgraph_get()
    most = job.get("budget", 60000)
    dense = [o for o in objects if len(o.data.polygons) > 400]   # small parts keep their exact shape
    total = sum(len(o.data.polygons) for o in objects)
    heavy = sum(len(o.data.polygons) for o in dense)
    if total > most:   # keep the live view smooth
        for item in dense:
            item.modifiers.new("lighter", "DECIMATE").ratio = max(.08, (most - (total - heavy)) / heavy)
    graph = bpy.context.evaluated_depsgraph_get()
    for item in objects:
        mesh = item.evaluated_get(graph).to_mesh()
        mesh.transform(item.matrix_world)
        if item.matrix_world.determinant() < 0:
            mesh.flip_normals()
        mesh.calc_loop_triangles()
        uv = mesh.uv_layers.active
        normals = mesh.corner_normals
        for triangle in mesh.loop_triangles:
            slot = item.material_slots[triangle.material_index].material if triangle.material_index < len(item.material_slots) else None
            group = groups.setdefault((slot.name if slot else "", item.get("part", "")), {"material": slot, "part": item.get("part", ""), "way": item.get("way"), "hinge": item.get("hinge"), "p": [], "n": [], "u": []})
            for corner in triangle.loops:
                x, y, z = mesh.vertices[mesh.loops[corner].vertex_index].co
                a, b, c = normals[corner].vector
                if upright:
                    x, y, z, a, b, c = x, z, -y, a, c, -b
                group["p"] += (x, y, z)
                group["n"] += (a, b, c)
                group["u"] += tuple(uv.data[corner].uv) if uv else (0, 0)
    points = np.concatenate([np.array(g["p"]).reshape(-1, 3) for g in groups.values()])
    low, high = points.min(axis=0), points.max(axis=0)
    middle, size = (low + high) / 2, float((high - low).max()) or 1
    folder = job["out"].rsplit("/", 1)[0]
    parts = []
    for group in groups.values():
        p = (np.array(group["p"]).reshape(-1, 3) - middle) / size
        turned = lambda v: [v[0], v[2], -v[1]] if upright else list(v)
        more = {"name": group["part"]} if group["part"] else {}
        if group["way"]:   # which way this part goes in an exploded view
            more["way"] = [round(v / size, 4) for v in turned(group["way"])]
        if group["hinge"]:   # [a point on the axis, the turn when it is open]
            h = list(group["hinge"])
            more["hinge"] = [[round(float(v), 4) for v in (np.array(turned(h[:3])) - middle) / size], [round(v, 4) for v in turned(h[3:])]]
        parts.append({**look(group["material"], folder), **more, "p": np.round(p, 4).ravel().tolist(),
                      "n": np.round(group["n"], 3).tolist(), "u": np.round(group["u"], 4).tolist()})
    json.dump({"parts": parts, "box": np.round((high - low) / size, 4).tolist(), "triangles": sum(len(p["p"]) // 9 for p in parts)},
              open(job["out"], "w"), separators=(",", ":"))
