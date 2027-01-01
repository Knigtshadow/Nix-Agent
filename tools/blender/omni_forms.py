"""Runs inside Blender: turns one layer of a picture into a closed, rounded 3D form that carries the picture's own colour.

The outline follows the cutout between pixels (marching squares), the front bulges by the height map, the back is a flatter copy,
and both share the outline, so the form is solid: it can be lit, turned, cut and exploded like anything else.
"""
import bpy
import numpy as np


def _pixels(path, channel, data=True):
    image = bpy.data.images.load(path, check_existing=False)
    if data:
        image.colorspace_settings.name = "Non-Color"
    w, h = image.size
    flat = np.empty(w * h * 4, np.float32)
    image.pixels.foreach_get(flat)
    bpy.data.images.remove(image)
    return flat.reshape(h, w, 4)[..., channel]   # the first row is the bottom one


def _smaller(a, k):
    h, w = (a.shape[0] + k - 1) // k * k, (a.shape[1] + k - 1) // k * k
    a = np.pad(a, ((0, h - a.shape[0]), (0, w - a.shape[1])))
    return a.reshape(h // k, k, w // k, k).mean((1, 3))


# corners of a cell: 0 low left, 1 low right, 2 high right, 3 high left; edges 4 bottom, 5 right, 6 top, 7 left. Each face runs left round.
CASES = {1: [(0, 4, 7)], 2: [(4, 1, 5)], 3: [(0, 1, 5, 7)], 4: [(5, 2, 6)], 5: [(0, 4, 7), (5, 2, 6)], 6: [(4, 1, 2, 6)], 7: [(0, 1, 2, 6, 7)],
         8: [(7, 6, 3)], 9: [(0, 4, 6, 3)], 10: [(4, 1, 5), (7, 6, 3)], 11: [(0, 1, 5, 6, 3)], 12: [(7, 5, 2, 3)], 13: [(0, 4, 5, 2, 3)], 14: [(4, 1, 2, 3, 7)], 15: [(0, 1, 2, 3)]}


def outline(alpha, height):
    """(x, y, height) of every point, the faces, and which points lie on the outline."""
    a, z = np.pad(alpha, 1), np.pad(height, 1)
    h, w = a.shape
    a = np.where(np.abs(a - .5) < 1e-3, .501, a)
    inside = a > .5
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    number, points, count = {}, [], 0
    number["c"] = np.full((h, w), -1)
    number["c"][inside] = np.arange(inside.sum())
    points.append(np.stack([xs[inside], ys[inside], z[inside]], 1))
    count = int(inside.sum())
    for key, one, two, step in (("x", (slice(None), slice(None, -1)), (slice(None), slice(1, None)), (1, 0)), ("y", (slice(None, -1), slice(None)), (slice(1, None), slice(None)), (0, 1))):
        crossed = inside[one] != inside[two]
        share = np.clip((.5 - a[one][crossed]) / (a[two][crossed] - a[one][crossed]), .02, .98)
        number[key] = np.full(crossed.shape, -1)
        number[key][crossed] = np.arange(crossed.sum()) + count
        points.append(np.stack([xs[one][crossed] + share * step[0], ys[one][crossed] + share * step[1], np.zeros(int(crossed.sum()), np.float32)], 1))
        count += int(crossed.sum())
    c, x, y = number["c"], number["x"], number["y"]
    corner = [c[:-1, :-1], c[:-1, 1:], c[1:, 1:], c[1:, :-1], x[:-1], y[:, 1:], x[1:], y[:, :-1]]
    shape = inside[:-1, :-1] + 2 * inside[:-1, 1:] + 4 * inside[1:, 1:] + 8 * inside[1:, :-1]
    faces = []
    for case, polygons in CASES.items():
        here = shape == case
        if here.any():
            faces += [np.stack([corner[i][here] for i in p], 1) for p in polygons]
    return np.concatenate(points), faces, int(inside.sum())


def form(maps, add, depth=.5, back=.45, cells=320, name="form"):
    """maps: {"color","height",...} paths. The longer side is 1 unit; it stands up and faces the front."""
    alpha, height = _pixels(maps["color"], 3), _pixels(maps["height"], 0)
    h, w = alpha.shape
    k = max(1, round(max(h, w) / (cells * min(2.4, (.5 / max(.02, float((alpha > .5).mean()))) ** .5))))   # thin shapes get a finer grid
    small, tall = _smaller(alpha, k), _smaller(height, k)
    for _ in range(max(1, round(max(small.shape) / 180))):   # calm the steps between pixels, without letting the outside pull the edge down
        seen, raised = np.pad(small, 1), np.pad(tall * small, 1)
        near = [(slice(y, y + tall.shape[0]), slice(x, x + tall.shape[1])) for y in range(3) for x in range(3)]
        tall = np.where(small > .02, sum(raised[n] for n in near) / np.maximum(sum(seen[n] for n in near), 1e-3), 0)
    points, faces, solid = outline(small, tall)
    if solid < 8:
        raise ValueError("this layer is too small to build")
    x, y, z = ((points[:, 0] - .5) * k), ((points[:, 1] - .5) * k), points[:, 2]   # back to pixels, past the padding
    long, n = max(h, w), len(points)
    front = np.stack([(x - w / 2) / long, -z * depth / 2, (y - h / 2) / long], 1)
    behind = front[:solid] * (1, -back, 1)
    turned = np.concatenate([np.arange(solid) + n, np.arange(solid, n)])   # the back has its own points, but shares the outline
    loops, sizes = [], []
    for f in faces:
        loops += [f.ravel(), turned[f][:, ::-1].ravel()]
        sizes += [np.full(len(f) * 2, f.shape[1])]
    loops, sizes = np.concatenate(loops), np.concatenate(sizes)
    mesh = bpy.data.meshes.new(name)
    everything = np.concatenate([front, behind]).astype(np.float32)
    mesh.vertices.add(len(everything))
    mesh.vertices.foreach_set("co", everything.ravel())
    mesh.loops.add(len(loops))
    mesh.loops.foreach_set("vertex_index", loops.astype(np.int32))
    mesh.polygons.add(len(sizes))
    mesh.polygons.foreach_set("loop_start", np.concatenate([[0], np.cumsum(sizes)[:-1]]).astype(np.int32))
    mesh.polygons.foreach_set("use_smooth", np.ones(len(sizes), bool))
    mesh.update(calc_edges=True)
    flat = np.stack([x / w, y / h], 1)
    flat = np.concatenate([flat, flat[:solid]])
    mesh.uv_layers.new(name="UVMap").data.foreach_set("uv", flat[loops].astype(np.float32).ravel())
    mesh.validate()
    return add(mesh, name)


def bends(made, o, keys, number):
    """Shape keys that bring a form to life: flap (wings, leaves, cloth) and sway (hair, tails, flames)."""
    k = o.get("keys") if isinstance(o.get("keys"), dict) else {}
    asked = [n for n in ("flap", "sway") if isinstance(k.get(n), list)]
    if not asked or made.type != "MESH":
        return
    made.shape_key_add(name="rest")
    rest = np.empty(len(made.data.vertices) * 3, np.float32)
    made.data.vertices.foreach_get("co", rest)
    rest = rest.reshape(-1, 3)
    for n in asked:
        moved, x, z = rest.copy(), rest[:, 0], rest[:, 2]
        if n == "flap":   # both sides swing forward around the middle, the tips most
            turn = np.sign(x) * np.minimum(1.1, np.abs(x) * 2.2)
            moved[:, 0], moved[:, 1] = x * np.cos(turn), rest[:, 1] - np.abs(x * np.sin(turn))
        else:   # held at the top, swinging at the bottom
            loose = np.clip(.5 - z, 0, 1)
            moved[:, 0] = x + .22 * loose ** 2 * np.cos(loose * 2.2)
        block = made.shape_key_add(name=n)
        block.slider_min, block.slider_max = -2, 2
        block.data.foreach_set("co", moved.ravel())
        keys(block, "value", k[n], lambda v: number(v, 0, -2, 2))
