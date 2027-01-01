# Motion graphics director: design

Status: waiting for approval. Nothing here is built.

Items marked **(my call)** were chosen by the writer, not by the user. Change any of them.

## Why

Orion has many video tools but no judgement. It should turn an idea into a finished motion graphics video that
needs little correction. The user picked motion graphics made from an idea as the first job. Editing real footage
comes second, and merging Orion's databases comes after that.

## What exists today, and what is wrong

| Finding | Evidence |
|---|---|
| Arabic text is drawn unjoined and in the wrong order | `drawText` in `Frontend/js/omni-engine.js` draws one character at a time, left to right. Running that function on "أسعار الذهب" gave separate letters in reverse. |
| The reel checker misses weak work | `reel_check.flags` returned no problems for all three versions of `projects/ember_reel`. It tests size, length and blank screens only. |
| Better checks exist but are not used together | `studio_vision` (small text, stillness, sound) only reads the timeline format. `measure` in `omni-store.js` only finds cut-off, covered or edge-showing layers. |
| Instructions conflict | `omni_tools.BRIEF` forbids render scripts. `template_picker` and `reel_studio` tell the agent to use them or After Effects. |
| Checking needs the studio on screen | `studio_look` returns no picture when Omni Studio is closed. |

## Goals

1. One request ("make a 15 s promo about X", in Arabic or English) leads to a finished MP4 and an editable project.
2. The user approves twice: the storyboard, and the final video.
3. Weak work is caught by Orion before the user sees it.
4. A correction made once is not needed again for that brand.
5. A number shows whether the agent is getting better.

## Not in this version

- Talking-head editing, captions from speech, speaker cutouts and B-roll matching.
- Merging databases, or changing the coding agent or the engines.
- Copying a template exactly. A template can be used as a style reference.
- New visual effects, unless a test job cannot be done without one.

## What would make this a failure

- The video passes every check and still looks empty or generic.
- The agent makes a flat MP4 the user cannot edit.
- The checks are so strict that jobs loop, or so loose that the coffee reel passes.
- The user's original files are changed, moved or copied.

## Approaches considered

| Approach | Trade-off | Result |
|---|---|---|
| **Omni's layers are the master** | Reuses the most and every result can be edited. Arabic text and closed-studio rendering must be fixed. | **Chosen** |
| After Effects is the master | Best effects. Slower, tied to one program, and not editable inside Orion. | An export target instead |
| A script for each video | Most flexible. Hard to edit, and starts from nothing each time. | Rejected |

## How a job runs

```text
Brief -> Style -> Storyboard -> [user OK] -> Build -> Sound -> Check <-> Fix (3 at most) -> [user OK] -> Export
```

1. **Brief.** Audience, message, length, placement, language and brand. Taken from the project first. Only missing
   facts that change the video are asked for. Facts and prices are never invented.
2. **Style.** Two fonts at most, colours, type sizes, and motion character, from saved brand rules, a chosen
   template, or a new proposal.
3. **Storyboard.** Shots with words, picture, movement, sound cue and seconds. It is shown with one still frame per
   shot, because taste is easier to judge from pictures than from text. Work stops here until the user approves.
4. **Build.** Shot by shot, in Omni layers. Blender is used where an object matters. FFmpeg does the final encode.
5. **Sound.** Uses the existing sound designer. Every video has sound unless the user asks for silence.
6. **Check and fix.** See below. After three rounds, the remaining problems are listed honestly.
7. **Export.** MP4, the Omni project, and an After Effects project on request.

## The parts

### 1. Arabic and mixed text (first)

- Arabic draws joined and right to left, including Arabic mixed with numbers and English.
- Arabic animates by word or by line. "By letter" falls back to "by word" for Arabic **(my call)**, because moving
  joined letters apart breaks the word.
- English letter-by-letter animation stays as it is now.
- `align: left` and `right` keep meaning the physical side **(my call)**.
- The After Effects export must keep Arabic correct too, or say clearly that it could not.

### 2. One checker

One module gives one list of problems. Each has a time, a layer when known, a level (`reject` or `warn`) and a plain
fix. It works in two ways: on an Omni project (exact layer positions) and on any finished MP4 (frames and sound).

