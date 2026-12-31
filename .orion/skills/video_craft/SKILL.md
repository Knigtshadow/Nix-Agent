---
name: video_craft
description: Production roadmap, video styles and storyboarding for motion graphics, promos, ads, reels and cartoons.
---

# Video craft

## Roadmap (do the steps in order; each leaves a file)
1. **Brief** (BRIEF.md): audience, the one takeaway, placement, length, brand files, deadline. Take what you can from the project; ask only for what is missing and matters.
2. **Script** (CONCEPTS.md): hook, beats, voice-over or on-screen words, call to action. About 60-90 words for each 30 s of voice.
3. **Style frames**: 2-3 finished stills that fix palette, type, shapes, light and texture.
4. **Storyboard**: see below. Structure is decided here, not while animating.
5. **Animatic**: the boards on a timeline with scratch sound. Fix pacing now.
6. **Assets**, then **animation and compositing**, then **sound** (music, effects, voice).
7. **Review** every 0.25 s of frames, fix, re-render. **Deliver** each platform size.

## Pick the style (name it in the brief, then stay in it)
| Style | Use for | Key moves |
|---|---|---|
| Kinetic typography | hooks, manifestos, lyrics, cheap social ads | words scale, slide and mask on the beat |
| Flat vector 2D | software and service explainers | simple shapes, morphs, icon builds |
| 2.5D parallax | photos and illustrations with depth | layers at different speeds, virtual camera |
| 3D / CGI | physical products, logo reveals | orbit, macro, material and light |
| Cel / cartoon | characters and stories | pose to pose, squash and stretch |
| Mixed media collage | culture, fashion, editorial | cut-outs, paper, grain, stop-motion steps |
| UI and data motion | app demos, results | cursor paths, cards, charts with real data |
| UGC ad | direct response | creator to camera, demo, burned-in captions |
| Line art / whiteboard / isometric / clay | teaching, process | draw-on, assembly, hand-made timing |

Explainer, promo, ad and reel are jobs, not looks: any style can do them.

## Shape of each format
- **Reel** (organic, 9:16, 7-30 s): hook at 0 s, one idea per beat, a loop or a send-worthy end. Watch time, sends and likes matter.
- **Ad** (9:16): hook, problem, proof, call to action; brand cue inside 3 s; works muted. Keep text in x 65-1015, y 269-1248 of 1080x1920.
- **Promo** (15-60 s): promise, three reasons shown (not told), offer, date or action.
- **Explainer** (60-90 s): problem, turn, how it works in three steps, proof, next step.
- **Cartoon**: script, character sheet (turnaround and expressions), voice, boards, animatic, backgrounds, pose-to-pose animation, colour, sound.

## Animation principles to apply
Anticipation before a big move; ease in and out; overshoot and settle; overlap (parts arrive 2-4 frames apart); arcs; squash and stretch for soft things; one staged focus at a time; exaggerate for small screens.

## Storyboard
One panel per shot or beat, in STORYBOARD.md and as images. Every panel states:
`number | start-end s | shot (WS, MS, CU, ECU, top-down) | what we see | camera move | element motion | on-screen words | sound | transition out (cut, wipe, match, morph)`
- Panel 1 is the hook and already in motion. Vary the shot size from panel to panel.
- Draw a second panel when a movement's start and end differ.
- The frames must read as one film: same light, palette, lens and material in every prompt.

### Frame images: Gemini app, Neon, in the background
Never use stock or random pictures. Write `panels.json` in your output folder:
`{"style": "palette, light, material, lens - shared by all", "panels": [{"name": "r1_s1", "prompt": "subject, action, composition, where the empty space for type is"}]}`
then run, and wait for it:
`python "{ORION}/tools/storyboard_images.py" panels.json storyboard_frames`
- Batch up to 8 panels per run. Words and logos are never generated: add them yourself, using the real logo files.
- Open every frame and check it. Regenerate the weak ones under new names.
- If it says Gemini is waiting for permission, tell the user; never click it for them.
- Then compose STORYBOARD sheets (frame, type and panel notes) and animate from them, using the frames as backgrounds or style reference.

