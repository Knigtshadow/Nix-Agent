# How Orion works: the blueprint

Written 2027-01-01 from the code as it is, after choosing "one loop like Claude's, Alpha first, and the agent tests each video step".

## The whole agent: one loop

```mermaid
flowchart TD
    U["You: a message"] --> A["Orion, the agent<br/>tools/server.py"]
    A -->|video or design| AL["Orion Alpha directs first<br/>tools/studios.py, motion_brain.py"]
    AL --> A
    A -->|message, direction, tools, history| M["One model<br/>Solar, Gemini, Claude, local"]
    M -->|a tool request| P["Permission<br/>allow, ask you, refuse"]
    P --> G1{"Too early?<br/>video_gates.refuse"}
    G1 -->|no| T["Orion runs the tool, plugin or skill"]
    G1 -->|yes, and why| M
    T --> G2["Orion tests the film's files<br/>video_gates.after"]
    G2 -->|result, what is done, what is next| M
    M -->|no tool request: wants to stop| G3{"Film finished?<br/>video_gates.unfinished"}
    G3 -->|no: sent back, 3 times at most| M
    G3 -->|yes, or it asks you something| R["Answer to you"]
```

How it works:

1. Your message goes straight to the agent.
2. For a video or design, Orion Alpha gives the direction first. For code, Orion Coder does.
3. The agent sends everything to **one** model. Other models join only as helpers.
4. The model answers with words or with a request to use a tool. It never runs anything itself.
5. The agent checks permission, runs the tool, and sends the result back. This repeats until the model asks for no more tools.
6. In a film, the agent tests the project's files after each studio step. The model does not decide whether a step is done.

