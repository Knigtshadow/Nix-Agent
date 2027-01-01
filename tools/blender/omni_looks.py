"""Runs inside Blender: high-end materials, light sets, rooms to reflect and the finish of a picture.

build(m, name, job, size) makes one material from LOOKS. Everything is worked out by Blender itself (no texture files), unless the
material carries `maps` taken from a picture, in which case the picture gives the colour and the look gives the surface.
"""
import os

import bpy

# colour, second colour, metallic, roughness, then what makes the surface special
LOOKS = {
    "chrome": ("#f4f6f8", None, 1, .03, {}),
    "steel": ("#b9bec6", None, 1, .24, {"wear": .8}),
    "gunmetal": ("#3b4048", None, 1, .3, {"wear": .6}),
    "titanium": ("#8d8a88", None, 1, .34, {"wear": .5}),
    "satin_gold": ("#f2b65a", None, 1, .27, {"wear": .4}),
    "rose_gold": ("#e8a28c", None, 1, .22, {"wear": .4}),
    "copper": ("#d9805a", None, 1, .24, {"wear": .9}),
    "bronze": ("#8a6239", "#3f5a4a", 1, .36, {"pattern": "patina"}),
    "anodized": ("#3b6eb5", None, 1, .33, {"coat": (.25, .25), "pattern": "micro"}),
    "hammered": ("#d8b071", None, 1, .2, {"pattern": "hammered"}),
    "liquid_metal": ("#c9ccd4", None, 1, .05, {"film": (420, 1.5), "pattern": "ripple"}),
    "crystal": ("#f7fbff", None, 0, .0, {"glass": 1.52}),
    "ice": ("#dff1ff", None, 0, .12, {"glass": 1.31, "pattern": "frost"}),
    "smoked_glass": ("#4a4f5a", None, 0, .03, {"glass": 1.48}),
    "obsidian": ("#07080b", None, 0, .05, {"coat": (1, .01), "wear": .5}),
    "car_paint": ("#b3122b", None, .55, .34, {"coat": (1, .02), "pattern": "flakes"}),
    "lacquer": ("#111318", None, 0, .28, {"coat": (1, .03)}),
    "enamel": ("#2857c9", None, 0, .36, {"coat": (.8, .06)}),
    "pearl": ("#f3ece6", None, .15, .22, {"coat": (.7, .05), "film": (380, 1.45), "glow_in": (.15, "#ffd9c8", .1)}),
    "iridescent": ("#a9a4c8", None, .9, .14, {"film": (520, 1.8), "coat": (.5, .04)}),
    "ceramic": ("#f1efe9", None, 0, .16, {"coat": (.9, .03), "glow_in": (.08, "#ffe7d6", .06)}),
    "clay": ("#c98a6b", None, 0, .86, {"pattern": "clay"}),
    "wax": ("#f2d2a2", None, 0, .42, {"glow_in": (.45, "#ffcaa0", .16)}),
    "jade": ("#4f9a78", "#a9d8bd", 0, .18, {"glow_in": (.7, "#9fe0b8", .3), "coat": (.5, .05), "pattern": "marble"}),
    "silicone": ("#f2f2f4", None, 0, .55, {"glow_in": (.25, "#ffffff", .12)}),
    "rubber": ("#17181a", None, 0, .78, {"pattern": "micro"}),
    "velvet": ("#5b1230", None, 0, .95, {"sheen": (1, .35), "pattern": "micro"}),
    "fabric": ("#8b8f98", None, 0, .9, {"sheen": (.5, .5), "pattern": "weave"}),
    "leather": ("#4a2c1d", None, 0, .46, {"pattern": "leather", "coat": (.12, .4)}),
    "carbon": ("#101215", "#2c3036", .2, .32, {"coat": (1, .02), "pattern": "carbon"}),
    "marble": ("#f2f0ec", "#6d6f76", 0, .14, {"pattern": "marble", "coat": (.6, .03), "glow_in": (.06, "#ffffff", .08)}),
    "concrete": ("#8f8f8c", "#6b6b69", 0, .88, {"pattern": "stone"}),
    "wood": ("#8a5a34", "#4c2c16", 0, .42, {"pattern": "wood", "coat": (.35, .12)}),
    "wet_floor": ("#08090c", None, 0, .22, {"pattern": "puddles", "coat": (.6, .02)}),
}


