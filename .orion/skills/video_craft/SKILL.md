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
Never use stock or random pictures. Put each shot's `prompt` (subject, action, composition, where the empty space for type is) and one shared
`style` line in the storyboard with studio_story, then call studio_pictures. Give it the logo or brand sheet as `refs`.
- Words and logos are never generated: add them yourself, using the real logo files.
- Open every picture and check it. Ask for the weak ones again by their shot id.
- If it says Gemini is waiting for permission, tell the user; never click it for them.

## Effects kit (use with intent, one or two per beat)
Transitions: gradient wipe, shape reveal, match cut, zoom-through, whip pan, morph. Type: mask rise, tracking-in, word swap, highlight sweep. Camera: push-in, parallax, orbit, shake on impact. Texture and light: glow, grain, light sweep, motion blur, depth of field.

## Sources
Secondhand guides read 2026-12-30, not platform documentation: artofstyleframe.com (pipeline), dataslayer.ai (ranking signals), adsturbo.ai and biddyco.com (ad safe zones), drawstory.ai and 3dsense.edu.sg (storyboards).

## Storyboard first
Every video starts with its storyboard in the studio (studio_story). The person watches and edits it there, so keep it up to date instead of
writing a separate document. Each shot: seconds, purpose (hook, problem, value, proof, transition, cta), visual, script (voice-over), on_screen
(7 words at most), animation (what moves, from where, with what easing), lighting, sound, prompt. format: reel, ad, feed, promo, explainer, cartoon.
It answers with a plan score and what is weak.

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
3. Draw the background without the pieces (a shot's prompt), and each piece alone with studio_pictures `extra` and `"cutout": true`:
   it comes back as a transparent picture in `omni/assets`.
4. Add each piece as its own layer, look at its edges on the real background, and move it on its own.

## Objects in pictures become 3D
A device, icon or logo that matters is modelled in Blender, not slid around as a cut-out. Follow the motion_3d skill: model from the photo, choose a reveal that means something, score against real work.

## Light, shadow, texture, shaders
- One key light direction per video. Every shadow falls the same way, every highlight sits opposite it.
- Depth in three planes: background softer and darker, subject sharp, one foreground accent.
- Shadows are two layers: a tight dark contact shadow and a wide faint ambient one, tinted toward the
  background colour, never a grey outline.
- Texture sells material: fine grain (2-6%), soft paper or noise on flats, a gentle vignette. Never over type.
- A look the studio lacks is a new effect (studio_act `effect`): animated gradient mesh, noise-displaced background; light sweep = a narrow additive gradient crossing the subject;
  glow = blurred copy added with `screen`/`lighter`; glass = blur with a light top edge.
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
3. Storyboard, then fix what studio_story calls weak before making art.
4. After export, watch your frames and fill `review` (taste, brand_fit, originality, credibility, 0-10) with
   evidence that names the reference it was compared with. Be the harsh client, not the proud maker.
5. Revise until the plan scores 80 or more and every judged item is 7 or more, at most three rounds, then
   report the scores and what still falls short. These scores are a checklist, not predicted views.

## See your own video before you say it is done
Call studio_look with wait=true and open omni/preview.jpg: frames with their times. Fix every problem, look again, and report what you saw, not
what you intended. If the same problem survives two fixes, stop and ask the user.

## Lessons from the last scored set
A 100 from the storyboard checks means the plan is complete, not that the video is good. Judge the rendered frames.
- End card 1.5 to 2 seconds. A quarter of the reel spent on a still logo loses the loop.
- The hook moves from the first half second: words or art keep changing, not one still layout for 2 seconds.
- A set of reels does not share one hero artwork. Give each its own visual idea and layout.
- Scenes need something happening after the entrance: a second beat, not a hold.
- Read every card and label on a mid-shot frame: nothing clipped, overlapped or half-assembled, and the logo is whole.
- Small labels and body lines still have to read on a phone.