## Effects kit (use with intent, one or two per beat)
Transitions: gradient wipe, shape reveal, match cut, zoom-through, whip pan, morph. Type: mask rise, tracking-in, word swap, highlight sweep. Camera: push-in, parallax, orbit, shake on impact. Texture and light: glow, grain, light sweep, motion blur, depth of field.

## Sources
Secondhand guides read 2026-12-30, not platform documentation: artofstyleframe.com (pipeline), dataslayer.ai (ranking signals), adsturbo.ai and biddyco.com (ad safe zones), drawstory.ai and 3dsense.edu.sg (storyboards).

## Video Studio timeline effects
Set these on clips in `video/timeline.json`; the editor previews them and Export renders them.
- video clip: `look` cinematic|warm|cool|vivid|mono|vintage, `motion` zoom-in|zoom-out|pan-left|pan-right,
  `transition` fade|slide-left|slide-up|zoom with `transDur` seconds, `vignette` 0-1, `grain` 0-1.
- title: `anim` fade|rise|pop.
- frame: `width`/`height`, 1080x1920 for reels.

## Storyboard first, in the Video Studio
Every video starts as `video/storyboard.json` in the project folder. The person edits it in the studio's
Storyboard section, so keep it up to date instead of writing a separate document.

```json
{"title": "", "concept": "", "audience": "", "format": "reel",
 "shots": [{"seconds": 2, "purpose": "hook", "visual": "what we see", "script": "voiceover",
   "on_screen": "7 words at most", "animation": "what moves, from where, with what easing",
   "lighting": "key light, shadow, texture", "sound": "music or effect",
   "image": "video/frames/s1.png", "motion": "zoom-in", "transition": "none", "look": "cinematic",
   "elements": [{"name": "phone", "type": "icon", "src": "video/layers/phone.png", "anim": "pop",
     "x": 0.5, "y": 0.6, "width": 0.45, "delay": 0.3, "shadow": 0.5}]}],
 "review": {"taste": {"score": 7, "evidence": "against which reference, and why"}}}
```
format: reel, ad, feed, promo, explainer, cartoon. purpose: hook, problem, value, proof, transition, cta.
element anim: pop, none, fade, rise, slide-left, float.

```
python "{ORION}/tools/storyboard.py" score
python "{ORION}/tools/storyboard.py" build
```
`build` turns the storyboard into the timeline (frames, layers, on-screen words) and keeps the old one as `.bak`.

## Read pictures before using them
- Open every image you plan to use and write in `visual` what is actually in it. A file name is not evidence.
- Screenshots, chat attachments, app windows and unrelated project files are never artwork.
- Given a storyboard sheet or a reference frame: go panel by panel and record framing, subject, words,
  arrows (movement) and timing into shots before building anything.
- If your model cannot view images, say so and stop. Do not guess what a picture shows.

## Break artwork into layers that can move
A flat picture can only zoom and pan. Motion graphics needs separate pieces:
1. List the pieces of the shot: background, subject, icons, shapes, words.
2. Words are never baked into art: use `on_screen`.
3. Generate the background without the pieces, and each piece alone, centred on a flat plain colour that
   does not appear in it (`storyboard_images.py`).
4. Cut and key each piece to a transparent PNG:
   `python "{ORION}/tools/storyboard.py" cut piece.png boxes.json video/layers`
   with boxes.json `[{"name": "phone", "box": [0, 0, 1, 1], "key": true}]` (box = left, top, right, bottom as fractions).
   To lift pieces out of an existing frame, give each its own box; keying only works on a flat background.
5. Open the cut PNG and check its edges. Put it in the shot's `elements`.

