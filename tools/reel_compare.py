"""Generate a side-by-side contact sheet comparing template and final reels."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

TILE_W = 270
TILE_H = 480


def _sample_row(video: Path, label: str, samples: int) -> np.ndarray:
    if not video.is_file():
        raise FileNotFoundError(f"Video not found: {video}")
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        cap.release()
        raise FileNotFoundError(f"Video is unreadable: {video}")
    try:
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = float(cap.get(cv2.CAP_PROP_FPS)) or 30.0
        if total <= 0:
            raise FileNotFoundError(f"Video has no readable frames: {video}")

        count = max(1, samples)
        indices = (
            [0]
            if count == 1
            else [round(i * (total - 1) / (count - 1)) for i in range(count)]
        )

        tiles: list[np.ndarray] = []
        last_frame: np.ndarray | None = None
        for idx in indices:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame = cap.read()
            if not ok and idx > 0:
                cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, idx - 1))
                ok, frame = cap.read()
            if not ok:
                if last_frame is None:
                    raise FileNotFoundError(f"Failed to decode frames from: {video}")
                frame = last_frame
            else:
                last_frame = frame

            tile = cv2.resize(frame, (TILE_W, TILE_H), interpolation=cv2.INTER_AREA)
            stamp = f"{label} {idx / fps:.1f}s"
            cv2.rectangle(tile, (0, 0), (TILE_W, 28), (0, 0, 0), -1)
            cv2.putText(
                tile,
                stamp,
                (8, 20),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (255, 255, 255),
                1,
                cv2.LINE_AA,
            )
            tiles.append(tile)
        return np.hstack(tiles)
    finally:
        cap.release()


def compare(template: Path, final: Path, out: Path, samples: int = 6) -> Path:
    """Write a PNG contact sheet with template frames on top and final frames below."""
    top_row = _sample_row(template, "template", samples)
    bottom_row = _sample_row(final, "final", samples)
    sheet = np.vstack([top_row, bottom_row])
    out.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(out), sheet):
        raise OSError(f"Failed to write comparison image: {out}")
    return out
