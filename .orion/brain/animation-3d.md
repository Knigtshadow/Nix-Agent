# 3D animation

- Order: blockout (simple shapes, camera, timing) -> model -> materials -> light -> animate -> render.
  Approve the blockout before spending render time.
- Lighting: key, soft fill, rim to separate the subject; an HDRI for believable reflections.
  Light decides the mood more than the model does.
- Materials: real roughness variation; pure black, pure white and perfectly sharp edges look fake - bevel.
- Camera: 35-50 mm for natural, 85 mm for product close-ups; slow, motivated moves; shallow depth of field.
- Animate poses first, then spacing. Weight reads through settle and ease.
- Blender headless: script with `bpy`, render a few still frames to check before the full range;
  Eevee for previews, Cycles when reflections or soft light matter.
- Web 3D (three.js): cap pixel ratio at 2, reuse geometry and materials, dispose what you remove,
  pause when hidden, give a still fallback for reduced motion.
