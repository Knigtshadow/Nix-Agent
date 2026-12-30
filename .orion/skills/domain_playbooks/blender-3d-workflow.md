---
name: blender-3d-workflow
tags: [3d, blender, render, cgi, camera, scene, lighting, eevee, cycles]
when_to_use: 3D animation or product/scene renders built with Blender or similar
description: Blockout-to-render workflow, camera rigs, lighting and render settings for vertical video
status: active
---
# 3D workflow
- Blockout silhouettes first, then hero angle, then detail orbit. Lock camera before polishing materials.
- Render 1080x1920 at 30 fps; EEVEE for speed, Cycles (denoise on) for hero shots.
- Three-point lighting baseline: key 900W, fill 300W, rim 700W (area lights), then art-direct.
- Animate the camera, not the world, for cheap production value; use Track-To constraints for stable framing.
- Always render a low-res animatic pass before the final.
