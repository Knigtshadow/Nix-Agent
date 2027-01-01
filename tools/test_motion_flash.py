"""Flash safety in motion_check, and the facts a video must not invent."""
import numpy as np

import brief_questions
import motion_check


def _video(levels, fps=30):
    return [f["code"] for f in motion_check._flashes([np.full((20, 12), v, np.uint8) for v in levels], fps)]


def test_strobe_is_rejected_and_slow_or_small_changes_pass():
    assert _video([0, 0, 255, 255] * 20) == ["flashing"]                      # 7.5 flashes a second
    assert _video(([0] * 10 + [255] * 10) * 6) == []                           # 1.5 a second
    assert _video(list(range(0, 256, 5)) + list(range(255, -1, -5))) == []    # one fade up and down
    assert _video([100, 104] * 40) == []                                       # grain


def test_strobe_on_a_small_area_passes():
    frames = [np.zeros((20, 20), np.uint8) for _ in range(60)]
    for frame in frames[::2]:
        frame[:4, :4] = 255
    assert motion_check._flashes(frames, 30) == []


def test_an_offer_without_a_figure_is_asked_and_never_invented():
    ask, _ = brief_questions.plan("instagram ad for my coffee shop sale")
    assert ask[0].startswith("What is the exact offer")
    assert not any("offer" in q for q in brief_questions.plan("instagram ad, coffee sale 20% this week")[0])
    assert "Never invent" in brief_questions.lines("ad for my shop")
    assert "Never invent" not in brief_questions.lines("a video about how rain forms")
