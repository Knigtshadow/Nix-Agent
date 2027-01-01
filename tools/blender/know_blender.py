"""Blender describes itself. Run inside Blender, it writes down everything this build holds, from the program and not from memory:

    blender --background --factory-startup --python tools/blender/know_blender.py -- <out.json>

One entry per part: {"id", "area", "name", "about", "set": {name: how}, "in": {...}, "out": {...}}. Nothing in the scene is kept or saved.
"""
import json
import re
import sys
from pathlib import Path

import addon_utils
import bpy

SKIP = {"rna_type", "name", "type", "select", "show_expanded", "is_active", "parent", "location", "location_absolute", "width", "height", "label", "dimensions", "internal_links",
        "show_options", "show_preview", "hide", "mute", "show_texture", "use_custom_color", "color", "color_tag", "inputs", "outputs", "bl_idname", "bl_label", "bl_description",
        "bl_icon", "bl_static_type", "bl_width_default", "bl_width_min", "bl_width_max", "bl_height_default", "bl_height_min", "bl_height_max", "warning_propagation",
        "show_viewport", "show_render", "show_in_editmode", "show_on_cage", "use_apply_on_spline", "is_override_data", "persistent_uid", "use_pin_to_last", "execution_time"}


def short(value):
    if isinstance(value, bpy.types.bpy_struct):
        value = getattr(value, "name", "") or type(value).__name__   # never an address in memory
    if isinstance(value, str) and Path.home().name in value:
        value = "a folder"   # nothing about whose computer this is
    if isinstance(value, float):
        return round(value, 4)
    if hasattr(value, "__len__") and not isinstance(value, (str, dict, set)):
        return [short(v) for v in list(value)[:16]]
    if isinstance(value, set):
        return sorted(map(str, value))
    return value if isinstance(value, (int, str, bool)) else str(value)


def how(p, source=None) -> str:
    """One setting in a line: its type, its choices or limits, its value from the start, what it does."""
    out = p.type.lower()
    if p.type == "ENUM":
        names = [i.identifier for i in p.enum_items][:60]
        out = "one of " + " | ".join(names) if names else "a choice"
    elif p.type in ("INT", "FLOAT"):
        low, high = p.soft_min, p.soft_max
        size = f"[{p.array_length}]" if getattr(p, "is_array", False) else ""
        out += size + (f" {short(low)}..{short(high)}" if abs(low) < 1e6 or abs(high) < 1e6 else "")
        if p.subtype not in ("NONE", "UNSIGNED"):
            out += f" {p.subtype.lower()}"
    elif p.type in ("POINTER", "COLLECTION"):
        out = ("list of " if p.type == "COLLECTION" else "") + (p.fixed_type.identifier if p.fixed_type else "data")
    try:
        usual = getattr(source, p.identifier) if source is not None and p.type not in ("POINTER", "COLLECTION") else (
            list(p.default_array) if getattr(p, "is_array", False) else p.default if p.type not in ("POINTER", "COLLECTION") else None)
        if usual not in (None, ""):
            out += f", usually {short(usual)}"
    except Exception:   # noqa: BLE001 — some settings have no value outside their editor
        pass
    if p.is_readonly and p.type not in ("POINTER", "COLLECTION"):
        out += ", read only"
    return out + (f". {p.description}" if p.description else "")


def settings(rna, source=None, skip=SKIP) -> dict:
    return {p.identifier: how(p, source) for p in rna.properties if p.identifier not in skip and not p.identifier.startswith("bl_")}


def socket(s) -> str:
    out = s.type.lower()
    if hasattr(s, "default_value"):
        try:
            out += f", usually {short(s.default_value)}"
        except Exception:   # noqa: BLE001
            pass
    p = s.bl_rna.properties.get("default_value")
    if p is not None and p.type in ("INT", "FLOAT") and abs(p.soft_max) < 1e6:
        out += f", {short(p.soft_min)}..{short(p.soft_max)}"
    if p is not None and p.type == "ENUM":
        out += ", one of " + " | ".join(i.identifier for i in p.enum_items)
    if getattr(s, "description", ""):
        out += f". {s.description}"
    return out + ("" if s.enabled else " (only in some modes)")


def sockets(found) -> dict:
    out = {}
    for s in found:
        if s.name or s.identifier:
            out.setdefault(s.name or s.identifier, socket(s))
    return out


def subclasses(base) -> list:
    return sorted((getattr(bpy.types, n) for n in dir(bpy.types) if isinstance(getattr(bpy.types, n), type) and issubclass(getattr(bpy.types, n), base) and getattr(bpy.types, n) is not base),
                  key=lambda c: c.__name__)


ENTRIES, MISSED = [], []


def add(area, key, name, about="", **more):
    ENTRIES.append({"id": key, "area": area, "name": name, "about": (about or "").strip(), **{k.rstrip("_"): v for k, v in more.items() if v}})


