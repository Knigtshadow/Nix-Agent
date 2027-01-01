# Editing and animating like a professional: research and what Orion does with it

Started 2027-01-01. Part 1 comes from web searches. Part 2 is for the Gemini Deep Research report, still running when this was written.

## Part 1: web findings and where they went

| Finding | Source | In Orion |
|---|---|---|
| Murch ranks a cut by emotion 51%, story 23%, rhythm 10%, eye trace 7%, 2D plane 5%, 3D space 4%. This is one editor's rule of thumb, not a measurement. | [StudioBinder](https://www.studiobinder.com/blog/walter-murch-rule-of-six/) | Order of thinking in `.orion/skills/montage/SKILL.md` |
| The low place of eye trace is disputed. | [No Film School](https://nofilmschool.com/2018/08/editing-eye-trace-mind-rule-six-incorrect) | Noted only |
| Film shots have become shorter, now about 4 s on average, and shot lengths tend towards a 1/f pattern. | [Cornell](https://news.cornell.edu/node/271563), [figure](https://pmc.ncbi.nlm.nih.gov/articles/PMC6001644/figure/cogs12586-fig-0002) | Background for pacing by kind of film in `tools/montage.py` |
| J-cuts bring the next sound in early; L-cuts let the last sound run on. | [Adobe](https://www.adobe.com/creativecloud/video/discover/j-cut-and-l-cut), [Vimeo](https://vimeo.com/blog/post/guide-to-film-cuts) | `lead` and `tail` on a scene |
| Agents for long edits are an active research subject. | [Crayotter](https://aclanthology.org/2026.aacl-demo.1.pdf), [second paper](https://arxiv.org/pdf/2606.07636), [Thinking on Shots](https://huggingface.co/papers/2608.26809) | Related idea: plan, check, then build |
| After Effects describes an ease by speed and influence. | [Scripting guide](https://after-effects-scripting-guide.readthedocs.io/other/keyframeease.html) | `_ae_ease` in `tools/omni_export.py` |

## What was measured

- Motion blur: a moving 60 px ball is drawn wider on both engines.
- Time remapping: six moments, including a hold and reverse, landed within one grey level on both engines.
- Export in the browser: 90 Full HD frames with motion blur in 10.3 s. The save to disk was simulated, so encoding the MP4 is not in that time.
- Montage: 240 scenes, 20 minutes, 720p, built in 2 min 4 s from test scenes.

## Not checked

- The After Effects export has run only against a stand-in, not After Effects itself.
- No full film has been made from a real brief with these tools.

## Part 2: the gaps, from the sources Gemini found

Gemini Deep Research stopped moving at 102 websites for over 35 minutes and never wrote a report. Its list of sources was used for more searches.
Only search results and abstracts were read, not the full papers.

| Finding | Source | In Orion |
|---|---|---|
| Seven popular films (1927 to 2011) divide into large parts of about 20 to 35 minutes. One common model has four of about equal length. | [Cutting and Armstrong 2019](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC6751234/) | `plan film` now uses four quarters |
| Editing and where viewers look are strongly linked. Programs that predict gaze struggle with film. | [Bruckert and others](https://arxiv.org/abs/2102.13378) | `seams` in `tools/montage.py` looks at both sides of each cut, and words it as something to look at, not a verdict |
| Viewers follow a subject across a cut by movement, gaze and sound. | [Attentional theory of continuity](https://ualresearchonline.arts.ac.uk/id/eprint/21187/2/6679.pdf) | Already in the montage skill |
| Netflix asks for dialogue at -27 LKFS, within 2 LU, peaks under -2 dB. European broadcast asks for -23 LUFS. | [Netflix](https://backlothelp.netflix.com/hc/en-us/articles/360050414014-Loudness-and-True-Peaks-How-to-Measure-and-When-to-Flag), [ITU report](https://www.itu.int/dms_pub/itu-r/opb/rep/R-REP-BS.2434-2018-PDF-E.pdf) | `loudness` in film.json. It sets the whole mix, not dialogue alone, and peaks stop at -1.5 dB, so it does not meet the Netflix rule by itself |

Not confirmed: that -14 LUFS, the level used for reels, is what the social platforms play at.

The cut check on 240 one-second shots taken from 16 real Orion renders: 26 s, 1 eye warning, 0 jump warnings. How many bad cuts it misses is not measured.