## Light, shadow, texture, shaders
- One key light direction per video. Every shadow falls the same way, every highlight sits opposite it.
- Depth in three planes: background softer and darker, subject sharp, one foreground accent.
- Shadows are two layers: a tight dark contact shadow and a wide faint ambient one, tinted toward the
  background colour, never a grey outline.
- Texture sells material: fine grain (2-6%), soft paper or noise on flats, a gentle vignette. Never over type.
- HTML renders (canvas/WebGL): animated gradient mesh and noise-displaced backgrounds in a fragment shader
  (`uTime`, `uResolution`, value noise or fbm); light sweep = a narrow additive gradient crossing the subject;
  glow = blurred copy added with `screen`/`lighter`; glass = `backdrop-filter: blur()` with a light top edge.
  Drive every shader from the frame's time, never from the wall clock, so exports repeat exactly.
- One hero effect per shot. An effect that does not point the eye or show the brand is removed.

## Taste
- One idea per shot; one focal point; large empty space is chosen, not left over.
- Two type weights, one accent colour from the brand, consistent margins and grid.
- Ease everything (fast out, soft landing); stagger pieces 60-120 ms; hold long enough to read.
- Cut on movement or on the beat. Vary shot size: wide, close, detail.
- Show real work and real facts. Invented numbers and borrowed client names are failures.

## Compete, don't just animate
1. Before storyboarding, search for at least three current strong videos in the same niche and format. Write
   what each does in the first two seconds, its pacing, type, motion and ending, with links. If you could not
   watch one, say so and do not describe it as seen.
2. Choose what you will do differently. Copy structure, never footage, words, characters or music.
3. Storyboard, then run `score`. Fix failed checks before making art.
4. After export, watch your frames and fill `review` (taste, brand_fit, originality, credibility, 0-10) with
   evidence that names the reference it was compared with. Be the harsh client, not the proud maker.
5. Revise until the plan scores 80 or more and every judged item is 7 or more, at most three rounds, then
   report the scores and what still falls short. These scores are a checklist, not predicted views.

## See your own video before you say it is done
From the project folder run `python {ORION}/tools/studio_vision.py`. It renders video/timeline.json with the export engine, writes video/previews/preview.mp4 and video/previews/sheet.png (frames with their times) and lists problems. Open sheet.png and look at it. Fix every listed problem, run it again, and report what you saw, not what you intended. If the same problem survives two fixes, stop and ask the user.

More timeline effects: titles "anim" also takes typewriter, bounce, shake, boxed; a video clip's "transition" also takes slide-right, flash. Use one accent animation per shot, not all of them.

## Lessons from the last scored set
A 100 from the storyboard checks means the plan is complete, not that the video is good. Judge the rendered frames.
- End card 1.5 to 2 seconds. A quarter of the reel spent on a still logo loses the loop.
- The hook moves from the first half second: words or art keep changing, not one still layout for 2 seconds.
- A set of reels does not share one hero artwork. Give each its own visual idea and layout.
- Scenes need something happening after the entrance: a second beat, not a hold.
- Read every card and label on a mid-shot frame: nothing clipped, overlapped or half-assembled, and the logo is whole.
- Small labels and body lines still have to read on a phone.

## Real After Effects (installed on this PC)
You can build and render with After Effects itself, without opening its window:
- `python {ORION}/tools/ae_engine.py find glow` searches its effects; `describe "ADBE Glo2"` lists an effect's settings. Never guess a match name or setting: look it up.
- `python {ORION}/tools/ae_engine.py render scene.json video/exports/name.mp4` builds the scene and renders it. Run `python {ORION}/tools/ae_engine.py` alone for the scene format. Read the "skipped" list in the result.
- In video/timeline.json a video, element or title clip may carry "ae":[{"match":..., "set":{...}}]; the studio's "Render with After Effects" button uses it.
After rendering, extract frames with FFmpeg and look at them. AE must be closed while you script it.
