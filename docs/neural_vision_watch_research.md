# Watching a clip without sending every frame

`tools/neural_vision_watch.py` turns a video, a folder of frames or a picture into a small packet. Four ideas come
from human sight. They are design hints, not a claim that the tool works like a brain.

| In people | In the tool |
| --- | --- |
| **Look closely only where it matters.** Detail is fine at the centre of gaze and coarse around it [1]. A model of attention scores places by what stands out and visits the strongest first [2]. | Every sample is kept at 384 pixels. Only rows that are new and have settled are sent at up to 1600 pixels to the text and face finders. |
| **Notice changes.** In one model of the visual cortex, forward signals carry only what was not predicted [3]. People also miss large changes they do not attend to [4], so a change has to be looked for on purpose. | Each sample is compared with the last one looked at closely. A still clip is read once. Known words are followed, not read again. |
| **What is there, and how it moves, are separate.** One route serves recognising things, another guides action [5]; later work stresses that the two cooperate [6]. | `things` and `movement` are separate lists joined by an id. Parts that move the same way together count as one thing. |
| **Read in visual order.** This one comes from page analysis, not from eye studies: cut the page at empty bands into rows, then columns [7]. Arabic pages need the columns from the right [8]. | `layout.screens` uses these cuts for each shot, from the right when most lines are Arabic. |

## What was measured here first

- Windows' text finder is usable on this computer in English and Arabic (`ar-SA`). It returns Arabic words in the order
  they stand on screen, left to right, so the tool puts them back in reading order.
- The Arabic finder misread `50%` inside an Arabic line as `0/050`. Numbers in Arabic lines need a check by eye.
- Windows gives words and places but no sureness. `sure` is our own estimate: higher when both finders read the same
  words, or when the same words are read again later.
- OpenCV on this computer cannot open video through ffmpeg, and it has no face model. Frames therefore come from
  ffmpeg, and faces from Windows' face finder.
- Claude's price for a picture is one token for each 28x28 patch, at most 1,568 on the standard tier [9]. The
  comparisons in `logs/vision_watch.json` use that rule. Text tokens are estimated, not counted.

## Limits

- It does not know what an area is. It gives a box, a colour and a movement.
- Changes shorter than one sample (1/12 s; longer for clips over 150 s) can be missed. Only the first 10 minutes are watched.
- Words shown for under a second while everything moves may not be read.
- A fast wipe is reported as a cut at its strongest moment.
- Contrast of thin, small letters reads lower than it is, because their edges are blended.
- It does not listen. `tools/video_breakdown.py` does.

## Sources

1. Strasburger, Rentschler, Jüttner (2011), *Peripheral vision and pattern recognition: a review*, Journal of Vision 11(5):13. <https://publications.aston.ac.uk/id/eprint/23648/1/jov_11_5_13.pdf>
2. Itti, Koch, Niebur (1998), *A model of saliency-based visual attention for rapid scene analysis*, IEEE TPAMI 20(11). <http://ilab.usc.edu/publications/doc/Itti_etal98pami.pdf>
3. Rao, Ballard (1999), *Predictive coding in the visual cortex*, Nature Neuroscience 2(1). <https://www.cs.utexas.edu/~dana/Rao.pdf>
4. Rensink, O'Regan, Clark (1997), *To see or not to see: the need for attention to perceive changes in scenes*, Psychological Science 8(5). <https://www2.psych.ubc.ca/~rensink/publications/download/PsychSci97-RR.pdf>
5. Goodale, Milner (1992), *Separate visual pathways for perception and action*, Trends in Neurosciences 15(1). <https://pubmed.ncbi.nlm.nih.gov/1374953/>
6. Goodale, Westwood (2004), *An evolving view of duplex vision*, Current Opinion in Neurobiology. <https://www.sciencedirect.com/science/article/abs/pii/S0959438804000340>
7. *XY-Cut++: advanced layout ordering* (2025), which describes the classic method. <https://arxiv.org/abs/2504.10258>
8. Unstructured, pull request 4420, on right-to-left order in XY-cut sorting. <https://github.com/Unstructured-IO/unstructured/pull/4420>
9. Claude documentation, *Vision*. <https://platform.claude.com/docs/en/build-with-claude/vision>

Sources 1 to 8 were checked through search results and abstracts, not read in full.