def rgb(value, fallback="#cccccc"):
    text = str(value or fallback).lstrip("#")
    parts = [int(text[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in parts]


def number(value, fallback, low, high):
    return min(high, max(low, float(value))) if isinstance(value, (int, float)) and not isinstance(value, bool) else fallback


class Graph:
    """Short words for Blender's node trees."""

    def __init__(self, tree):
        self.tree = tree

    def add(self, kind, inputs=None, **settings):
        node = self.tree.nodes.new("ShaderNode" + kind)
        for key, value in settings.items():
            setattr(node, key, value)
        for key, value in (inputs or {}).items():
            self.put(node.inputs[key], value)
        return node

    def put(self, slot, value):
        if isinstance(value, bpy.types.NodeSocket):
            self.tree.links.new(value, slot)
        elif value is not None:
            slot.default_value = value

    def math(self, what, a, b=None, c=None):
        node = self.add("Math", operation=what)
        for i, v in enumerate((a, b, c)):
            self.put(node.inputs[i], v)
        return node.outputs[0]

    def span(self, value, low, high, start=0.0, end=1.0):
        return self.add("MapRange", {"Value": value, "From Min": start, "From Max": end, "To Min": low, "To Max": high}).outputs["Result"]

    def noise(self, where, scale, detail=4.0, distort=0.0, rough=.5):
        return self.add("TexNoise", {"Vector": where, "Scale": scale, "Detail": detail, "Distortion": distort, "Roughness": rough}).outputs["Fac"]

    def blend(self, share, a, b):
        ramp = self.add("ValToRGB", {"Fac": share})
        ramp.color_ramp.elements[0].color, ramp.color_ramp.elements[1].color = a, b
        return ramp

    def bump(self, height, strength, distance=.01, under=None):
        node = self.add("Bump", {"Strength": strength, "Distance": distance, "Height": height})
        if under is not None:
            self.put(node.inputs["Normal"], under)
        return node.outputs[0]


def picture(path, data=False):
    image = bpy.data.images.load(path, check_existing=True)
    if data:
        image.colorspace_settings.name = "Non-Color"
    return image


def _pattern(g, kind, where, colour, second, rough, flat, boards=False):
    """(colour, roughness, normal): what the named pattern changes. flat: coordinates as seen from the front."""
    normal = None
    if kind == "micro":
        normal = g.bump(g.noise(where, 160, 2), .12, .004)
    elif kind == "flakes":   # every flake is a tiny mirror with its own tilt, under the clear coat
        cells = g.add("TexVoronoi", {"Vector": where, "Scale": 210})
        tilt = g.add("VectorMath", {0: cells.outputs["Color"], 1: (.5, .5, .5)}, operation="SUBTRACT").outputs[0]
        tilt = g.add("VectorMath", {0: tilt, "Scale": .34}, operation="SCALE").outputs[0]
        mixed = g.add("VectorMath", {0: g.add("NewGeometry").outputs["Normal"], 1: tilt}, operation="ADD").outputs[0]
        normal = g.add("VectorMath", {0: mixed}, operation="NORMALIZE").outputs[0]
    elif kind == "hammered":
        normal = g.bump(g.add("TexVoronoi", {"Vector": where, "Scale": 9, "Smoothness": .7}, feature="SMOOTH_F1").outputs["Distance"], .55, .06)
    elif kind == "ripple":
        normal = g.bump(g.noise(where, 1.6, 1, 1.4), .8, .12)
    elif kind == "frost":
        normal = g.bump(g.noise(where, 7, 8, .6), .35, .03)
        rough = g.span(g.noise(where, 3, 6), .02, .4, .35, .65)
    elif kind == "patina":
        share = g.span(g.noise(where, 3.2, 9, .5, .62), 0, 1, .52, .66)
        colour, rough = g.blend(share, colour, second).outputs[0], g.span(share, rough, .75)
        normal = g.bump(g.noise(where, 24, 6), .18, .01)
    elif kind == "marble":
        bent = g.noise(where, 1.5, 10, 2.2, .6)
        vein = g.math("ABSOLUTE", g.math("SUBTRACT", bent, .5))   # thin lines where the noise crosses its middle
        ramp = g.blend(vein, second, colour)
        ramp.color_ramp.elements[1].position = .085
        ramp.color_ramp.elements.new(.022).color = [a * .55 + b * .45 for a, b in zip(second, colour)]
        colour = ramp.outputs[0]
    elif kind == "stone":
        share = g.noise(where, 5, 12, .2, .68)
        colour = g.blend(share, second, colour).outputs[0]
        normal = g.bump(g.noise(where, 20, 12, 0, .7), .45, .02)
    elif kind == "clay":
        normal = g.bump(g.noise(where, 6, 6, .3), .35, .03)
    elif kind == "leather":
        cells = g.add("TexVoronoi", {"Vector": where, "Scale": 30, "Randomness": 1.0}, feature="DISTANCE_TO_EDGE").outputs["Distance"]
        pores = g.span(cells, 0, 1, 0, .12)
        normal = g.bump(g.noise(where, 90, 3), .1, .004, g.bump(pores, .5, .012))
        rough = g.span(pores, min(1, rough * 1.5), rough)
    elif kind == "wood":
        axes = g.add("SeparateXYZ", {0: where}).outputs
        along, across, deep = (axes["X"], axes["Y"], axes["Z"]) if boards else (axes["Z"], axes["X"], axes["Y"])   # a table top: boards from left to right; anything else: grain upwards
        gap, tone = None, None
        if boards:   # each board is cut from another place in the tree
            row = g.math("DIVIDE", across, 1.15)
            own = g.add("TexWhiteNoise", {"W": g.math("FLOOR", row)}, noise_dimensions="1D").outputs["Value"]
            edge = g.math("ABSOLUTE", g.math("SUBTRACT", g.math("FRACT", row), .5))
            gap, tone = g.span(edge, 1, 0, .49, .497), g.span(own, -.16, .16)
            along, deep = g.math("ADD", along, g.math("MULTIPLY", own, 37)), g.math("ADD", deep, g.math("MULTIPLY", own, 11))
        place = lambda a, b: g.add("CombineXYZ", {0: g.math("MULTIPLY", along, a), 1: g.math("MULTIPLY", across, b), 2: deep}).outputs[0]
        rings = g.math("PINGPONG", g.math("MULTIPLY", g.noise(place(.16, 1.0), .9, 2, .15), 9), 1)   # lines of the same height in a long soft hill: the arches of sawn wood
        streaks, pores = g.noise(place(.35, 9), 1.5, 5), g.noise(place(1.4, 70), 1.2, 3)
        share = g.math("ADD", g.math("ADD", g.math("MULTIPLY", rings, .34), g.math("MULTIPLY", streaks, .46)), g.math("MULTIPLY", pores, .3))
        share = g.math("ADD", share, tone) if boards else share
        normal = g.bump(pores, .12, .004)
        if boards:
            share, normal = g.math("MULTIPLY", share, gap), g.bump(gap, .5, .012, normal)
        light = 1 + 1.3 * (1 - min(1, max(colour[:3]) / .2))   # a very dark wood needs lighter streaks, or nobody sees that it is wood
        ramp = g.blend(share, [v * .4 for v in second[:3]] + [1], [min(1, v * light * 1.15) for v in colour[:3]] + [1])
        ramp.color_ramp.elements[0].position, ramp.color_ramp.elements[1].position = .2, .78
        ramp.color_ramp.elements.new(.36).color = second
        ramp.color_ramp.elements.new(.56).color = colour
        colour = ramp.outputs[0]
        rough = g.span(streaks, min(1, rough * 1.25), rough * .9)
    elif kind in ("carbon", "weave"):
        many = 26 if kind == "carbon" else 70
        across, up = g.math("MULTIPLY", flat[0], many), g.math("MULTIPLY", flat[1], many)
        cell = g.math("FLOORED_MODULO", g.math("ADD", g.math("FLOOR", across), g.math("FLOOR", up)), 4 if kind == "carbon" else 2)
        over = g.math("LESS_THAN", cell, 1.5 if kind == "carbon" else .5)
        round_ = lambda v: g.math("SINE", g.math("MULTIPLY", g.math("FRACT", v), 3.14159))
        tow = g.math("ADD", g.math("MULTIPLY", over, round_(up)), g.math("MULTIPLY", g.math("SUBTRACT", 1, over), round_(across)))
        normal = g.bump(tow, .6 if kind == "carbon" else .5, .012 if kind == "carbon" else .006)
        if kind == "carbon":
            colour = g.blend(over, colour, second).outputs[0]
    elif kind == "puddles":
        wet = g.span(g.noise(where, .42, 5, .5), 0, 1, .46, .56)
        rough = g.span(wet, .03, .42)
        normal = g.bump(g.noise(where, 9, 8), g.span(wet, 0, .22), .02)
    return colour, rough, normal


def build(m, name, job, size=1.0):
    """One of LOOKS as a Blender material. size: how large the object is, so that a pattern keeps its real scale."""
    first, second, metal, rough, more = LOOKS[m["kind"]]
    maps = m.get("maps") if isinstance(m.get("maps"), dict) else {}
    made = bpy.data.materials.new(name)
    made.use_nodes = True
    shader = next(n for n in made.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    g = Graph(made.node_tree)
    put = lambda slot, value: g.put(shader.inputs[slot], value)
    colour, other = [*rgb(m.get("color"), first), 1], [*rgb(m.get("color2"), second or first), 1]
    if m["kind"] == "wood" and m.get("color") and not m.get("color2"):   # the grain is a darker tone of the same wood, not of another one
        other = [v * .42 for v in colour[:3]] + [1]
    plain, tint = colour, colour
    spot = g.add("TexCoord")
    grain = size / number(m.get("grain"), 1.0, .05, 20)
    where = g.add("Mapping", {"Vector": spot.outputs["Object"], "Scale": (grain,) * 3}).outputs[0]
    split = g.add("SeparateXYZ", {0: where})
    flat = (g.math("ADD", split.outputs["X"], split.outputs["Y"]), split.outputs["Z"])
    rough = number(m.get("rough"), rough, 0, 1)
    surface = rough
    pattern = more.get("pattern")
    if m.get("color2") and not second:   # from color2 at the bottom to color at the top
        side = g.add("SeparateXYZ", {0: spot.outputs["Generated"]}).outputs[{"x": "X", "y": "Y"}.get(m.get("axis"), "Z")]
        colour = g.blend(side, other, colour).outputs[0]
    normal = None
    if pattern:
        colour, surface, normal = _pattern(g, pattern, where, colour, other, rough, flat, m.get("lies") is True)
    wear = number(m.get("wear"), more.get("wear", .25), 0, 1)
    if wear and not isinstance(surface, bpy.types.NodeSocket):   # nothing real is equally smooth all over: faint smudges, and fine scratches when worn
        smudge = g.span(g.noise(where, 2.4, 9, .4, .65), rough * (1 - .35 * wear), min(1, rough * (1 + .6 * wear) + .05 * wear), .3, .7)
        surface = smudge
        if wear > .45:
            lines = g.noise(g.add("Mapping", {"Vector": where, "Scale": (3, 3, 130), "Rotation": (.3, .5, .2)}).outputs[0], 3, 3)
            normal = g.bump(g.span(lines, 0, 1, .6, .75), .05 * wear, .003, normal)
    if maps.get("color") and not m.get("recolor"):
        shot = g.add("TexImage", {"Vector": spot.outputs["UV"]}, image=picture(maps["color"]), extension="EXTEND")
        colour = shot.outputs["Color"]
        if number(m.get("tint"), 0, 0, 1) and m.get("color"):
            mix = g.add("Mix", data_type="RGBA", blend_type="MIX")
            g.put(mix.inputs[0], number(m["tint"], 0, 0, 1))
            g.put(mix.inputs[6], colour)
            g.put(mix.inputs[7], plain)
            colour = mix.outputs[2]
        tint = colour
    if maps.get("rough"):   # the picture says where it is rougher; the look says how rough it is at all
        share = g.add("TexImage", {"Vector": spot.outputs["UV"]}, image=picture(maps["rough"], True), extension="EXTEND").outputs["Color"]
        surface = g.add("Clamp", {0: g.math("MULTIPLY", surface, g.span(share, .55, 1.6, .2, .75))}).outputs[0]
    if maps.get("normal"):
        bumps = g.add("TexImage", {"Vector": spot.outputs["UV"]}, image=picture(maps["normal"], True), extension="EXTEND").outputs["Color"]
        fine = g.add("NormalMap", {"Strength": number(m.get("relief"), .3 if metal > .5 or m.get("recolor") else .7, 0, 4), "Color": bumps}).outputs[0]
        normal = fine if normal is None else g.add("VectorMath", {0: g.add("VectorMath", {0: fine, 1: normal}, operation="ADD").outputs[0]}, operation="NORMALIZE").outputs[0]
    if more.get("glass") and isinstance(colour, list):   # light is coloured on the way in and again on the way out
        colour = [v ** .5 for v in colour]
    put("Base Color", colour)
    if m["kind"] == "wet_floor":   # seen almost from the side, a floor mirrors so much that it would outshine the subject
        put("Specular IOR Level", .22)
    put("Metallic", number(m.get("metal"), metal, 0, 1))
    put("Roughness", surface)
    if normal is not None:
        put("Normal", normal)
    if more.get("glass"):
        put("IOR", more["glass"])
        put("Transmission Weight", 1.0)
        if hasattr(made, "use_raytrace_refraction"):
            made.use_raytrace_refraction = True
        if job.get("quality") == "studio" and m["kind"] == "crystal":   # a little rainbow in the edges
            put("Thin Film Thickness", 260.0)
            put("Thin Film IOR", 1.33)
    coat = more.get("coat")
    if coat or m.get("coat"):
        put("Coat Weight", number(m.get("coat"), coat[0] if coat else .5, 0, 1))
        put("Coat Roughness", coat[1] if coat else .05)
    if more.get("sheen"):
        put("Sheen Weight", more["sheen"][0])
        put("Sheen Roughness", more["sheen"][1])
        put("Sheen Tint", [min(1, c * 1.6 + .12) for c in plain[:3]] + [1])
    if more.get("film"):
        put("Thin Film Thickness", number(m.get("film"), float(more["film"][0]), 0, 1200))
        put("Thin Film IOR", more["film"][1])
    if more.get("glow_in"):   # light that goes in and comes out again: wax, jade, skin, porcelain
        put("Subsurface Weight", more["glow_in"][0])
        put("Subsurface Radius", rgb(more["glow_in"][1]))
        put("Subsurface Scale", more["glow_in"][2])
    put("Emission Color", tint)
    put("Emission Strength", number(m.get("glow"), 0.0, 0, 200))
    opacity = number(m.get("opacity"), 1.0, 0, 1)
    if m.get("fade"):   # a floor that melts into the background instead of ending in a hard horizon
        away = g.add("VectorMath", {0: spot.outputs["Object"]}, operation="LENGTH").outputs["Value"]
        put("Alpha", g.add("MapRange", {"Value": away, "From Min": number(m["fade"], 6, 1, 60) * .35, "From Max": number(m["fade"], 6, 1, 60), "To Min": 1.0, "To Max": 0.0}, interpolation_type="SMOOTHERSTEP").outputs["Result"])
        made.surface_render_method = "BLENDED"
    if opacity < 1:
        put("Alpha", opacity)
        made.surface_render_method = "BLENDED"
    made.diffuse_color = plain
    return made


# ---------- light and the room ----------
ROOMS = ("city", "courtyard", "forest", "interior", "night", "studio", "sunrise", "sunset")   # they come with Blender (CC0)


def sets(palette):
    """More light sets: (where, power, colour, size or [width, height]), then the room that shines in the reflections and how strongly."""
    a, b, c = palette[0], palette[len(palette) // 2], palette[-1]
    return {
        "softbox": ([((-4.5, -4, 4.5), 1000, "#ffffff", [3.5, 5]), ((5.5, -2, 2), 420, "#eef3ff", [1.2, 6]), ((0, 2, 7), 620, "#ffffff", [6, 2.5])], "studio", .45),
        "rim": ([((-5, 4, 2.5), 1700, "#ffffff", [.7, 7]), ((5, 4, 2.5), 1700, "#ffffff", [.7, 7]), ((0, -5, 6), 110, "#dfe8ff", 4)], "night", .09),
        "hero": ([((-4, -4.5, 5), 900, "#fff6ec", [3, 4]), ((5, 3.5, 2), 1900, c, [.8, 6]), ((-5, 4, 1), 1500, a, [.8, 6]), ((0, 1, 7), 480, b, [5, 2])], "studio", .3),
        "gallery": ([((0, -3, 7), 1100, "#fff1df", [5, 2]), ((-6, -2, 3), 260, "#e7efff", 5), ((4, 3, 5), 500, "#fff7ee", 2)], "interior", .5),
        "golden_hour": ([((6, 2, 2.2), 2300, "#ffb36b", 1.6), ((-5, -4, 4), 320, "#9db8ff", 6)], "sunset", .6),
    }


def room(nodes, links, back, name, strength, turn=0.0):
    """Let polished things reflect a real place instead of an empty room."""
    path = os.path.join(bpy.utils.system_resource("DATAFILES") or os.path.join(bpy.utils.resource_path("LOCAL"), "datafiles"), "studiolights", "world", name + ".exr")
    if name not in ROOMS or not os.path.isfile(path):
        return False
    shot, turned, where = nodes.new("ShaderNodeTexEnvironment"), nodes.new("ShaderNodeMapping"), nodes.new("ShaderNodeTexCoord")
    shot.image = bpy.data.images.load(path, check_existing=True)
    turned.inputs["Rotation"].default_value = (0, 0, turn * 3.14159 / 180)
    links.new(where.outputs["Generated"], turned.inputs[0])
    links.new(turned.outputs[0], shot.inputs[0])
    links.new(shot.outputs[0], back.inputs[0])
    back.inputs[1].default_value = strength
    return True


def haze(amount, middle, reach):
    """Thin air that shows the beams of light."""
    bpy.ops.mesh.primitive_cube_add(size=reach * 6, location=middle)
    box, made = bpy.context.object, bpy.data.materials.new("haze")
    box.name = "haze"
    made.use_nodes = True
    g = Graph(made.node_tree)
    fog = g.add("VolumePrincipled", {"Density": .05 * amount, "Anisotropy": .35})
    out = next(n for n in made.node_tree.nodes if n.type == "OUTPUT_MATERIAL")
    made.node_tree.nodes.remove(next(n for n in made.node_tree.nodes if n.type == "BSDF_PRINCIPLED"))
    made.node_tree.links.new(fog.outputs[0], out.inputs["Volume"])
    box.data.materials.append(made)


def true_colour(scene, wanted):
    """The colour to put in the scene so that it leaves the film look as the brand's exact colour."""
    aim = [max(c, 1e-4) for c in rgb(wanted)]
    if scene.view_settings.view_transform == "Standard":
        return aim
    if scene.view_settings.view_transform == "Khronos PBR Neutral":   # its published formula, backwards
        if max(aim) > .76:   # bright colours are squeezed and paled: take the closest one that can be reached
            best = None
            for top in (.76 + i * .0023 for i in range(100)):
                peak = .0576 / (1 - top) + .52
                pale = 1 - 1 / (.15 * (peak - top) + 1)
                inner = [min(top, max(0, (c - top * pale) / (1 - pale))) for c in aim]
                inner[aim.index(max(aim))] = top
                off = sum((i * (1 - pale) + top * pale - c) ** 2 for i, c in zip(inner, aim))
                if best is None or off < best[0]:
                    best = (off, [i * peak / top for i in inner])
            aim = best[1]
        low = min(aim)
        lift = (low / 6.25) ** .5 - low if low < .04 else .04
        return [(c + lift) / 2 ** scene.view_settings.exposure for c in aim]
    path = os.path.join(bpy.app.tempdir, "colour.png")
    dot, value = bpy.data.images.new("dot", 1, 1, float_buffer=True), list(aim)
    for _ in range(14):
        dot.pixels = [*value, 1]
        dot.save_render(path, scene=scene)
        seen = bpy.data.images.load(path)
        seen.colorspace_settings.name = "Non-Color"   # as it stands in the file
        got = [max(c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4, 1e-4) for c in seen.pixels[:3]]
        bpy.data.images.remove(seen)
        value = [min(40.0, max(1e-5, v * min(3, max(.33, (a / g) ** .8)))) for v, a, g in zip(value, aim, got)]
    bpy.data.images.remove(dot)
    return value


def finish(scene, bloom):
    """Bright things spill a little light, as in a real lens."""
    tree = bpy.data.node_groups.new("finish", "CompositorNodeTree")
    tree.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    scene.compositing_node_group = tree
    shot, spill, out = (tree.nodes.new(n) for n in ("CompositorNodeRLayers", "CompositorNodeGlare", "NodeGroupOutput"))
    for slot, value in (("Type", "Bloom"), ("Quality", "High"), ("Threshold", 1.1), ("Smoothness", .4), ("Strength", bloom), ("Size", .55)):
        spill.inputs[slot].default_value = value
    tree.links.new(shot.outputs["Image"], spill.inputs["Image"])
    tree.links.new(spill.outputs["Image"], out.inputs[0])
