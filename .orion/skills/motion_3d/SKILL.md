---
name: motion_3d
description: Turn a product photo or icon into a real 3D object in Blender and animate it like a studio does (cubes assembling, scan, exploded view, lids that open, light waves), with matching sound and a scoring loop. Use for every product, device, icon or logo shot in Omni Studio.
---
# 3D objects and advanced reveals

A picture that only zooms and slides reads as a slide show. Model the object, then let the animation explain it.

## 1. Model from the photo
1. Look at the photo closely. Write down: the outer proportions (width : depth : height), each separate part from the bottom up, its corner radius, material, colour, and where the seams, vents, lights, feet and screen are.
2. Choose a unit (front width = 3) and convert every size to it. The front faces -y, up is z.
3. Build each part as its own object: `panel` for housings, lids, glass, trays and screens (`holes` for windows and wells, `taper` for slight draft), `cylinder` with `copies.grid` for wells, vents and feet, `curve` with `grow` keys for lines on a screen. Put all of them in one `group`; give a lid its own `group` on the hinge line.
4. Real things have soft edges: `edge` 0.02 to 0.05 on housings, 0.01 on screens. A razor edge catches no light and looks fake.
5. Materials: `paint` for white housings, `brushed` for aluminium, `screen` for black glass, `frosted` for clear lids, `glow` for light bars. Two or three materials and one glow colour are enough.
6. Render two frames with `"only":[1.0, 3.0]` and put them beside the photo. Fix proportions first, then materials, then light. Do not go on until someone who knows the product would recognise it.

## 2. Choose a reveal that means something
| Reveal | Use it for | How |
|---|---|---|
| Cubes assemble (`voxels`) | the hook, a product's first appearance, "built from data" | 0 to 1.2 s, 1500 to 2300 cubes, then a clean hold |
| Exploded view comes together (`explode`) | engineering, quality, what is inside | start apart, 0.4 s to read it, parts lock one after another along one axis |
| Scan line (`scan`) | diagnostics, security, analysis | 0.6 to 1 s, the glowing line leads the surface |
| Shell in blocks (`blocks`, axis `out`) | protection, encryption | from the centre outwards |
| Light wave (`light_up`) | a process running: wells, keys, progress | 0.8 to 1.2 s across, two brand colours |
| Lid or door opens (keys on the hinge group) | "how it works" | ease cubic, overshoot 3 degrees, camera rises to look inside |
| Lines draw on the screen (`grow`) | results, proof | start each line 0.12 s after the last |
| Breaks into cubes (`voxels` with `out`) | the way out, into the logo | last second, cubes leave upwards |
On flat layers use the effects pixels, scan, slices, dots, iris with keys on `done` (1 hidden, 0 shown). On live 3D layers use the keys build, explode and open.
Never use the same reveal twice in a row. One reveal a shot; after it, let the viewer look.

## 3. Timing of a 3.5 second product shot
0.0 to 1.2 reveal · 1.2 to 1.5 lands (hit, tiny camera push) · 1.5 to 2.9 one thing happens (lid, light, graph) · headline arrives at 0.25, fact card at 0.9 to 1.0 · slow drift until the cut.
Cut on a fixed beat: 120 beats a minute means cuts on half seconds.

## 4. Camera and light
- Lens 32 to 50. Camera moves on a curve with `ease` sine; end closer than it began. Do not spin the object: move the camera 10 to 30 degrees around it.
- Start tight on a detail and pull back to the whole object for a dark, dramatic shot.
- Light: one large key from the upper left, a weak fill, a strong rim behind. Dark scenes need the rim or the shape vanishes. `ambient` keeps shadows from going black.
- Leave the top 30% and the bottom 25% of a vertical frame calm for the words.

## 5. Sound (studio_sound does this; check its numbers)
- -14 LUFS, peak at or under -1 dBTP, 1.4 to 2 sounds a second, at least 5 LU between quiet and loud parts. A flat track sounds cheap.
- A hit may start 30 to 100 ms before the picture lands; never after it. Risers end on the cut. Take the music almost out for 0.15 to 0.3 s before the drop.
- One big hit a section. Clicks and locks sit just above the music, 3 to 8 dB. All tuned sounds are in the song's key.
- Only songs and effects the user may publish with. If the licence is not clear, say so.

## 6. The crew
Write exact `visual` and `animation` text for each shot, place backgrounds and 3D films, then `studio_swarm`. Free and local models do the keys, type and timing; a local model that can see scores each shot. Your own job is the storyboard, the 3D models and the final judgement.

## 7. Score honestly, fix the lowest number, repeat
Give 0 to 10 for: hook in the first second · recognisable product · light and material · motion with meaning · readable words · variety between shots · brand · sound in sync · clean finish (nothing cut off, no flicker, no empty frame).
Compare with real work of the same kind, not with the last version. 10 means a top studio could have delivered it. Never raise a score without a change you can point to. Stop when nothing is under 8 or three rounds bring no gain, and tell the user what is still weak.

## Review the render

After each render run `python tools/frame_review.py video.mp4`: measured checks plus a local vision model on 8 frames. Fix only what it lists and render again. Stop when the verdict is `pass` or `stop` (three rounds); on `stop`, tell the user what is left. If it says an earlier version was better, go back to the `.best` copy.