def nodes():
    trees = {"material": ("ShaderNodeTree", "shader node"), "geometry": ("GeometryNodeTree", "geometry node"), "compositor": ("CompositorNodeTree", "compositor node"), "texture": ("TextureNodeTree", "texture node")}
    made = {}
    for key, (kind, area) in trees.items():
        made[key] = (bpy.data.node_groups.new(key, kind), area)
    seen = {}
    for name in sorted(dir(bpy.types)):
        cls = getattr(bpy.types, name)
        if not isinstance(cls, type) or not issubclass(cls, bpy.types.Node) or name in ("Node", "NodeInternal", "NodeCustomGroup") or name.startswith("NodeReroute"):
            continue
        for key, (tree, area) in made.items():
            try:
                n = tree.nodes.new(name)
            except RuntimeError:
                continue
            if name in seen:
                seen[name]["also"] = seen[name].get("also", []) + [area]
            else:
                add(area, name, n.bl_label or cls.bl_rna.name, cls.bl_rna.description or getattr(n, "bl_description", ""), set_=settings(cls.bl_rna, n), in_=sockets(n.inputs), out=sockets(n.outputs),
                    also_called=sorted({s.identifier for s in (*n.inputs, *n.outputs)} - {s.name for s in (*n.inputs, *n.outputs)}))   # a script may use these too: inputs["Fac"]
                seen[name] = ENTRIES[-1]
            tree.nodes.remove(n)
        if name not in seen:
            MISSED.append(name)


def modifiers():
    bpy.ops.object.select_all(action="DESELECT")
    hosts = [bpy.data.objects.new("h", bpy.data.meshes.new("h")), bpy.data.objects.new("c", bpy.data.curves.new("c", "CURVE")), bpy.data.objects.new("l", bpy.data.lattices.new("l")),
             bpy.data.objects.new("v", bpy.data.volumes.new("v"))]
    grease = getattr(bpy.data, "grease_pencils", None)
    if grease is not None:
        hosts.append(bpy.data.objects.new("g", grease.new("g")))
    for h in hosts:
        bpy.context.scene.collection.objects.link(h)
    for item in bpy.types.Modifier.bl_rna.properties["type"].enum_items:
        for h in hosts:
            try:
                m = h.modifiers.new("m", item.identifier)
            except (RuntimeError, TypeError):
                m = None
            if m is not None:
                add("modifier", item.identifier, item.name, item.description or m.bl_rna.description, class_=type(m).__name__, set_=settings(m.bl_rna, m), on=h.type)
                h.modifiers.remove(m)
                break
        else:
            MISSED.append("modifier " + item.identifier)
    cube = hosts[0]
    for item in bpy.types.Constraint.bl_rna.properties["type"].enum_items:
        try:
            c = cube.constraints.new(item.identifier)
            add("constraint", item.identifier, item.name, item.description or c.bl_rna.description, class_=type(c).__name__, set_=settings(c.bl_rna, c))
            cube.constraints.remove(c)
        except (RuntimeError, TypeError):
            MISSED.append("constraint " + item.identifier)


def operators():
    for group in sorted(dir(bpy.ops)):
        for op in sorted(dir(getattr(bpy.ops, group))):
            try:
                rna = getattr(getattr(bpy.ops, group), op).get_rna_type()
            except (KeyError, RuntimeError, AttributeError):
                continue
            add("operator", f"{group}.{op}", rna.name or op, rna.description, set_=settings(rna, None, {"rna_type"}))


def types():
    """Every data type with its settings and functions: what a script may read, set and call."""
    nodes_too = (bpy.types.Node, bpy.types.Modifier, bpy.types.Constraint, bpy.types.Operator, bpy.types.Panel, bpy.types.Menu, bpy.types.Header, bpy.types.UIList, bpy.types.NodeSocket,
                 bpy.types.KeyingSetInfo, bpy.types.OperatorProperties, bpy.types.AssetShelf, bpy.types.FileHandler, bpy.types.RenderEngine, bpy.types.NodeTreeInterfaceSocket)
    for name in sorted(dir(bpy.types)):
        cls = getattr(bpy.types, name)
        rna = getattr(cls, "bl_rna", None)
        if rna is None or not isinstance(cls, type) or issubclass(cls, nodes_too) or re.search(r"_(?:OT|PT|MT|HT|UL|AST|FH)_", name):
            continue
        base = rna.base.identifier if rna.base else ""
        own = {p.identifier for p in rna.properties} - ({p.identifier for p in rna.base.properties} if rna.base else set())
        does = {f.identifier: "(" + ", ".join(p.identifier for p in f.parameters if not p.is_output) + "). " + f.description for f in rna.functions if not rna.base or f.identifier not in rna.base.functions}
        add("type", name, rna.name or name, rna.description, set_={k: v for k, v in settings(rna, None, {"rna_type"}).items() if k in own}, does=does, base=base)
    import _cycles  # noqa: F401 — the ray tracer adds its own settings to the scene
    for owner, kind in (("Scene", "CyclesRenderSettings"), ("Object", "CyclesObjectSettings"), ("World", "CyclesWorldSettings"), ("Light", "CyclesLightSettings"), ("Camera", "CyclesCameraSettings"),
                        ("Material", "CyclesMaterialSettings"), ("ViewLayer", "CyclesRenderLayerSettings")):
        host = getattr(bpy.types, owner).bl_rna.properties.get("cycles")
        if host is not None and not any(e["id"] == host.fixed_type.identifier for e in ENTRIES if e["area"] == "type"):
            add("type", host.fixed_type.identifier, f"Cycles settings of a {owner}", f"Ray tracing settings at {owner.lower()}.cycles", set_=settings(host.fixed_type, None, {"rna_type"}))


