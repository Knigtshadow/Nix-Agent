---
name: threejs-scene-craft
tags: [3d, threejs, three, blender, scene, camera, render, model, art, animated]
when_to_use: building 3D scenes and camera animation with Scene3DHtml and Scene3DBlender
description: 3D scene spec JSON that drives both a Three.js preview and a Blender render script
status: active
---
# 3D scene spec
{"duration":6,"fps":30,"size":[1080,1920],"background":"#0b0d14",
 "objects":[{"id":"hero","type":"torus","position":[0,1,0],"size":2,"color":"#ffd166","metalness":0.8,"roughness":0.25,"spin":[0.2,0.8,0]},
            {"id":"floor","type":"plane","position":[0,0,0],"size":30,"color":"#1b2030"}],
 "lights":[{"type":"ambient","intensity":0.4},{"type":"directional","position":[5,8,5],"intensity":1.2}],
 "camera":{"fov":40,"keys":[[0,[0,2,8],[0,1,0],"easeInOut"],[6,[5,3,5],[0,1,0]]]}}
- Shapes: box sphere torus plane cone cylinder. spin = radians/second per axis. Camera keys: [t,[pos],[look-at],easing?].
- Composition: hero near origin, ground plane for grounding, key light from upper-right, slow camera orbit or push-in (distance change) for production value.
- Scene3DHtml gives an instant browser preview; Scene3DBlender writes a bpy script for the final render (needs Blender; run with Bash 'blender -b -P file.py', which requires approval).
- Iterate on the JSON, not the generated files.
