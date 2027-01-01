"""What a script can judge about a finished reel, plus a contact sheet for a reviewer to look at."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

CUT_JUMP = 18.0  # mean pixel change between samples that counts as a cut
FLAT = 6.0       # standard deviation below this is a blank screen


def _samples(video: Path, step: float = 0.1, short: int = 270) -> tuple[list[tuple[float, np.ndarray]], float, tuple[int, int]]:
    """(time, full frame shrunk) every `step` seconds, the length in seconds and the frame size."""
    capture = cv2.VideoCapture(str(video))
    try:
        fps = capture.get(cv2.CAP_PROP_FPS)
        if not video.is_file() or not capture.isOpened() or fps <= 0:
            raise FileNotFoundError(f"cannot read {video}")
        size = (int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)), int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)))
        every, frames, index = max(1, round(fps * step)), [], 0
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            if index % every == 0:
                k = short / min(frame.shape[:2])
                frames.append((index / fps, cv2.resize(frame, (round(frame.shape[1] * k), round(frame.shape[0] * k)), interpolation=cv2.INTER_AREA)))
            index += 1
        return frames, index / fps, size
    finally:
        capture.release()


def _cuts(frames) -> list[float]:
    found: list[float] = []
    for (_, before), (time, after) in zip(frames, frames[1:]):
        if cv2.absdiff(before, after).mean() > CUT_JUMP and (not found or time - found[-1] > 0.8):
            found.append(time)
    return found


def flags(video: Path) -> list[str]:
    try:
        frames, length, size = _samples(video)
    except FileNotFoundError as exc:
        return [str(exc)]
    problems = []
    if size != (1080, 1920):
        problems.append(f"size is {size[0]}x{size[1]}, not 1080x1920")
    if not 7 <= length <= 60:
        problems.append(f"length is {length:.1f}s, outside 7-60s")
    blank: list[float] = []
    for time, frame in [*frames, (length + 1, None)]:
        if frame is not None and frame.std() < FLAT:
            blank.append(time)
            continue
        if len(blank) >= 3:  # 0.3 s or more
            problems.append(f"blank screen from {blank[0]:.1f}s to {blank[-1]:.1f}s")
        blank = []
    return problems


def sheet(video: Path, out: Path, regular: int = 8) -> Path:
    """Evenly spaced frames, then two frames around every cut, five to a row, each labelled with its time."""
    frames, length, _ = _samples(video)
    wanted = [length * (i + 0.5) / regular for i in range(regular)]
    wanted += [t for cut in _cuts(frames)[:8] for t in (cut - 0.1, cut + 0.1)]
    cells = []
    for target in sorted(wanted):
        time, frame = min(frames, key=lambda item: abs(item[0] - target))
        cell = frame.copy()
        cv2.putText(cell, f"{time:.1f}s", (6, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
        cells.append(cell)
    cells += [np.zeros_like(cells[0])] * (-len(cells) % 5)
    image = np.vstack([np.hstack(cells[i:i + 5]) for i in range(0, len(cells), 5)])
    if not cv2.imwrite(str(out), image):
        raise OSError(f"could not write {out}")
    return out