def extras():
    for mod in addon_utils.modules():
        info = addon_utils.module_bl_info(mod)
        add("add-on", mod.__name__, info.get("name") or mod.__name__, info.get("description", ""), category=info.get("category"), on_at_start=addon_utils.check(mod.__name__)[0])
    home = Path(bpy.utils.resource_path("LOCAL"))
    for blend in sorted((home / "datafiles" / "assets").rglob("*.blend")):
        with bpy.data.libraries.load(str(blend), assets_only=True) as (have, _):
            held = {k: list(getattr(have, k)) for k in dir(have) if isinstance(getattr(have, k), list) and getattr(have, k)}
        for kind, names in held.items():
            for n in names:
                add("ready-made asset", f"{blend.relative_to(home / 'datafiles' / 'assets').as_posix()}#{n}", n, "", kind=kind)
    library = [e for e in ENTRIES if e["area"] == "ready-made asset" and e["kind"] == "node_groups"]
    for blend in sorted({e["id"].split("#")[0] for e in library}):
        names = [e["name"] for e in library if e["id"].startswith(blend + "#")]
        with bpy.data.libraries.load(str(home / "datafiles" / "assets" / blend), link=True, assets_only=True) as (_, want):
            want.node_groups = names
        for e in library:
            g = next((g for g in bpy.data.node_groups if g.name == e["name"] and g.library and Path(bpy.path.abspath(g.library.filepath)).name == Path(blend).name), None)
            if g is not None and e["id"].startswith(blend + "#"):
                e["about"] = (g.asset_data.description if g.asset_data else "") or g.description
                e["for"] = g.bl_idname
                for way in ("in", "out"):
                    e[way] = {i.name: f"{i.socket_type.replace('NodeSocket', '').lower()}" + (f", usually {short(i.default_value)}" if hasattr(i, "default_value") and i.default_value is not None else "") + (f". {i.description}" if i.description else "")
                              for i in g.interface.items_tree if i.item_type == "SOCKET" and i.in_out == ("INPUT" if way == "in" else "OUTPUT")}
    for f in sorted((home / "scripts" / "templates_py").rglob("*.py")):
        text = f.read_text(encoding="utf-8", errors="replace")
        doc = re.match(r'\s*(?:#.*\n)*\s*"""(.*?)"""', text, re.S)
        add("example script", f.name, f.stem.replace("_", " "), (doc.group(1) if doc else "")[:600], file=f.relative_to(home).as_posix())
    for f in sorted((home / "scripts" / "presets").rglob("*.py")):
        rows = [r.strip() for r in f.read_text(encoding="utf-8", errors="replace").splitlines() if "=" in r and not r.startswith(("import", "#"))]
        add("preset", f.relative_to(home / "scripts" / "presets").as_posix(), f.stem.replace("_", " "), "; ".join(rows)[:500])


def _ways(cycles, way):
    try:
        return cycles.available_devices(way)
    except ValueError:
        return []


def main():
    out = Path(sys.argv[sys.argv.index("--") + 1])
    for step in (nodes, modifiers, operators, types, extras):
        before = len(ENTRIES)
        step()
        print(f"ATLAS {step.__name__}: {len(ENTRIES) - before}", flush=True)
    counts = {}
    for e in ENTRIES:
        counts[e["area"]] = counts.get(e["area"], 0) + 1
    import _cycles
    atlas = {"blender": bpy.app.version_string, "python": sys.version.split()[0], "counts": counts, "could_not_be_made": MISSED,
             "built_with": {k: bool(getattr(bpy.app.build_options, k)) for k in dir(bpy.app.build_options) if not k.startswith("_") and isinstance(getattr(bpy.app.build_options, k), bool)},
             "cycles_devices": sorted({d[1] for way in ("OPTIX", "CUDA", "HIP", "ONEAPI") for d in _ways(_cycles, way)}), "entries": ENTRIES}
    out.write_text(json.dumps(atlas, ensure_ascii=False), encoding="utf-8")
    print("ATLAS written", out.stat().st_size, json.dumps(counts), "missed", len(MISSED), MISSED[:40])


main()
