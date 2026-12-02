"""Drive-Safe Media Compressor Engine with Live Nix Agent Telemetry.

Ensures any video exceeding the 10 MB Google Drive / MCP transfer ceiling is
automatically compressed below limit before transfer or agent processing, with:
- Exact bitrate budgeting (`ffprobe` duration + constrained VBR + 1x tight retry)
- Live bidirectional progress streaming (`-progress pipe:1` -> `on_event` callback)
- Per-source thread locks & atomic temp staging (zero conflict under parallel subagents)
- Strict subject preservation (`yuv420p`, original aspect ratio, no color/LUT/crop edits)
"""

from __future__ import annotations

import json
import math
import os
import selectors
import shutil
import subprocess
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple


DEFAULT_MAX_BYTES = 10 * 1024 * 1024  # 10 MB ceiling

_ALLOWED_PRESETS = {
    "ultrafast", "superfast", "veryfast", "faster", "fast",
    "medium", "slow", "slower", "veryslow", "placebo",
}


@dataclass
class CompressionPolicy:
    max_bytes: int = DEFAULT_MAX_BYTES
    target_ratio: float = 0.88
    audio_kbps: int = 96
    min_video_kbps: int = 250
    fallback_720p_below_kbps: int = 450
    preset: str = "veryfast"
    timeout_sec: int = 240
    preserve_subject: bool = True


@dataclass
class CompressionResult:
    ok: bool
    source_path: str
    output_path: str
    compressed: bool = False
    original_bytes: int = 0
    output_bytes: int = 0
    duration_sec: float = 0.0
    width: int = 0
    height: int = 0
    video_kbps: int = 0
    audio_kbps: int = 0
    elapsed_ms: float = 0.0
    cache_hit: bool = False
    error: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _emit(
    on_event: Optional[Callable[[str, Dict[str, Any]], None]],
    kind: str,
    payload: Dict[str, Any],
) -> None:
    if on_event is None:
        return
    try:
        on_event(kind, payload)
    except Exception:
        pass


def _safe_finite_float(val: Any, default: float) -> float:
    try:
        f = float(val)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        if isinstance(val, bool):
            return default
        if isinstance(val, float) and not math.isfinite(val):
            return default
        return int(val)
    except (TypeError, ValueError, OverflowError):
        return default


