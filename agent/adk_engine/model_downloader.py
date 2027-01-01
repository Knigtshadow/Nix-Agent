"""Specialized Offline & Online Media Model Registry + Real Downloader for Orion ADK.

Supports 2026 frontier STT (Faster-Whisper Large-v3, Large-v3-Turbo, Arabic fine-tunes, Qwen3-ASR 1.7B)
and Subject Isolation / Video Segmentation (Meta SAM 3, SAM 2.1 Large, RVM MobileNetV3 ONNX, BiRefNet).
"""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List

MEDIA_MODEL_CATALOG: List[Dict[str, Any]] = [
    {
        "id": "faster-whisper-large-v3-turbo",
        "name": "Faster-Whisper Large-v3 Turbo (99+ Languages)",
        "role": "word_captions",
        "category": "All-Language Word-Level Captions & Silence Cut",
        "size_mb": 809,
        "languages": "99+ (Arabic, English, French, Spanish, Chinese, etc.)",
        "runtime": "ctranslate2 (CPU INT8 / GPU FP16)",
        "hf_repo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
        "whisper_size": "large-v3-turbo",
        "url": "",
        "filename": "faster_whisper_large_v3_turbo",
        "pip_package": "faster-whisper",
        "description": "Best speed-to-accuracy 2026 multilingual STT (216x real-time, 99+ languages, exact word timestamps + Silero VAD).",
    },
    {
        "id": "faster-whisper-large-v3",
        "name": "Faster-Whisper Large-v3 (Full 1.55B, 99+ Languages)",
        "role": "word_captions_max",
        "category": "All-Language Broadcast Transcription & Translation",
        "size_mb": 1550,
        "languages": "99+ (including Arabic dialects + speech-to-English translation)",
        "runtime": "ctranslate2 (CPU INT8 / GPU FP16)",
        "hf_repo": "Systran/faster-whisper-large-v3",
        "whisper_size": "large-v3",
        "url": "",
        "filename": "faster_whisper_large_v3",
        "pip_package": "faster-whisper",
        "description": "Maximum-accuracy 1.55B multilingual Whisper model for broadcast Arabic/English/global captions and translation.",
    },
    {
        "id": "qwen3-asr-1.7b",
        "name": "Qwen3-ASR 1.7B (2026 Open ASR Leader)",
        "role": "word_captions_alt",
        "category": "Multilingual High-Precision ASR",
        "size_mb": 3400,
        "languages": "52 languages & dialects",
        "runtime": "transformers / vllm",
        "hf_repo": "Qwen/Qwen3-ASR-1.7B",
        "url": "",
        "filename": "qwen3_asr_1_7b",
        "pip_package": "transformers",
        "description": "2026 Open ASR Leaderboard co-leader (6.14% WER) with faithful verbatim transcription and zero hallucinated omissions.",
    },
    {
        "id": "sam3-video",
        "name": "Meta SAM 3 (Concept-Prompted Video Segmentation)",
        "role": "object_tracking",
        "category": "Next-Gen Subject Isolation & Text-Prompted Video Matting",
        "size_mb": 1700,
        "runtime": "torch (1024px Perception Encoder)",
        "hf_repo": "facebook/sam3",
        "url": "",
        "filename": "sam3_video",
        "pip_package": "sam3",
        "description": "Meta SAM 3 (848M params, native 1024px): isolates and tracks subjects across long videos via text prompts ('person') with learned memory-attention gating.",
    },
    {
        "id": "sam2.1-hiera-large",
        "name": "Meta SAM 2.1 Hiera Large (Video Mask Tracker)",
        "role": "object_tracking_fallback",
        "category": "Multi-Frame Subject & Object Masking",
        "size_mb": 898,
        "runtime": "torch",
        "hf_repo": "facebook/sam2.1-hiera-large",
        "url": "",
        "filename": "sam2.1_hiera_large",
        "pip_package": "sam2",
        "description": "High-accuracy SAM 2.1 Large video tracker for isolating speakers and products across moving camera shots.",
    },
    {
        "id": "rvm-mobilenetv3",
        "name": "Robust Video Matting (RVM ONNX — Real-Time Subject Isolation)",
        "role": "character_cutout",
        "category": "Real-Time Hair-Strand Subject Isolation (CPU/Windows/Termux)",
        "size_mb": 15,
        "runtime": "onnxruntime",
        "url": "https://github.com/PeterL1n/RobustVideoMatting/releases/download/v1.0.0/rvm_mobilenetv3_fp32.onnx",
        "filename": "rvm_mobilenetv3_fp32.onnx",
        "pip_package": "onnxruntime",
        "description": "15 MB recurrent temporal-consistent video alpha matting ONNX model; isolates speaker cleanly from ANY dark or uneven background on CPU.",
    },
    {
        "id": "birefnet-portrait",
        "name": "BiRefNet Portrait Matte",
        "role": "high_quality_cutout",
        "category": "Studio Portrait & Hair Matting",
        "size_mb": 175,
        "runtime": "onnx / rembg",
        "hf_repo": "ZhengPeng7/BiRefNet_HR-matting",
        "url": "",
        "filename": "birefnet_portrait",
        "pip_package": "rembg",
        "description": "High-resolution edge matting for hero frames, thumbnails, and crisp character cutouts.",
    },
    {
        "id": "realesrgan-x2",
        "name": "Real-ESRGAN x2",
        "role": "upscaler",
        "category": "1080p / 4K Reel Upscaling",
        "size_mb": 65,
        "runtime": "onnx / ncnn",
        "url": "",
        "filename": "realesrgan_x2.onnx",
        "description": "Sharpens low-res B-roll and social clips to crisp 1080x1920 vertical quality.",
    },
]


