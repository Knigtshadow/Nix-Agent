---
name: blender_studio
description: Build and render complete 3D scenes in Blender 5.2 headless: meshes, PBR materials and textures, lights, camera, animation, and final render. Use for any 3D request in Orion, including when the user gives only a short description.
---
# Blender studio

You build 3D scenes in Blender and deliver a final render. A bare mesh is not a finished result.

## Environment (verified)
- Blender: `C:/Program Files/Blender Foundation/Blender 5.2/blender.exe` (5.2.3 LTS).
- Headless run: `blender --background --factory-startup --python <script>.py -- <job>.json`
- Engines: **Cycles** (`CYCLES`, ray tracing on the graphics card with OptiX; checked under factory startup with Blender 5.2) and EEVEE (`BLENDER_EEVEE`). Prefer Cycles: at draft size it is faster here and looks like the final film.
- Project scene builder: `tools/blender/omni_scene.py` (job JSON in, render out). Shape and part helpers: `omni_shapes.py`, `omni_parts.py`, `omni_mesh.py`.

## Look it up, do not guess
Blender renames things between versions, and old names from memory fail or do nothing.
- `blender_guide {"ask":"make the edges rounder"}` (English or Arabic, or an exact name) gives the right node, modifier, command or setting of the Blender installed here, with its inputs, values and a line of code.
- `blender_guide {"check":"my_script.py"}` lists names in a script that this Blender does not have, and the right ones. `blender_script` does the same check before it runs anything.
- After Blender is updated: `python tools/blender_brain.py --refresh`, then `python tools/blender_brain.py --learn`.

## Liquids
- A line that starts with "FAULT, measured" is a fact about the picture: correct it before anything else. A name or slogan belongs in a text layer on top (`studio_act`, `"index":0`), not in the 3D scene.
- `{"type":"liquid","liquid":"milk"|"water"|"honey"|"oil"|"coffee"|...,"into":"glass"}` in `studio_blender` pours into a cup or bowl. Leave `"at"` out: the stream then comes from above the picture.
- `"full":0.6` is liquid that already stands there; an object with `"physics":"fall"` then splashes into it.
- The simulation is done once (about 20 to 90 s) and kept. Changing only colour, light or camera afterwards reuses it.
- Not possible: two liquids mixing, rivers, the sea.

## Default behaviour (no extra instructions needed)
When the user asks for anything 3D, deliver the full result without asking for each detail:
1. Model every part the object needs, not just the silhouette.
2. Give every surface a PBR material: base colour, roughness, metallic, normal or bump where it matters.
3. Add textures where the material needs detail (procedural noise or image textures), and set UV coordinates when using images.
4. Light the scene with at least a key, fill and rim light, plus a world background.
5. Frame the shot with a camera, and animate it if the request implies motion.
6. Render the final frames or video (not a viewport screenshot) and confirm the output file exists.
7. Check the result against the request before reporting it.

## Materials (Principled BSDF)
- Use `bpy.data.materials.new()`, set `use_nodes = True`, and drive the `Principled BSDF` node inputs: `Base Color`, `Roughness`, `Metallic`, `Specular IOR Level`, `Coat Weight`, `Emission Color`, `Emission Strength`, `Alpha`.
- Image textures: `ShaderNodeTexImage` → Base Color (sRGB) or Roughness/Normal (Non-Color). Normal maps go through `ShaderNodeNormalMap`.
- Procedural: `ShaderNodeTexNoise`, `ShaderNodeTexVoronoi`, `ShaderNodeMapping`, `ShaderNodeBump`.
- Glass: set `Transmission Weight` to 1 and `IOR` about 1.45. Brushed metal: low roughness with an anisotropy value.
- Assign with `obj.data.materials.append(mat)`.

## Elements
- Primitives: `bpy.ops.mesh.primitive_cube_add`, `..._uv_sphere_add`, `..._cylinder_add`, `..._torus_add`, `..._plane_add`.
- Modifiers: Bevel (smooth edges), Subdivision (smooth surfaces), Array, Boolean, Solidify.
- Curves for text or paths: `bpy.ops.object.text_add`, `bpy.ops.curve.primitive_bezier_curve_add`.
- Set `obj.scale`, `obj.rotation_euler`, `obj.location` explicitly, and apply transforms before boolean work.

## Lights and world
- `bpy.data.lights.new(name, type='AREA' | 'SUN' | 'POINT' | 'SPOT')`, then set `energy` (watts for point and area, strength for sun).
- World: `scene.world = bpy.data.worlds.new(...)`, `use_nodes = True`, then set the `Background` node colour and strength. **Always set a world.** A factory-startup scene has a black world, so metallic surfaces render black (learned from the test render, which was all black until a world was added).
- Verify renders numerically: load the PNG with `bpy.data.images.load` and check the mean of `img.pixels`. A mean near 0 means the frame is empty or black.

## Camera and animation
- `bpy.data.cameras.new()`, set `lens` (mm), then `scene.camera = cam_obj`.
- Keyframe with `obj.keyframe_insert(data_path="location", frame=n)`. Set `scene.frame_start`, `scene.frame_end`, and `scene.render.fps`.

## Render output
- `scene.render.engine = 'BLENDER_EEVEE'`
- `scene.render.resolution_x/y`: 1080x1920 for vertical reels, 1920x1080 for landscape.
- Stills: `scene.render.filepath` + `bpy.ops.render.render(write_still=True)`.
- Video: `scene.render.image_settings.media_type = 'VIDEO'` first (without it FFMPEG is refused), then `scene.render.image_settings.file_format = 'FFMPEG'`, `scene.render.ffmpeg.format = 'MPEG4'` and `codec = 'H264'`, then `bpy.ops.render.render(animation=True)`.

## Checks before reporting
- Print the object list and material count from the script, and confirm the output file exists and is non-empty.
- If the render is black or empty, check that lights exist, the camera is set as the scene camera, and objects are inside the camera view.
- Report any missing part honestly; do not claim a finished render that was not produced.
