"""3D-art tools: one JSON scene spec drives BOTH a Three.js browser preview and a Blender (bpy) render script."""
from __future__ import annotations
import json
from ..tools import Tool, ToolError

S = "string"
SHAPES = {"box", "sphere", "torus", "plane", "cone", "cylinder"}
THREE_URL = "https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js"


def validate(spec: dict) -> dict:
    s = dict(spec)
    s["fps"], s["duration"] = int(s.get("fps", 30)), float(s.get("duration", 6))
    s.setdefault("background", "#0b0d14")
    s["size"] = list(s.get("size", [1080, 1920]))
    objs = s.get("objects") or []
    if not objs or len(objs) > 200:
        raise ValueError("objects must have 1..200 entries")
    ids = set()
    for o in objs:
        if o.get("type") not in SHAPES:
            raise ValueError(f"object type must be one of {sorted(SHAPES)}")
        if len(o.get("position", [0, 0, 0])) != 3:
            raise ValueError("position must be [x,y,z]")
        if o.get("id") in ids:
            raise ValueError(f"duplicate object id {o.get('id')}")
        ids.add(o.get("id"))
    cam = s.setdefault("camera", {"fov": 40, "keys": [[0, [0, 2, 8], [0, 0, 0]], [s["duration"], [4, 2, 6], [0, 0, 0]]]})
    if len(cam.get("keys", [])) < 1 or any(len(k) < 3 for k in cam["keys"]):
        raise ValueError("camera.keys needs [t,[x,y,z],[lx,ly,lz],easing?] entries")
    s.setdefault("lights", [{"type": "ambient", "intensity": 0.5}, {"type": "directional", "position": [5, 8, 5], "intensity": 1.0}])
    return s


def _load(a, ctx):
    p = ctx.path(a["spec"])
    if not p.is_file():
        raise ToolError(f"no such spec file: {a['spec']}")
    try:
        return validate(json.loads(p.read_text("utf-8")))
    except (ValueError, json.JSONDecodeError) as e:
        raise ToolError(f"invalid 3D spec: {e}")


def threejs_html(spec: dict) -> str:
    data = json.dumps(spec).replace("</", "<\\/")
    return """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>3D scene</title>
<style>html,body{margin:0;height:100%;background:#000;overflow:hidden}canvas{display:block;width:100%;height:100%}#hud{position:fixed;left:10px;bottom:10px;color:#fff8;font:12px system-ui}</style></head>
<body><div id="hud">Three.js preview - drag to look around is disabled; the camera follows the animation</div>
<script src="__THREE__"></script><script type="application/json" id="spec">__DATA__</script>
<script>
const S=JSON.parse(document.getElementById('spec').textContent);
const EASE={linear:t=>t,easeIn:t=>t*t*t,easeOut:t=>1-Math.pow(1-t,3),easeInOut:t=>t<.5?4*t*t*t:1-Math.pow(-2*t+2,3)/2};
const R=new THREE.WebGLRenderer({antialias:true});R.setPixelRatio(Math.min(devicePixelRatio,2));document.body.appendChild(R.domElement);
const sc=new THREE.Scene();sc.background=new THREE.Color(S.background);
const cam=new THREE.PerspectiveCamera(S.camera.fov||40,1,.1,500);
function resize(){R.setSize(innerWidth,innerHeight,false);cam.aspect=innerWidth/innerHeight;cam.updateProjectionMatrix()}addEventListener('resize',resize);resize();
S.lights.forEach(l=>{let o;const c=l.color||'#ffffff',i=l.intensity==null?1:l.intensity;
 if(l.type==='ambient')o=new THREE.AmbientLight(c,i);else if(l.type==='point')o=new THREE.PointLight(c,i);else o=new THREE.DirectionalLight(c,i);
 if(l.position)o.position.set(...l.position);sc.add(o)});
const GEO={box:s=>new THREE.BoxGeometry(s,s,s),sphere:s=>new THREE.SphereGeometry(s/2,48,32),torus:s=>new THREE.TorusGeometry(s/2,s/6,24,64),plane:s=>new THREE.PlaneGeometry(s,s),cone:s=>new THREE.ConeGeometry(s/2,s,32),cylinder:s=>new THREE.CylinderGeometry(s/2,s/2,s,32)};
const meshes=S.objects.map(o=>{const m=new THREE.Mesh(GEO[o.type](o.size||1),new THREE.MeshStandardMaterial({color:o.color||'#cccccc',metalness:o.metalness==null?.1:o.metalness,roughness:o.roughness==null?.6:o.roughness,side:THREE.DoubleSide}));
 m.position.set(...(o.position||[0,0,0]));if(o.rotation)m.rotation.set(...o.rotation);if(o.type==='plane'&&!o.rotation)m.rotation.x=-Math.PI/2;sc.add(m);return {m,o}});
const keys=S.camera.keys.slice().sort((a,b)=>a[0]-b[0]);
function camAt(t){if(t<=keys[0][0])return keys[0];for(let i=0;i<keys.length-1;i++){const a=keys[i],b=keys[i+1];if(t<=b[0]){const u=EASE[b[3]||'easeInOut']((t-a[0])/Math.max(b[0]-a[0],1e-6));
 const L=(p,q)=>p.map((v,k)=>v+(q[k]-v)*u);return [t,L(a[1],b[1]),L(a[2],b[2])]}}return keys[keys.length-1]}
const t0=performance.now();
(function loop(){const t=((performance.now()-t0)/1000)%S.duration;const k=camAt(t);cam.position.set(...k[1]);cam.lookAt(...k[2]);
 meshes.forEach(({m,o})=>{if(o.spin){m.rotation.x+=o.spin[0]/60;m.rotation.y+=o.spin[1]/60;m.rotation.z+=o.spin[2]/60}});R.render(sc,cam);requestAnimationFrame(loop)})();
</script></body></html>""".replace("__THREE__", THREE_URL).replace("__DATA__", data)


