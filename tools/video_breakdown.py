"""Measure a reference video so the agent can rebuild it: shots, motion, colour, beat, speech,
contact sheets to look at, and a side-by-side check of the rebuild."""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

import media_tools

SAMPLE_FPS = 12  # enough to place a cut within a tenth of a second
MAX_SECONDS = 600


def _open(path: Path):
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise ValueError(f"cannot open the video: {path.name}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    return cap, fps, frames / fps if frames else 0.0


def _frame_at(cap, t: float):
    cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t) * 1000)
    ok, frame = cap.read()
    return frame if ok else None


def _small(frame, width: int = 160):
    h, w = frame.shape[:2]
    return cv2.resize(frame, (width, max(2, int(h * width / w))), interpolation=cv2.INTER_AREA)


def _difference(a, b) -> float:
    """0 = same picture, 1 = nothing in common. Colour spread plus pixel change."""
    hist = [cv2.calcHist([cv2.cvtColor(x, cv2.COLOR_BGR2HSV)], [0, 1, 2], None, [8, 4, 4],
                         [0, 180, 0, 256, 0, 256]) for x in (a, b)]
    for h in hist:
        cv2.normalize(h, h, 1, 0, cv2.NORM_L1)
    colour = cv2.compareHist(hist[0], hist[1], cv2.HISTCMP_BHATTACHARYYA)
    pixels = float(np.mean(cv2.absdiff(a, b))) / 255.0
    return float(0.5 * colour + 0.5 * min(1.0, pixels * 3))


def _camera(a, b) -> tuple[float, float, float]:
    """(pan x, pan y, zoom) between two small grey frames, in fractions of the frame."""
    flow = cv2.calcOpticalFlowFarneback(a, b, None, 0.5, 3, 15, 3, 5, 1.2, 0)
    h, w = a.shape
    ys, xs = np.mgrid[0:h, 0:w]
    xs, ys = xs - w / 2, ys - h / 2
    dx, dy = float(np.median(flow[..., 0])), float(np.median(flow[..., 1]))
    zoom = float(np.sum((flow[..., 0] - dx) * xs + (flow[..., 1] - dy) * ys) / np.sum(xs * xs + ys * ys))
    return dx / w, dy / h, zoom


def _palette(frame, count: int = 4) -> list[str]:
    pixels = np.float32(_small(frame, 80).reshape(-1, 3))
    _, labels, centres = cv2.kmeans(pixels, count, None,
                                    (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 10, 1.0),
                                    3, cv2.KMEANS_PP_CENTERS)
    order = np.argsort(-np.bincount(labels.ravel(), minlength=count))
    return ["#%02x%02x%02x" % tuple(int(v) for v in centres[i][::-1]) for i in order]


def _label(frame, text: str):
    cv2.rectangle(frame, (0, 0), (8 + 9 * len(text), 20), (0, 0, 0), -1)
    cv2.putText(frame, text, (4, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
    return frame


def _sheet(cells: list, columns: int) -> np.ndarray:
    h, w = cells[0].shape[:2]
    cells = [cv2.resize(c, (w, h)) for c in cells]
    cells += [np.zeros_like(cells[0])] * (-len(cells) % columns)
    return np.vstack([np.hstack(cells[i:i + columns]) for i in range(0, len(cells), columns)])


def _save(image, path: Path) -> str:
    if image.shape[1] > 1568:  # larger pictures are shrunk by the model anyway
        image = _small(image, 1568)
    ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 80])
    if not ok:
        raise ValueError("could not encode the sheet")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.tobytes())  # imwrite fails on non-ASCII Windows paths
    return str(path)