Steps 1 and 3 to 5 are the same loop as [Claude's agent](https://code.claude.com/docs/en/agent-sdk/agent-loop). Steps 2 and 6 are Orion's own.

## The video gates

| Step | Done when the files show this |
|---|---|
| Story | A concept, research notes, and a visual and a movement for every shot |
| Frame | The size you asked for, such as 2160x3840 |
| Guide pictures | Every unbuilt shot has its picture, or is built without one (not for flat, 2D or words-only films, nor for falls, liquids, cloth, steam, charts and words) |
| Layers | The picture of every unbuilt shot is taken apart (not for flat or 2D films) |
| 3D build | Every shot has its own moving subject, no layer is blank, and the shot's words are on screen |
| Sound | A sound file is in the film (not when you asked for silence) |
| Check | Somebody looked after the last change, and nothing measured is open |

The tests read files and ask no model, so they are the same whichever model works. They measure completeness, not beauty: that stays with Alpha's advice, the looks and you.

## How a loop ends

| Studio steps in a row that finish nothing | What Orion does |
|---|---|
| 12 | Tells the model to change its method, and names another one |
| 18 | Tells it to describe the fault to another model and follow that |
| 24 | Stops the run and asks you |

Time spent waiting for a render does not count. `tools/loop_guard.py` also stops any job, not only films, after 4 identical calls or errors. It ignores what differs every time, such as the names of saved pictures and the milliseconds.

If you say "ask me first", "wait for my go" or "only the storyboard", Orion is never sent back past that point.

## Which engine gets what

| Engine | Same studio tools and tests | Sent back when it stops early |
|---|---|---|
| Default agent (Claude Agent SDK) | Yes | Yes |
| Orion's own tool loop | Yes | Yes |
| Antigravity (Gemini Neon and others) | Yes, through `omni/requests` | Yes |
| Claude SDK route (only when the default is not ready) | Yes | No |
| Gemini app | A whole film moves to the default agent, with a notice; Gemini then draws and advises | Yes, there |

## A video or design job, step by step

| Step | What happens | Who does it |
|---|---|---|
| 1. Think | Style, type, colours, pace, **material, light, render**, **your own events as the shots**, and the tool for each | Orion Alpha: `motion_brain.advise`, `alpha_look.look_lines`, `alpha_story.direct` |
| 2. Read | Brand folder, logo, colours, words | the model, with `studio_look` and `studio_watch` |
| 3a. Writers' room | Up to 6 free writers at once, each from another angle; 3 judges; the best film is corrected once. About 20 s, no paid tokens | `studio_swarm` with `"task":"ideas"` → `alpha_story.room` |
| 3b. Story | Shots with words, sound and a picture prompt each. The script editor sends back what is missing, invented, worn out or too long, and names the tool for every shot | `studio_story` → `alpha_story.faults`, `alpha_story.tool` |
| 4. Guide pictures | Drawn without text or logo | `studio_pictures` (Gemini) |
| 5. **Take apart** | Every object on its own layer, with colour, height, normal and roughness maps, and a clean background | `studio_layers` → `tools/picture_layers.py`, on this PC |
| 6. **Rebuild in 3D** | Layers become solid forms; products, screens and words are modelled | `studio_blender` → `tools/blender/omni_forms.py` |
| 7. **Materials and light** | 34 high-end materials, 9 light sets, rooms to reflect, haze, bloom | `tools/blender/omni_looks.py` |
| 8. Move | Each part has its own move; camera, reveal, wings and tails. **Falls, collisions, piles, pours, liquids, cloth and wind are simulated** | `omni_scene.py`, `omni_physics.py`, `omni_liquid.py`, Omni Studio |
| 9. Sound | Music, and a hit on each cut | `studio_sound` |
| 10. Judge | Single frames first, then corrections | `studio_look`, `studio_watch`, `studio_swarm` |
| 11. Finish | Ray tracing (drafts are ray traced too), true brand colours, real 4K | `"quality":"studio"`, `"full_size":true` |

The rule behind steps 4 to 7 is in `.orion/rules/picture_to_3d.md`. Renders asked for together wait for their turn, one at a time.

## Orion Alpha from the inside

```mermaid
flowchart LR
    M["Your message"] --> D["Deep reader<br/>70.5 MB, meaning, many languages"]
    M --> F["Light reader<br/>learns your corrections"]
    D --> H["Nine choices: job, kind, style, type,<br/>colour, pace, depth, sound, area"]
    F --> H
    D --> X["Surface eye: 11 material families, 7 lights<br/>looks.npz"]
    D --> K["Library: craft lessons nearest in meaning<br/>know_*.json"]
    H --> P["The plan put in front of your message"]
    X --> P
    K --> P
    M --> W["Writer: your events, brand, story shape, time per shot<br/>alpha_story.py"]
    D --> T["Tool eye: 15 kinds of shot, one tool each<br/>tools.npz"]
    W --> T --> P
```

How good the tool eye is, on 182 new shots it never learned from and was never tuned on (`.orion/brain/exams/shots_exam.json`):

| | First choice right | Right within its first two |
|---|---|---|
| Word rules alone | 86 of 182 | |
| Learned (now in use) | 132 of 182 (English 72 of 105, Arabic 60 of 77) | 154 of 182 |
| Learned, when it is more than 60% sure | 104 of 115 | |

It learned from 841 shots: 120 written by hand, 721 written by the free model and kept only where a second, blind labelling agreed. The exam comes from the same free model, so shots written by people may score lower. Under 40% sure it falls back on the plain words, or asks for a more exact description. Teach it again with `python tools/alpha_story.py learn`.

How good the surface eye is, on 71 briefs it never saw (`python tools/alpha_look.py learn` shows this again):

| | First choice right | Right within its first two | Always guessing the most common |
|---|---|---|---|
| Material (11 families) | 43 of 71 | 54 of 71 | 3 of 71 |
| Light (7 sets) | 40 of 71 | 55 of 71 | 10 of 71 |

Below 45% certainty on material it says so and offers two. A material you name always wins. Follow-up messages in a chat keep the first direction.

## What Alpha knows about Blender

```mermaid
flowchart LR
    B["Blender on this PC"] -->|"describes itself, about 11 s"| A["Atlas: 4,487 parts<br/>nodes, modifiers, commands, settings, add-ons"]
    G["Gemini tasks"] --> N["Notes: how to use it, each name checked in Blender"]
    G --> Q["Practice questions"]
    F["Free model"] --> Q
    A --> T["Blender reader<br/>small language model, trained here"]
    Q --> T
    T --> U["blender_guide<br/>ask in English or Arabic"]
    N --> U
    A --> C["Script check<br/>before any Blender script runs"]
```

- **The atlas is not written from memory.** `tools/blender/know_blender.py` runs inside the installed Blender and writes down every part with its real inputs, values and limits.
- **The guide** (`blender_guide`) turns "make the edges rounder" into the exact part, its settings and a line of code.
- **The script check** stops a script that uses names this Blender does not have and gives the right ones. A model that is sure can send `run_anyway`.
- **After a Blender update:** `python tools/blender_brain.py --refresh`, then `--learn`. Until then only the plain words are used, never an outdated model.
- **Gemini's part:** it writes notes, questions and the exam as tasks in the Gemini app. Nothing it says about a name is kept unless this Blender has that name.

How good it is, on 119 questions Gemini wrote as an exam, never trained on and never used to choose a setting (`python tools/blender_exam.py --model`), with 4,485 parts to choose from:

| | Right first | In its first three | In its first five |
|---|---|---|---|
| Searching by words | 11 | 12 | 15 |
| The trained guide, English (60) | 39 | 47 | 49 |
| The trained guide, Arabic (59) | 20 | 31 | 34 |
| The trained guide, all | 59 | 78 | 83 |

The free model on the same exam: 48 to 53 right alone, 76 to 78 with the guide's five suggestions (three runs). Alone, 21 to 25 of its answers were names this Blender does not have; with the guide, none.

The reader is 53 MB, made here from the small base model already on this PC. Teach it again with `python tools/blender_brain_lab.py train`, then `build` (about 25 minutes on the processor).

## Physics and ray tracing

- Put `"physics":"fall"` on what falls, `"solid"` on what catches it, `{"type":"cloth"}` on fabric. `{"type":"pour"}` drops many pieces, `{"type":"liquid"}` pours and splashes real liquids, `{"type":"steam"}` makes steam, and `"physics":{"wind":[x,y,z]}` blows.
- Weight, grip and bounce come from the material: a steel ball and a rubber ball behave differently.
- Every quality is ray traced on the graphics card. A draft is now faster than the old quick engine and far closer to the final film. `"engine":"quick"` brings the old one back.
- The studio says how long the whole film will take after the first look at single frames.
- **The stage hand.** Before a physics scene is rendered, the studio corrects what models usually forget: a bowl that holds things is solid and stands on the floor, the pour lands in it, the pieces are big enough to fill it, beans are brown, steam starts after the landing, there is a floor, and the camera looks down into the bowl. It says what it changed. `"exact":true` on an object keeps your numbers.

![Honey poured into a bowl, and a ball splashing into milk, made with the studio's liquid object](samples/liquids.jpg)

- **Liquids** are simulated once (40 s for the honey above) and kept: a new colour or light then takes seconds. If the solver crashes, which wild splashes can cause, the studio tries again by itself with smaller steps.
- **Measured, not judged** (1 January 2027): Blender reports a vessel that is mostly outside the picture and words that are never whole in it; words lying behind a film that fills the frame are found too. Both keep the step "3D build" open. A glass that is poured into is brought back into the picture by itself (`camera.exact` switches that off). Four looks at an unchanged film end the run: as finished when every step is done, otherwise with what is missing.

## What stops a weak model from going in circles

Each of these happened in a real run and is now handled:

| What the model did | What Orion does now |
|---|---|
| Sent the story without its shots, ten times | Says so once, with the format. The second time the free writers write the shots from your brief |
| Kept polishing the script to please the editor | The editor speaks twice, then says: build |
| Used an older Blender tool with its own file format | The old tool sends it to `studio_blender` |
| Wrote the camera as an object, which broke every later try | The camera is put in its place; an unknown object is refused before it is saved |
| Believed "nothing moves" while the film was still rendering | That check waits for the render to end |
| Could not see its film because Omni Studio was closed | It gets six moments of the film itself |

## Known limits

- Liquids are simulated in a vessel: pouring, filling, splashes, thick honey. Two liquids mixing, rivers and the sea are not. Steam is a moving mist, not a fluid.
- About 1 in 100 very small pieces can slip through a bowl; above 3 in 100 the studio says so.
- The writers' room uses a free service that allows 50 requests a minute and sometimes refuses. Then Orion writes the script itself.

- A form made from one picture has a guessed back: keep the camera within about 35 degrees of the front.
- The Gemini app cannot use the studio tools. For anything smaller than a whole film it only gets Alpha's direction.
- Outside films, a job that changes its input every time without getting anywhere is only stopped by the limits on turns and tool calls.
- With Omni Studio closed no preview can be drawn; the gates then make Orion say that nobody has seen the whole frame yet.
- The limits of 12, 18 and 24 are a first choice. Tune them in `tools/video_gates.py`.
- Coloured glass and mirrors need `"quality":"studio"`; the quick engine only approximates them.
- A very bright, pure colour as a whole background (such as #FF7A18) comes out slightly paler unless `"filmic": false` is set.