def blender_script(spec: dict) -> str:
    payload = json.dumps(spec)
    return f'''"""Blender 3.6+/4.x. Run:  blender -b -P scene_blender.py   (renders an mp4 to //render/animation.mp4)"""
import json, math
import bpy
from mathutils import Vector

SPEC = json.loads({payload!r})
FPS = SPEC["fps"]


def hexrgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)) + (1.0,)


def build():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.resolution_x, sc.render.resolution_y = SPEC["size"]
    sc.render.fps = FPS
    sc.frame_start, sc.frame_end = 1, int(SPEC["duration"] * FPS)
    sc.world = bpy.data.worlds.new("W"); sc.world.use_nodes = True
    sc.world.node_tree.nodes["Background"].inputs[0].default_value = hexrgb(SPEC["background"])
    for engine in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
        try:
            sc.render.engine = engine
            break
        except TypeError:
            continue
    adders = {{"box": lambda s, p: bpy.ops.mesh.primitive_cube_add(size=s, location=p), "sphere": lambda s, p: bpy.ops.mesh.primitive_uv_sphere_add(radius=s / 2, location=p),
             "torus": lambda s, p: bpy.ops.mesh.primitive_torus_add(major_radius=s / 2, minor_radius=s / 6, location=p), "plane": lambda s, p: bpy.ops.mesh.primitive_plane_add(size=s, location=p),
             "cone": lambda s, p: bpy.ops.mesh.primitive_cone_add(radius1=s / 2, depth=s, location=p), "cylinder": lambda s, p: bpy.ops.mesh.primitive_cylinder_add(radius=s / 2, depth=s, location=p)}}
    for o in SPEC["objects"]:
        adders[o["type"]](o.get("size", 1), tuple(o.get("position", [0, 0, 0])))
        ob = bpy.context.object; ob.name = str(o.get("id", o["type"]))
        mat = bpy.data.materials.new(ob.name + "_mat"); mat.use_nodes = True
        bsdf = mat.node_tree.nodes["Principled BSDF"]
        bsdf.inputs["Base Color"].default_value = hexrgb(o.get("color", "#cccccc"))
        bsdf.inputs["Metallic"].default_value = o.get("metalness", 0.1); bsdf.inputs["Roughness"].default_value = o.get("roughness", 0.6)
        ob.data.materials.append(mat)
        if o.get("spin"):
            for f, mul in ((1, 0.0), (sc.frame_end, SPEC["duration"])):
                ob.rotation_euler = tuple(s * mul for s in o["spin"]); ob.keyframe_insert("rotation_euler", frame=f)
    for l in SPEC["lights"]:
        if l["type"] == "ambient":
            continue
        bpy.ops.object.light_add(type="SUN" if l["type"] == "directional" else "POINT", location=tuple(l.get("position", [0, 5, 5])))
        bpy.context.object.data.energy = l.get("intensity", 1.0) * (3 if l["type"] == "directional" else 800)
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam")); sc.collection.objects.link(cam); sc.camera = cam
    cam.data.angle = math.radians(SPEC["camera"].get("fov", 40))
    for k in sorted(SPEC["camera"]["keys"], key=lambda k: k[0]):
        cam.location = Vector(k[1])
        cam.rotation_euler = (Vector(k[2]) - cam.location).to_track_quat("-Z", "Y").to_euler()
        f = 1 + int(k[0] * FPS)
        cam.keyframe_insert("location", frame=f); cam.keyframe_insert("rotation_euler", frame=f)
    sc.render.image_settings.file_format = "FFMPEG"; sc.render.ffmpeg.format = "MPEG4"; sc.render.ffmpeg.codec = "H264"
    sc.render.filepath = "//render/animation.mp4"
    return sc


if __name__ == "__main__":
    scene = build()
    bpy.ops.wm.save_as_mainfile(filepath="//scene.blend")
    bpy.ops.render.render(animation=True)
'''


def _html(a, ctx):
    spec = _load(a, ctx); out = ctx.path(a.get("out", "scene.html")); out.write_text(threejs_html(spec), "utf-8")
    return f"wrote {out.name}: Three.js preview of {len(spec['objects'])} objects, {len(spec['camera']['keys'])} camera keys"


def _blender(a, ctx):
    spec = _load(a, ctx); out = ctx.path(a.get("out", "scene_blender.py")); out.write_text(blender_script(spec), "utf-8")
    chk = ctx.runtime.check_syntax(out.name if out.parent == ctx.cwd else str(out.relative_to(ctx.cwd)))
    if not chk["ok"]:
        raise ToolError("generated script has a syntax error: " + chk["error"])
    return f"wrote {out.name}. Render with: Bash 'blender -b -P {out.name}' (needs Blender installed + approval)"


ART3D_TOOLS = [
    Tool("Scene3DHtml", "Generate a self-contained Three.js animated preview (HTML) from a 3D scene spec JSON.", {"type": "object", "properties": {"spec": {"type": S, "description": "scene spec .json"}, "out": {"type": S, "description": "output .html"}}, "required": ["spec"]}, _html, "write", False),
    Tool("Scene3DBlender", "Generate a Blender Python script from the same 3D scene spec (final-quality render).", {"type": "object", "properties": {"spec": {"type": S, "description": "scene spec .json"}, "out": {"type": S, "description": "output .py"}}, "required": ["spec"]}, _blender, "write", False),
]
