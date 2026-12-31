---
name: reverse_video
description: Reverse engineer a reference video (motion graphics reel, ad, explainer, edit) and rebuild it, checked against the original.
---
# Reverse engineer a video

Measure first, look second, build third, compare last. Never describe or rebuild a video you have not measured.

## 1. Measure
The video must be inside the workspace. Call `video_breakdown` on it. You get the format, every cut, how each shot
moves, its colours, the sound's onsets and tempo, the speech with times, and contact sheets (start, middle, end of
each shot). Onsets and tempo mean a beat only when there is music, not speech alone. The report is also saved as `video_breakdown/<name>/breakdown.json`.

## 2. Look
For every shot, and always for transitions and fast motion, call `video_frames` on that time range (9-12 frames).
Write down only what the frames show: layout in % of the frame, text exactly as written, font weight and class,
colours, what enters from where, easing (equal steps = linear, bunched at the end = ease out, overshoot = spring),
duration and stagger. If you were told a picture was left out, you cannot see: say so, use only the numbers, and
ask for a model that reads images before claiming a visual match.

## 3. Spec
Write `projects/<name>/reverse.md`: canvas, fps, length; palette; type; one row per shot (times, layout, elements,
motion with in/hold/out seconds, transition into the next, sound cue). Cuts that land on onsets are on the beat:
record the beat, not just the time.

## 4. Choose the route
| The reference is mostly | Route |
|---|---|
| Cuts of footage with titles and captions | `video/timeline.json` (the video studio) |
| Flat 2D motion graphics, kinetic type, shapes | After Effects (reel_studio) if connected, else HTML/SVG animation |
| 3D objects, camera moves, lighting | Blender (motion_studio: `blender_film`, then `blender_script`) |
| Charts, UI walkthroughs, data | HTML/CSS/SVG animation |
| Live action or AI-generated footage | It cannot be recreated by code. Rebuild the edit and graphics over footage the user supplies, and say so |

Tell the user the route and what will not match before building something long.

## 5. Build and compare
Build the first shot, render, then call `video_frames` with `compare` set to your render: original above, rebuild
below, with a difference score per frame (0 is identical). Fix the largest difference first. Repeat until each shot
is under about 0.15 and looks right, then move on. Finish with one full-length compare.

## Use of the source
Rebuild structure, timing and style. Do not copy someone else's logo, brand, footage, characters or music into the
result unless the user says they own them: substitute the user's own.