def _beats(audio, rate: int = 16000) -> dict:
    """Onset times and a tempo estimate from how sharply the sound's energy rises."""
    hop = rate // 100
    if audio is None or len(audio) < rate:
        return {"onsets": [], "bpm": None}
    frames = audio[: len(audio) // hop * hop].reshape(-1, hop)
    energy = np.log1p(100 * np.sqrt(np.mean(frames ** 2, axis=1)))
    rise = np.maximum(0, np.diff(energy, prepend=energy[0]))
    floor = rise.mean() + 2 * rise.std()
    onsets = []
    for i in range(1, len(rise) - 1):
        if rise[i] > floor and rise[i] >= rise[i - 1] and rise[i] >= rise[i + 1]:
            if not onsets or i / 100 - onsets[-1] >= 0.2:
                onsets.append(round(i / 100, 2))
    bpm = None
    if len(onsets) >= 8:
        centred = rise - rise.mean()
        lags = range(33, 101)  # 60 to 180 beats a minute
        scores = [float(np.dot(centred[:-lag], centred[lag:])) for lag in lags]
        if max(scores) > 0:
            bpm = round(6000 / lags[int(np.argmax(scores))])
    return {"onsets": onsets, "bpm": bpm}


def _scan(cap, fps: float):
    """Cuts and per-sample camera motion, reading the file once."""
    step = max(1, round(fps / SAMPLE_FPS))
    index, previous, samples = 0, None, []
    while index / fps <= MAX_SECONDS:
        if not cap.grab():
            break
        if index % step == 0:
            ok, frame = cap.retrieve()
            if not ok:
                break
            small = _small(frame)
            if previous is not None:
                grey = [cv2.cvtColor(x, cv2.COLOR_BGR2GRAY) for x in (previous, small)]
                samples.append((index / fps, _difference(previous, small), *_camera(*grey)))
            previous = small
        index += 1
    return samples, index / fps


def _movement(rows) -> dict:
    if not rows:
        return {"kind": "still", "amount": 0.0}
    change = float(np.mean([r[1] for r in rows]))
    dx, dy, zoom = (float(sum(r[i] for r in rows)) for i in (2, 3, 4))
    kind = "still" if change < 0.02 else "animated"
    if abs(zoom) > 0.05:
        kind = "zoom in" if zoom > 0 else "zoom out"
    elif max(abs(dx), abs(dy)) > 0.08:
        kind = ("pan " + ("right" if dx > 0 else "left")) if abs(dx) > abs(dy) else (
            "pan " + ("down" if dy > 0 else "up"))
    return {"kind": kind, "amount": round(change, 3), "content_shift_x": round(dx, 3),
            "content_shift_y": round(dy, 3), "scale_change": round(zoom, 3)}


def breakdown(path: Path, out: Path, transcript: bool = True) -> tuple[dict, list[str]]:
    """Returns (report, sheet paths) and writes breakdown.json into `out`."""
    cap, fps, _ = _open(path)
    try:
        width, height = int(cap.get(3)), int(cap.get(4))
        samples, duration = _scan(cap, fps)
        cap.release()
        cap = _open(path)[0]  # a capture read to its end can no longer seek
        scores = [s[1] for s in samples]
        cuts = [0.0]
        for i, (t, score, *_rest) in enumerate(samples):
            near = scores[max(0, i - 6):i] + scores[i + 1:i + 7]
            usual = float(np.median(near)) if near else 0.0
            if score > 0.28 and score > usual * 2.5 and t - cuts[-1] >= 0.25:
                cuts.append(round(t, 2))
        edges = cuts + [round(duration, 2)]

        shots, cells = [], []
        for number, (start, end) in enumerate(zip(edges, edges[1:]), 1):
            if end - start <= 0:
                continue
            inside = [s for s in samples if start < s[0] < end]
            pictures = [_frame_at(cap, start + (end - start) * f) for f in (0.08, 0.5, 0.92)]
            pictures = [p for p in pictures if p is not None]
            if not pictures:
                continue
            middle = pictures[len(pictures) // 2]
            shots.append({"shot": number, "start": start, "end": end, "duration": round(end - start, 2),
                          "motion": _movement(inside), "colors": _palette(middle)})
            row = [_small(p, 360) for p in pictures]
            row += [np.zeros_like(row[0])] * (3 - len(row))
            _label(row[0], f"#{number} {start:.2f}-{end:.2f}s")
            cells.extend(row)
    finally:
        cap.release()
    if not shots:
        raise ValueError("no frames could be read from the video")

    audio = media_tools.samples(path)
    speech, problem = [], None
    if transcript:
        try:
            speech = media_tools.transcribe(audio)
        except Exception as exc:  # noqa: BLE001 - the picture half is still worth having
            problem = f"transcript failed: {exc}"

    sheets = [_save(_sheet(cells[i:i + 18], 3), out / f"shots_{i // 18 + 1}.jpg")
              for i in range(0, len(cells), 18)]
    report = {
        "video": str(path), "width": width, "height": height, "fps": round(fps, 3),
        "duration": round(duration, 2), "shot_count": len(shots),
        "average_shot": round(duration / len(shots), 2), "shots": shots,
        "sound": {"present": audio is not None, **_beats(audio)}, "speech": speech,
        "sheets": sheets,
    }
    if problem:
        report["speech_problem"] = problem
    out.mkdir(parents=True, exist_ok=True)
    (out / "breakdown.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return report, sheets


def frames(path: Path, out: Path, start: float, end: float, count: int = 9,
           compare: Path | None = None) -> tuple[dict, str]:
    """A sheet of frames between two times; with `compare`, original above rebuild and a score."""
    cap, _, duration = _open(path)
    other = _open(compare)[0] if compare else None
    try:
        end = duration if end <= start else min(end, duration or end)
        count = max(1, min(int(count), 12 if compare else 20))
        times = [start + (end - start) * (i + 0.5) / count for i in range(count)]
        cells, under, scores = [], [], []
        for t in times:
            frame = _frame_at(cap, t)
            if frame is None:
                continue
            cell = _label(_small(frame, 360), f"{t:.2f}s")
            cells.append(cell)
            if other is None:
                continue
            match = _frame_at(other, t)
            match = np.zeros_like(cell) if match is None else cv2.resize(match, (cell.shape[1], cell.shape[0]))
            scores.append({"time": round(t, 2), "difference": round(_difference(_small(frame), _small(match)), 3)})
            under.append(_label(match, "rebuild"))
    finally:
        cap.release()
        if other is not None:
            other.release()
    if not cells:
        raise ValueError("no frames in that time range")
    if other is None:
        sheet = _sheet(cells, min(3, len(cells)))
    else:
        columns = min(4, len(cells))
        sheet = np.vstack([_sheet(row[i:i + columns], columns)
                           for i in range(0, len(cells), columns) for row in (cells, under)])
    saved = _save(sheet, out / f"{'compare' if compare else 'frames'}_{start:.2f}-{end:.2f}.jpg")
    info = {"times": [round(t, 2) for t in times], "sheet": saved}
    if scores:
        info["scores"] = scores
        info["mean_difference"] = round(float(np.mean([s["difference"] for s in scores])), 3)
    return info, saved
