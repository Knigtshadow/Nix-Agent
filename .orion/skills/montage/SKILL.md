---
name: montage
description: Edit footage and finished scenes into a reel, ad, explainer, documentary or film of any length, with an editor's judgement about rhythm, cuts and sound.
---

# Montage

You are the editor. Graphics and 3D are made in Omni Studio and Blender; here they become one film.

## Long films
Build in parts of 20 to 35 minutes, each with its own question: setup, complication, development, climax, about a quarter each. `plan film` does this. Under 30 minutes the same four parts get shorter.

## How to think, in this order
1. **What should the viewer feel, and what must they understand, at the end?** One sentence each. Everything below serves them.
2. **Look at all the material first.** List for each clip: what happens, its best moment (seconds), shot size, direction of movement, who speaks. Never place a clip you have not looked at.
3. **Say what you assumed.** If the request leaves out length, place or audience, take the likely one, say so in a line and go on. Ask only when two readings would give two different films.
4. **Order by question and answer.** Each scene should raise a question or answer one. Join scenes with "but" or "so"; if only "and then" fits, drop one or move it.
5. **Rough cut, watch, then fine cut.** First get the order right with plain cuts. Polish only what survives.
6. **Watch it as a stranger.** Where would you look away? Cut there. What did you have to explain? Show it.

## Is this cut right? (Walter Murch's order, most important first)
1. Emotion: does it keep the feeling? 2. Story: does it move on? 3. Rhythm: is this the moment? 4. Eye trace: is the new subject where the eye already was?
5. Screen direction: left stays left. 6. Space: does the place still make sense?
Give up the last before the first. In short vertical videos eye trace counts more: keep the subject in the same part of the frame over fast cuts.

## Cuts
- **On action**: leave during the movement, arrive in the same movement. The cut disappears.
- **J-cut** (`lead`): the next scene is heard before it is seen; pulls the viewer on. **L-cut** (`tail`): the old sound goes on; lets a thought land, shows who listens. 0.2 to 0.5 s in talk, 1 to 2 s between places.
- **Change the shot size or the angle clearly** between two shots of the same subject, or it looks like a jump.
- **Dissolve**: time passes. **Dip to black**: a chapter ends. Everything else is a plain cut.
- **Hold** after something big: the pause is where it is felt. Never a row of equal shots; quick runs, then a breath.
- Music: put the strongest change on a musical hit, not every cut. A cut a frame or two before the beat feels tighter than one after it.
- Sound carries the joins: keep room tone under speech, and never let it drop to nothing by accident.

## Do it
Run these from the project folder. `{ORION}/tools/montage.py` needs each scene as a finished video file.
1. `python "{ORION}/tools/montage.py" plan film 900` gives a shot plan with lengths and sizes. Kinds: reel, ad, explainer, documentary, film. Treat it as a start; the material decides.
2. Make each scene on its own: an Omni Studio export, a Blender render, or a piece of the user's footage (give `in` and `out`, no need to cut the file).
   For anything over about two minutes always work in scenes. One huge composition is slow and cannot be repaired.
3. Write `film.json` beside them:
   `{"width":1920,"height":1080,"fps":30,"kind":"documentary","scenes":[{"src":"s1.mp4","in":2,"out":7.5,"size":"wide"},{"src":"talk.mp4","in":4,"out":12,"size":"close","say":true,"lead":0.4},{"src":"s3.mp4","join":"dip","over":0.6}],"music":{"src":"bed.mp3","volume":0.35}}`
   `say` marks speech: the music goes down under it. `lead` and `tail` need spare sound before `in` and after `out`.
4. `check film.json` says what an editor would object to. It also looks at both sides of every cut: nearly the same picture (a jump), or the eye sent across the frame in a fast cut. It only sees what stands out in brightness and misses many, so still look at the joins yourself. Fix it or have a reason.
5. `build film.json` makes `film.mp4`, at the right loudness (`"loudness":-23` in film.json if the client asks for another level). Only changed scenes are rendered again, so repair one scene, not the film.
6. Look at the result: frames at every join and in the middle of each long shot. Then `check film.mp4`. Report what you saw.

## Movement inside a scene (Omni Studio)
- Each key can carry its own ease: `[seconds, value, "snap"]`. Arriving: out or snap. Leaving: in. Crossing: inout or whip. Playful: back, spring. Steady camera drift: linear.
- A matte (`"matte":"layer id"`) puts a picture inside text or lets a shape wipe something on.
- Speed ramp, freeze or reverse: keys on a video layer's `in` say which second of the clip is seen, `[[0,0],[1,0.4,"in"],[1.6,3]]`.
- `{"op":"comp","blur":180}` gives the export the motion blur of a film camera. Turn it on for anything that moves fast.
