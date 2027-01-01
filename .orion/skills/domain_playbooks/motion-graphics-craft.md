---
name: motion-graphics-craft
tags: [motion, graphics, animation, animated, kinetic, typography, logo, 2d, scene, mp4]
when_to_use: designing 2D motion graphics and animated scenes with the MotionCheck/MotionFrame/MotionRender tools
description: Scene JSON format, easing choices, layout and timing rules for the built-in motion renderer
status: active
---
# Motion scene JSON
{"width":360,"height":640,"fps":24,"duration":3,"background":"#0b0d14","layers":[
 {"type":"circle","x":180,"y":320,"r":10,"color":"#ff5d8f","anim":{"r":[[0,10],[1,90,"easeOutBack"]],"opacity":[[0,0],[0.4,1]]}},
 {"type":"rect","x":40,"y":520,"w":280,"h":16,"color":"#ffd166","anim":{"w":[[0,0],[1.2,280,"easeOut"]]}},
 {"type":"text","x":180,"y":100,"text":"HELLO","size":6,"color":"#ffffff","align":"center"}]}
- Types: rect (x,y = top-left), circle (x,y = centre, r), text (5x7 bitmap font, caps/digits/.!?-: only; size = pixel scale; align:center centres on x).
- Animatable: x y w h r opacity scale. Keyframe = [time_seconds, value, easing?]; the easing shapes the segment that ENDS at that key.
- Easings: linear easeIn easeOut easeInOut easeOutBack (overshoot) easeOutBounce easeOutElastic step.
# Craft rules
- Work at 360x640 for fast iteration, then MotionRender with scale 1080x1920 for delivery.
- Stagger entrances 0.08-0.15 s; arrivals ease out, departures ease in; one hero element per moment; keep 10% margins.
- Inspect with MotionFrame at 2-3 timestamps before rendering. Layer order = draw order (later on top).
- Palette: one dark background, one accent, one neutral. Avoid more than 3 colours.