class MediaCompressorEngine:
    """Thread-safe, event-streaming video compressor for Nix Agent & Drive Bus."""

    def __init__(
        self,
        cache_dir: Optional[str | Path] = None,
        allowed_root: Optional[str | Path] = None,
    ) -> None:
        self.cache_dir = Path(cache_dir).resolve() if cache_dir else None
        self.allowed_root = Path(allowed_root).resolve() if allowed_root else None
        self._global_lock = threading.Lock()
        self._source_locks: Dict[str, threading.RLock] = {}
        self._cache: Dict[Tuple[str, int, int, int], CompressionResult] = {}

    def _lock_for(self, key: str) -> threading.RLock:
        with self._global_lock:
            lk = self._source_locks.get(key)
            if lk is None:
                lk = threading.RLock()
                self._source_locks[key] = lk
            return lk

    def _validate_path(self, raw_path: str | Path, *, must_exist: bool, label: str) -> Tuple[Optional[Path], str]:
        raw_str = str(raw_path)
        if not raw_str or "\x00" in raw_str:
            return None, f"Invalid {label} path"
        try:
            p_raw = Path(raw_str)
            if p_raw.is_symlink():
                return None, f"Symlink {label} not allowed: {raw_str}"
            p_res = p_raw.resolve()
        except (OSError, ValueError) as exc:
            return None, f"Invalid {label} path ({exc})"

        if self.allowed_root is not None:
            try:
                p_res.relative_to(self.allowed_root)
            except ValueError:
                return None, f"Path traversal blocked: {label} outside allowed_root"

        if must_exist:
            if not p_res.is_file():
                return None, f"File not found: {raw_str}"
        else:
            if p_res.exists() and p_res.is_dir():
                return None, f"Output path is a directory: {raw_str}"

        return p_res, ""

    @staticmethod
    def tools_available() -> Dict[str, bool]:
        return {
            "ffmpeg": bool(shutil.which("ffmpeg")),
            "ffprobe": bool(shutil.which("ffprobe")),
        }

    def probe_video(self, input_path: str | Path) -> Dict[str, Any]:
        p, path_err = self._validate_path(input_path, must_exist=True, label="input")
        if p is None:
            return {"ok": False, "error": path_err}

        size_bytes = p.stat().st_size
        if not shutil.which("ffprobe"):
            return {
                "ok": True,
                "path": str(p),
                "size_bytes": size_bytes,
                "duration_sec": 0.0,
                "width": 0,
                "height": 0,
                "has_audio": True,
                "ffprobe_available": False,
            }
        try:
            # Resolve + `-i` prevents leading-`-` filename option injection.
            proc = subprocess.run(
                [
                    "ffprobe", "-v", "error", "-print_format", "json",
                    "-show_format", "-show_streams", "-i", str(p),
                ],
                capture_output=True,
                text=True,
                timeout=20,
            )
            if proc.returncode != 0 or not proc.stdout.strip():
                return {"ok": False, "error": (proc.stderr or "ffprobe failed").strip()[:300]}
            data = json.loads(proc.stdout)
            if not isinstance(data, dict):
                return {"ok": False, "error": "Invalid ffprobe JSON output"}
            streams = data.get("streams") or []
            if not isinstance(streams, list):
                return {"ok": False, "error": "Invalid ffprobe streams list"}

            v_stream = next(
                (s for s in streams if isinstance(s, dict) and s.get("codec_type") == "video"),
                None,
            )
            if v_stream is None:
                return {"ok": False, "error": "No video stream found"}

            width = _safe_int(v_stream.get("width"), 0)
            height = _safe_int(v_stream.get("height"), 0)
            codec = str(v_stream.get("codec_name") or "")
            if width <= 0 or height <= 0 or not codec:
                return {"ok": False, "error": f"Corrupt video stream ({width}x{height}, codec={codec!r})"}

            a_stream = next(
                (s for s in streams if isinstance(s, dict) and s.get("codec_type") == "audio"),
                None,
            )
            fmt = data.get("format") if isinstance(data.get("format"), dict) else {}
            dur = 0.0
            for candidate in (
                fmt.get("duration"),
                v_stream.get("duration"),
                a_stream.get("duration") if isinstance(a_stream, dict) else None,
            ):
                d_val = _safe_finite_float(candidate, 0.0)
                if d_val > 0.0:
                    dur = d_val
                    break

            return {
                "ok": True,
                "path": str(p),
                "size_bytes": size_bytes,
                "duration_sec": dur,
                "width": width,
                "height": height,
                "codec": codec,
                "has_audio": a_stream is not None,
                "ffprobe_available": True,
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    @staticmethod
    def compute_encoding_plan(
        meta: Dict[str, Any],
        policy: CompressionPolicy,
        ratio_override: Optional[float] = None,
    ) -> Dict[str, Any]:
        dur = _safe_finite_float(meta.get("duration_sec"), 0.0)
        if dur <= 0.1:
            dur = 15.0

        max_bytes_f = _safe_finite_float(policy.max_bytes, float(DEFAULT_MAX_BYTES))
        max_bytes_i = DEFAULT_MAX_BYTES if max_bytes_f <= 0 else max(1024, int(max_bytes_f))

        raw_ratio = ratio_override if ratio_override is not None else policy.target_ratio
        ratio = _safe_finite_float(raw_ratio, 0.88)
        ratio = max(0.4, min(0.96, ratio))

        floor_bytes = min(256 * 1024, max(1024, int(max_bytes_i * 0.5)))
        target_bytes = max(floor_bytes, min(max_bytes_i, int(max_bytes_i * ratio)))

        total_kbps_f = (target_bytes * 8.0) / (dur * 1000.0)
        total_kbps = int(total_kbps_f) if math.isfinite(total_kbps_f) and total_kbps_f > 0 else 1

        pol_audio = max(0, _safe_int(policy.audio_kbps, 96))
        pol_min_v = max(32, _safe_int(policy.min_video_kbps, 250))
        pol_720p = max(0, _safe_int(policy.fallback_720p_below_kbps, 450))

        has_audio = bool(meta.get("has_audio", True))
        if has_audio and total_kbps > pol_audio + pol_min_v:
            audio_kbps = pol_audio
        elif has_audio:
            audio_kbps = min(64, max(32, total_kbps // 4))
        else:
            audio_kbps = 0

        video_kbps = max(pol_min_v, total_kbps - audio_kbps)

        width = _safe_int(meta.get("width"), 0)
        height = _safe_int(meta.get("height"), 0)
        scale_filter = ""
        if video_kbps < pol_720p and width > 0 and height > 0:
            if height >= width and width > 720:
                scale_filter = "scale=720:-2"
            elif width > height and height > 720:
                scale_filter = "scale=-2:720"

        return {
            "target_bytes": target_bytes,
            "duration_sec": dur,
            "video_kbps": video_kbps,
            "audio_kbps": audio_kbps,
            "has_audio": has_audio,
            "scale_filter": scale_filter,
        }

    def ensure_under_limit(
        self,
        input_path: str | Path,
        output_path: Optional[str | Path] = None,
        *,
        policy: Optional[CompressionPolicy] = None,
        on_event: Optional[Callable[[str, Dict[str, Any]], None]] = None,
        is_cancelled: Optional[Callable[[], bool]] = None,
    ) -> CompressionResult:
        """Guarantee output video is <= policy.max_bytes, streaming live progress to Nix Agent."""
        t0 = time.monotonic()
        pol = policy or CompressionPolicy()

        src, src_err = self._validate_path(input_path, must_exist=True, label="input")
        if src is None:
            res = CompressionResult(ok=False, source_path=str(input_path), output_path="", error=src_err)
            _emit(on_event, "compress_error", res.to_dict())
            return res

        dst_validated: Optional[Path] = None
        if output_path is not None:
            dst_validated, dst_err = self._validate_path(output_path, must_exist=False, label="output")
            if dst_validated is None:
                res = CompressionResult(ok=False, source_path=str(src), output_path="", error=dst_err)
                _emit(on_event, "compress_error", res.to_dict())
                return res

        max_bytes_f = _safe_finite_float(pol.max_bytes, float(DEFAULT_MAX_BYTES))
        max_bytes = DEFAULT_MAX_BYTES if max_bytes_f <= 0 else max(1024, int(max_bytes_f))

        st = src.stat()
        orig_bytes = st.st_size
        if orig_bytes <= 0:
            res = CompressionResult(
                ok=False,
                source_path=str(src),
                output_path="",
                original_bytes=0,
                error=f"Input file is empty (0 bytes): {src}",
            )
            _emit(on_event, "compress_error", res.to_dict())
            return res

        if orig_bytes <= max_bytes:
            res = CompressionResult(
                ok=True,
                source_path=str(src),
                output_path=str(src),
                compressed=False,
                original_bytes=orig_bytes,
                output_bytes=orig_bytes,
                elapsed_ms=round((time.monotonic() - t0) * 1000.0, 2),
            )
            _emit(on_event, "compress_skip", {"path": str(src), "size_bytes": orig_bytes, "max_bytes": max_bytes})
            return res

        if dst_validated is not None:
            dst = dst_validated
        elif self.cache_dir is not None:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            dst = (self.cache_dir / f"{src.stem}_under10mb.mp4").resolve()
        else:
            dst = (src.parent / f"{src.stem}_under10mb.mp4").resolve()

        cache_key = (
            str(src),
            str(dst),
            st.st_mtime_ns,
            orig_bytes,
            max_bytes,
            pol.preset,
            _safe_int(pol.audio_kbps, 96),
            _safe_int(pol.min_video_kbps, 250),
            round(_safe_finite_float(pol.target_ratio, 0.88), 4),
        )
        src_lock = self._lock_for(str(src))
        with src_lock:
            cached = self._cache.get(cache_key)
            if (
                cached
                and cached.ok
                and Path(cached.output_path).is_file()
                and 0 < Path(cached.output_path).stat().st_size <= max_bytes
            ):
                hit = CompressionResult(**{**cached.to_dict(), "cache_hit": True, "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2)})
                _emit(on_event, "compress_complete", hit.to_dict())
                return hit

            if not shutil.which("ffmpeg"):
                res = CompressionResult(
                    ok=False,
                    source_path=str(src),
                    output_path="",
                    original_bytes=orig_bytes,
                    error="ffmpeg not available on PATH to compress >10 MB video.",
                )
                _emit(on_event, "compress_error", res.to_dict())
                return res

            meta = self.probe_video(src)
            if not meta.get("ok"):
                res = CompressionResult(
                    ok=False,
                    source_path=str(src),
                    output_path="",
                    original_bytes=orig_bytes,
                    error=str(meta.get("error") or "probe failed"),
                )
                _emit(on_event, "compress_error", res.to_dict())
                return res

            _emit(on_event, "compress_probe", meta)

            dst.parent.mkdir(parents=True, exist_ok=True)

            last_err = ""
            base_ratio = _safe_finite_float(pol.target_ratio, 0.88)
            for attempt_idx, ratio in enumerate((base_ratio, base_ratio * 0.80), start=1):
                if is_cancelled and is_cancelled():
                    return CompressionResult(ok=False, source_path=str(src), output_path="", original_bytes=orig_bytes, error="Cancelled")

                plan = self.compute_encoding_plan(meta, pol, ratio_override=ratio)
                _emit(on_event, "compress_start", {
                    "attempt": attempt_idx,
                    "source": str(src),
                    "target_bytes": plan["target_bytes"],
                    "video_kbps": plan["video_kbps"],
                    "audio_kbps": plan["audio_kbps"],
                    "scale_filter": plan["scale_filter"],
                })

                tmp_dst = dst.parent / f".{dst.stem}.{os.getpid()}.{threading.get_ident()}.tmp.mp4"
                try:
                    ok_run, err_run = self._run_ffmpeg_with_progress(
                        src=src,
                        tmp_dst=tmp_dst,
                        plan=plan,
                        policy=pol,
                        on_event=on_event,
                        is_cancelled=is_cancelled,
                    )
                    if not ok_run:
                        last_err = err_run
                        break

                    out_bytes = tmp_dst.stat().st_size if tmp_dst.is_file() else 0
                    if 0 < out_bytes <= max_bytes:
                        tmp_dst.replace(dst)
                        res = CompressionResult(
                            ok=True,
                            source_path=str(src),
                            output_path=str(dst),
                            compressed=True,
                            original_bytes=orig_bytes,
                            output_bytes=out_bytes,
                            duration_sec=plan["duration_sec"],
                            width=_safe_int(meta.get("width"), 0),
                            height=_safe_int(meta.get("height"), 0),
                            video_kbps=plan["video_kbps"],
                            audio_kbps=plan["audio_kbps"],
                            elapsed_ms=round((time.monotonic() - t0) * 1000.0, 2),
                        )
                        self._cache[cache_key] = res
                        _emit(on_event, "compress_complete", res.to_dict())
                        return res

                    last_err = f"Compressed output ({out_bytes} bytes) still exceeded {max_bytes} bytes on attempt {attempt_idx}"
                except Exception as exc:
                    last_err = str(exc)
                    break
                finally:
                    try:
                        tmp_dst.unlink(missing_ok=True)
                    except OSError:
                        pass

            res = CompressionResult(
                ok=False,
                source_path=str(src),
                output_path="",
                original_bytes=orig_bytes,
                elapsed_ms=round((time.monotonic() - t0) * 1000.0, 2),
                error=last_err or "Compression failed",
            )
            _emit(on_event, "compress_error", res.to_dict())
            return res

    @staticmethod
    def _run_ffmpeg_with_progress(
        *,
        src: Path,
        tmp_dst: Path,
        plan: Dict[str, Any],
        policy: CompressionPolicy,
        on_event: Optional[Callable[[str, Dict[str, Any]], None]],
        is_cancelled: Optional[Callable[[], bool]],
    ) -> Tuple[bool, str]:
        src_resolved = src.resolve()
        tmp_resolved = tmp_dst.resolve()
        if str(src_resolved).startswith("-") or str(tmp_resolved).startswith("-"):
            return False, "Unsafe path starting with '-'"

        preset = policy.preset if policy.preset in _ALLOWED_PRESETS else "veryfast"
        v_kbps = max(32, _safe_int(plan.get("video_kbps"), 250))
        a_kbps = max(0, _safe_int(plan.get("audio_kbps"), 0))
        timeout_sec = max(1.0, _safe_finite_float(policy.timeout_sec, 240.0))

        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src_resolved),
            "-c:v", "libx264",
            "-preset", preset,
            "-b:v", f"{v_kbps}k",
            "-maxrate", f"{int(v_kbps * 1.15)}k",
            "-bufsize", f"{int(v_kbps * 2)}k",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
        ]
        if plan.get("scale_filter"):
            cmd.extend(["-vf", str(plan["scale_filter"])])
        if plan.get("has_audio") and a_kbps > 0:
            cmd.extend(["-c:a", "aac", "-b:a", f"{a_kbps}k", "-ac", "2"])
        else:
            cmd.append("-an")
        cmd.extend(["-progress", "pipe:1", "-nostats", str(tmp_resolved)])

        dur_sec = _safe_finite_float(plan.get("duration_sec"), 15.0)
        dur_ms = max(1.0, dur_sec * 1000.0)

        proc: Optional[subprocess.Popen[str]] = None
        stderr_chunks: list[str] = []
        stderr_thread: Optional[threading.Thread] = None
        sel: Optional[selectors.BaseSelector] = None

        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

            def _drain_stderr() -> None:
                if proc is None or proc.stderr is None:
                    return
                try:
                    total_len = 0
                    for raw_chunk in iter(lambda: proc.stderr.read(1024), b""):
                        if total_len < 4096:
                            txt = raw_chunk.decode("utf-8", errors="ignore")
                            stderr_chunks.append(txt)
                            total_len += len(txt)
                except Exception:
                    pass

            stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
            stderr_thread.start()

            deadline = time.monotonic() + timeout_sec
            last_emit = 0.0
            cur_bytes = 0

            assert proc.stdout is not None
            stdout_fd = proc.stdout.fileno()
            sel = selectors.DefaultSelector()
            sel.register(stdout_fd, selectors.EVENT_READ)

            buf = b""
            eof = False
            while not eof:
                if is_cancelled and is_cancelled():
                    proc.kill()
                    proc.wait(timeout=5)
                    return False, "Cancelled during ffmpeg compression"
                if time.monotonic() > deadline:
                    proc.kill()
                    proc.wait(timeout=5)
                    return False, f"ffmpeg timed out after {policy.timeout_sec}s"

                events = sel.select(timeout=0.25)
                if not events:
                    if proc.poll() is not None:
                        break
                    continue

                chunk = os.read(stdout_fd, 4096)
                if not chunk:
                    eof = True
                else:
                    buf += chunk

                while b"\n" in buf:
                    raw_line, buf = buf.split(b"\n", 1)
                    s = raw_line.decode("utf-8", errors="ignore").strip()
                    if s.startswith("total_size="):
                        try:
                            cur_bytes = max(0, int(s.split("=", 1)[1]))
                        except ValueError:
                            pass
                    elif s.startswith(("out_time_us=", "out_time_ms=")):
                        try:
                            out_us = int(s.split("=", 1)[1])
                            pct = max(0.0, min(99.0, round((out_us / 1000.0) / dur_ms * 100.0, 1)))
                            now = time.monotonic()
                            if now - last_emit >= 0.4:
                                last_emit = now
                                _emit(on_event, "compress_progress", {"pct": pct, "out_bytes": cur_bytes})
                        except ValueError:
                            pass

            rc = proc.wait(timeout=10)
            if stderr_thread is not None:
                stderr_thread.join(timeout=2)
            if rc != 0:
                err_txt = "".join(stderr_chunks) or f"ffmpeg exited {rc}"
                return False, err_txt.strip()[:400]
            return True, ""
        except Exception as exc:
            if proc is not None and proc.poll() is None:
                try:
                    proc.kill()
                    proc.wait(timeout=3)
                except Exception:
                    pass
            return False, str(exc)
        finally:
            if proc is not None and proc.poll() is None:
                try:
                    proc.kill()
                    proc.wait(timeout=3)
                except Exception:
                    pass
            if stderr_thread is not None and stderr_thread.is_alive():
                try:
                    stderr_thread.join(timeout=2)
                except Exception:
                    pass
            if sel is not None:
                try:
                    sel.close()
                except Exception:
                    pass
            if proc is not None:
                for stream in (proc.stdout, proc.stderr):
                    if stream is not None:
                        try:
                            stream.close()
                        except Exception:
                            pass


_COMPRESSORS_BY_CACHE: Dict[str, MediaCompressorEngine] = {}
_COMP_LOCK = threading.Lock()


def get_media_compressor(cache_dir: Optional[str | Path] = None) -> MediaCompressorEngine:
    key = str(Path(cache_dir).resolve()) if cache_dir else "__default__"
    with _COMP_LOCK:
        eng = _COMPRESSORS_BY_CACHE.get(key)
        if eng is None:
            eng = MediaCompressorEngine(cache_dir=cache_dir)
            _COMPRESSORS_BY_CACHE[key] = eng
        return eng
