"""The frame review loop: capped at three rounds, and it says when a fix made things worse."""
import json

import cv2
import numpy as np

import frame_review
import motion_check
import reel_check


def _clip(path, shade, size=(480, 270)):
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, size)
    for i in range(20):
        frame = np.full((size[1], size[0], 3), shade, np.uint8)
        cv2.rectangle(frame, (20 + i * 10, 60), (120 + i * 10, 200), (255, 255, 255), -1)
        out.write(frame)
    out.release()
    return path


def _sees(count):
    return lambda sheet: ([{"at": 1.0, "what": "words overlap", "fix": ""}] * count, "")


def test_three_rounds_then_stop_and_worse_is_called_out(tmp_path, monkeypatch):
    monkeypatch.setattr(motion_check, "check_video", lambda video: [])
    video = tmp_path / "a.mp4"
    first = frame_review.review(_clip(video, 10), _sees(1))
    assert first["verdict"] == "fix" and first["round"] == 1
    assert frame_review.review(video, _sees(9))["round"] == 1              # unchanged file, no new round
    second = frame_review.review(_clip(video, 40), _sees(3))
    assert "Go back" in second["say"] and (tmp_path / "a.best.mp4").is_file()
    assert frame_review.review(_clip(video, 70), _sees(1))["verdict"] == "stop"
    assert frame_review.review(_clip(video, 90), _sees(0))["verdict"] == "stop"


def test_pass_unseen_and_the_sheet_keeps_the_shape(tmp_path, monkeypatch):
    monkeypatch.setattr(motion_check, "check_video", lambda video: [])
    assert frame_review.review(_clip(tmp_path / "b.mp4", 10), _sees(0))["verdict"] == "pass"
    assert frame_review.review(_clip(tmp_path / "c.mp4", 10), lambda sheet: (None, "no model"))["verdict"] == "unseen"
    cell = reel_check._samples(tmp_path / "b.mp4")[0][0][1]
    assert cell.shape[:2] == (270, 480)


def test_reading_the_answer():
    clean = {k: {"yes": False} for k in frame_review.FAULTS}
    assert frame_review.read_answer(json.dumps(clean)) == {}
    assert frame_review.read_answer(json.dumps(clean | {"cut": {"yes": True, "words": "FREE"}})) == {"cut": "FREE"}
    assert frame_review.read_answer('{"cut": {"yes": true}}') is None
    assert frame_review.read_answer("looks great") is None