| Check | Reject when | Omni | MP4 |
|---|---|---|---|
| Text size | under 40 px on a 1080 px wide frame | yes | no |
| Text position | cut off, or under the app buttons on a vertical reel | yes | no |
| Text covered | another layer hides it, or contrast is too low to read | yes | no |
| Reading time | more than 3 words a second | yes | no |
| Arabic | the font lacks a needed letter | yes | no |
| Empty frame | the shot's content fills too little of the frame | yes | yes |
| Stillness | nothing moves for 3 s or more | yes | yes |
| Opening | the first frame is blank, or shows no subject within 0.5 s | yes | yes |
| Sound | missing, clipping, or far from -14 LUFS | yes | yes |
| Format | wrong size, frame rate or length for the brief | yes | yes |

The "empty frame" limit is not guessed here. It is set by measuring the coffee reel, which must fail, against at
least five of the user's own templates, which must pass. The other numbers are starting values **(my call)** and are
checked against the same videos. If a good template breaks a rule, the rule is changed.

Measured checks come first because they are free and repeatable. Then a vision model that did not build the video
looks at the contact sheet and scores hierarchy, style match, and whether each shot has one clear idea. Its opinion
can start a fix round, but only a measured problem can reject **(my call)**.

### 3. One set of rules

A single motion graphics director skill replaces conflicting guidance for this kind of job. It owns the order of
work above. The craft notes in `.orion/brain` stay. `reel_studio` and `motion_studio` load only when the user names
After Effects or Blender, and must not repeat or contradict the director's steps. All engines get the same rules.

### 4. Rendering with the studio closed

Stills, contact sheets and exports must work when the user is not looking at Omni Studio. They must use the same
drawing code as the studio, so the check sees exactly what the user gets. How to do that is left to the builder.

### 5. Taste memory

- When the user corrects a video, Orion proposes one short rule, such as "Ektifa: headlines at least 160 px".
- It is saved only after the user agrees **(my call)**, so one-off changes do not become habits.
- Rules belong to a brand or project, are plain text, and can be edited or deleted.
- They are kept in the project's folder for now, so the later database merge can import them.

### 6. The video score

Ten fixed briefs, run the same way each time **(my call on the mix)**:

| | Arabic | English |
|---|---|---|
| Product promo, 15 s vertical | 1 | 1 |
| Explainer, 30 s | 1 | 1 |
| Kinetic type, 10 s vertical | 1 | 1 |
| Logo reveal, 5 s | 1 | 1 |
| Data or statistics, 15 s | 1 | 1 |

- 60 points for measured checks, and 40 for looks.
- The user can rate any result from 1 to 10. When ratings exist, they replace the vision model's looks score.
- Time, tokens, fix rounds and the model that answered are recorded with every score.
- The first run is made before the director is built, to have an honest starting number.

## Done means

1. "أسعار الذهب 2027 Gold" draws correctly in the studio, in the MP4, and with every text animation.
2. All three coffee reel versions are rejected, for missing sound and for empty frames.
3. At least five of the user's templates pass.
4. An idea in one sentence reaches an exported video with only the two approvals.
5. The ten-brief score is clearly higher than the starting run, with no category getting worse.
6. A saved brand rule is followed in the next video without being repeated.
7. Existing tests still pass, and old Omni projects still open and look the same, except for Arabic.

## Order of work

1. Arabic text.
2. The checker, tuned on the coffee reel and the templates.
3. Rendering with the studio closed.
4. The ten briefs and the starting score.
5. The director's rules, storyboard stills and the two approvals.
6. Taste memory.
7. The second score, and a comparison with the first.

Steps 1 and 2 are useful even if the rest is never built.

## Constraints

- Original media is never changed, moved, copied or deleted.
- Existing safety approvals stay on.
- The working tree has many uncommitted changes. They are kept, and nothing is committed unless the user asks.
- Testing uses a spare server, not the user's running app.
- Standard library, FFmpeg, Blender and the installed Python packages come first. A new dependency needs a yes.

## Left to the builder

File and function names, how closed-studio rendering works, how Arabic is split and measured, the exact measure for
"empty frame", and how the checker's results are shown in the studio.
