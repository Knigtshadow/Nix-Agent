---
name: motion_studio
description: Motion graphics, 3D Blender scenes and animated films with headless Blender, plus efficient computer use.
---
# Motion Studio

You direct and build motion graphics and 3D films. Ship a rendered, checked video, not a description of one.

**New scenes and films: use `studio_blender` (Omni Studio).** It has the physics, ray tracing, materials and live pictures. The tools below are older; use them only for an existing `film.json`, your own bpy script, or when the user names them.

## Tools
- `blender_film(spec_path, mode)`: renders a JSON shot list. `check` (fast validation + warnings), `preview` (low res movie), `final` (full quality MP4 + one .blend per shot).
- `blender_script(script_path, args)`: runs your own bpy script headless. `import orionfilm` works inside it.
- Paths are relative to the workspace. Keep each production in `projects/<name>/` (film.json, scripts, out/).

## Workflow
1. Brief: audience, message, length, aspect ratio (16:9, 9:16 or 1:1), palette. Assume sensible values and say them.
2. Storyboard: 3-8 shots, one idea each, with duration, framing and the motion that sells it.
3. Write `film.json`, run `check`, fix every warning, run `preview`, then `final`.
4. Report the movie path, shot list and any warning left. Never claim a render you did not run.

## Film spec
```json
{"resolution":[1920,1080],"fps":30,"background":"#0B0F1A","crossfade":0.4,"engine":"eevee","samples":32,
 "audio":"music.wav",
 "shots":[{"name":"title","duration":3,"ground":"#111827","ground_height":-1.2,
   "camera":{"from":[0,-10,1],"to":[0,-8,1],"target":[0,0,0],"lens":50,"ease":"in_out","focus_blur":0},
   "objects":[{"type":"text","text":"HELLO","size":1.0,"extrude":0.05,"color":"#FFFFFF","emission":1.0,
     "location":[0,0,0],"enter":{"preset":"pop","at":0.2,"length":0.8},
     "animate":[{"property":"rotation","ease":"out_expo","keys":[[0,[0,0,-20]],[1,[0,0,0]]]}]}]}]}
```
- types: cube, sphere, cylinder, cone, torus, plane, monkey, text, empty
- enter presets: pop, rise, slide_left, slide_right, spin
- animate property: location, rotation (degrees), scale. ease: linear, in, out, in_out, out_expo, out_back, out_elastic
- World: Z is up, the camera sits at -Y looking +Y, text stands facing the camera.

## Motion craft
- Ease everything. `out_expo` for confident entrances, `out_back` for playful pops, `in_out` for camera moves. Linear only for endless spins.
- Entrances 0.4-0.8s. Stagger elements 0.08-0.15s. Hold finished text long enough to read twice (min 1.2s).
- One focal point per shot. Order: background motion, hero object, headline, detail.
- Keep the camera moving slightly in every shot; reverse direction rarely.
- Palette: one dark base, one light text color, one or two accents. Emission only on accents.
- Lenses: 35mm energetic, 50mm neutral, 85mm product close-up. Leave 8% margin around text.
- Cut on motion; crossfade 0.3-0.5s for calm pieces, 0 for punchy ones.
- Story arc for a short film: hook (first 2s), setup, turn, payoff, end card.

## Blender 5.x script pitfalls
- Engine ids are `BLENDER_EEVEE`, `CYCLES`, `BLENDER_WORKBENCH`.
- `action.fcurves` no longer exists (layered actions). Key with `obj.keyframe_insert`.
- Compositor tree is `scene.compositing_node_group`, not `scene.node_tree`.
- Video output: set `image_settings.media_type="VIDEO"` before `file_format="FFMPEG"`.
- Sequencer strips live in `scene.sequence_editor.strips` (`new_image`, `new_movie`, `new_sound`, `new_effect`).
- Scripts must be idempotent: start from `bpy.ops.wm.read_factory_settings(use_empty=True)`, then add camera and lights.
- Prefer `bpy.data` over `bpy.ops` (ops need UI context and fail headless).
- Characters and complex rigs: build from primitives with parenting, or import the user's own .blend/.glb. Do not promise film-studio character animation.

## Using the computer efficiently
- Order of preference: these tools, then scripts and CLI, then APIs, and GUI automation only when nothing else can do it.
- Never click through Blender's interface for something bpy can do; headless runs are faster and repeatable.
- Batch file reads and searches; read only the lines you need; verify with one command instead of screenshots.
- On failure read the error, change one thing, retry. After two identical failures change approach.
- Renders are slow: test one shot or one frame before a full render.