class OfflineModelManager:
    """Manages real offline media/vision/STT model downloads inside data/adk/models/."""

    def __init__(self, workspace: str) -> None:
        self.workspace = Path(workspace).resolve()
        self.models_dir = self.workspace / "data" / "adk" / "models"
        self.models_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_file = self.models_dir / "installed.json"
        self._lock = threading.Lock()
        self._jobs: Dict[str, Dict[str, Any]] = {}

    def _read_manifest(self) -> Dict[str, Any]:
        if not self.manifest_file.exists():
            return {}
        try:
            return json.loads(self.manifest_file.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _write_manifest(self, data: Dict[str, Any]) -> None:
        tmp = self.manifest_file.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, self.manifest_file)

    def list_models(self) -> List[Dict[str, Any]]:
        installed = self._read_manifest()
        has_ffmpeg = bool(shutil.which("ffmpeg"))
        out: List[Dict[str, Any]] = []
        for m in MEDIA_MODEL_CATALOG:
            mid = m["id"]
            fpath = self.models_dir / m["filename"]
            rec = installed.get(mid, {})
            local_p = Path(rec.get("path", str(fpath))) if rec.get("path") else fpath
            is_inst = local_p.exists() and (local_p.is_dir() or local_p.stat().st_size > 0)
            job = self._jobs.get(mid, {})
            out.append({
                **m,
                "installed": is_inst,
                "local_path": str(local_p) if is_inst else "",
                "download_status": job.get("status", "installed" if is_inst else "available"),
                "download_error": job.get("error", ""),
                "ffmpeg_ready": has_ffmpeg,
            })
        return out

    def select_best_for_role(self, role: str) -> Dict[str, Any]:
        models = self.list_models()
        exact_inst = [m for m in models if m["role"] == role and m["installed"]]
        if exact_inst:
            return exact_inst[0]
        exact = [m for m in models if m["role"] == role]
        return exact[0] if exact else models[0]

    def download_model(self, model_id: str, dry_run: bool = False) -> Dict[str, Any]:
        spec = next((m for m in MEDIA_MODEL_CATALOG if m["id"] == model_id), None)
        if not spec:
            raise KeyError(f"Unknown media model: {model_id}")

        fpath = self.models_dir / spec["filename"]
        if dry_run:
            return {"ok": True, "model_id": model_id, "status": "dry_run", "target_path": str(fpath)}

        with self._lock:
            self._jobs[model_id] = {"status": "downloading", "error": ""}

        try:
            # 1. Direct HTTP ONNX download (e.g. RVM MobileNetV3)
            if spec.get("url"):
                req = urllib.request.Request(
                    spec["url"],
                    headers={"User-Agent": "Mozilla/5.0 (compatible; Google-Agent; +https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"},
                )
                with urllib.request.urlopen(req, timeout=90) as resp:
                    data = resp.read()
                tmp = fpath.with_suffix(fpath.suffix + ".tmp")
                tmp.write_bytes(data)
                os.replace(tmp, fpath)
                self._mark_installed(model_id, str(fpath), len(data))
                return {"ok": True, "model_id": model_id, "status": "installed", "path": str(fpath), "bytes": len(data)}

            # 2. Faster-Whisper CTranslate2 real download (99+ languages)
            if spec.get("whisper_size"):
                from faster_whisper import download_model as fw_download  # type: ignore

                local_dir = fw_download(spec["whisper_size"], output_dir=str(fpath))
                self._mark_installed(model_id, str(local_dir), 0)
                return {"ok": True, "model_id": model_id, "status": "installed", "path": str(local_dir)}

            # 3. Hugging Face snapshot download (SAM 3, SAM 2.1 Large, Qwen3-ASR, BiRefNet)
            if spec.get("hf_repo"):
                from huggingface_hub import snapshot_download  # type: ignore

                local_dir = snapshot_download(repo_id=spec["hf_repo"], local_dir=str(fpath))
                self._mark_installed(model_id, str(local_dir), 0)
                return {"ok": True, "model_id": model_id, "status": "installed", "path": str(local_dir)}

            raise RuntimeError(f"No download source configured for {model_id}")
        except Exception as exc:
            with self._lock:
                self._jobs[model_id] = {"status": "error", "error": str(exc)}
            return {"ok": False, "model_id": model_id, "status": "error", "error": str(exc)}

    def _mark_installed(self, model_id: str, path: str, nbytes: int) -> None:
        with self._lock:
            man = self._read_manifest()
            man[model_id] = {"installed": True, "path": path, "bytes": nbytes, "at": time.time()}
            self._write_manifest(man)
            self._jobs[model_id] = {"status": "installed", "error": ""}
