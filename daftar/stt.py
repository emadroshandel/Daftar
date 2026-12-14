"""Speech-to-text engines (Whisper). Models load lazily on first use and stay in VRAM."""
from __future__ import annotations

import ctypes
import glob
import logging
import os
import subprocess
import threading
from pathlib import Path
from typing import Protocol

from .config import STTConfig

log = logging.getLogger("daftar.stt")

BILINGUAL_HINT = (
    "Personal notes in English and Persian. "
    "یادداشت‌های شخصی به فارسی و انگلیسی."
)


class Transcriber(Protocol):
    def transcribe(self, path: str | Path, language: str | None = None) -> dict: ...


def _prompt(cfg: STTConfig) -> str:
    vocab = ", ".join(cfg.vocabulary[:60])
    return f"{BILINGUAL_HINT} {vocab}".strip()


def _preload_cuda_libs() -> None:
    """faster-whisper needs cuBLAS + cuDNN 9. If they came from the pip nvidia-* wheels,
    preload them so the user does not have to set LD_LIBRARY_PATH by hand."""
    try:
        import nvidia  # type: ignore
    except ImportError:
        return
    roots = [Path(p) for p in getattr(nvidia, "__path__", [])]
    patterns = ["cublas/lib/libcublasLt.so*", "cublas/lib/libcublas.so*", "cuda_nvrtc/lib/libnvrtc*.so*",
                "cudnn/lib/libcudnn*.so*"]
    pending = [lib for root in roots for pat in patterns for lib in sorted(glob.glob(str(root / pat)))]
    # cuDNN 9 is split into several libraries that depend on each other; keep retrying
    # until no more can be loaded, so load order does not matter.
    while pending:
        failed = []
        for lib in pending:
            try:
                ctypes.CDLL(lib, mode=ctypes.RTLD_GLOBAL)
            except OSError:
                failed.append(lib)
        if len(failed) == len(pending):
            for lib in failed:
                log.debug("could not preload %s", lib)
            break
        pending = failed


SAMPLE_RATE = 16000


def load_audio(path: str | Path):
    """Decode any audio/video file to 16 kHz mono float32 with ffmpeg.
    (Avoids faster-whisper's own PyAV decoder, which breaks with newer PyAV versions.)"""
    import numpy as np

    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-i", str(path),
           "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", "-acodec", "pcm_s16le", "-"]
    try:
        out = subprocess.run(cmd, capture_output=True, check=True).stdout
    except FileNotFoundError as e:
        raise RuntimeError("ffmpeg is not installed. In Ubuntu run: sudo apt install -y ffmpeg") from e
    except subprocess.CalledProcessError as e:
        raise RuntimeError(f"ffmpeg could not read the audio: {e.stderr.decode(errors='ignore')[-400:]}") from e
    audio = np.frombuffer(out, np.int16).astype(np.float32) / 32768.0
    if audio.size == 0:
        raise RuntimeError("The recording is empty (no audio data). Check the microphone.")
    return audio


class FasterWhisperTranscriber:
    def __init__(self, cfg: STTConfig):
        self.cfg = cfg
        self._model = None
        self._lock = threading.Lock()

    def _load(self):
        if self._model is None:
            _preload_cuda_libs()
            from faster_whisper import WhisperModel

            log.info("Loading faster-whisper %s on %s (%s)", self.cfg.model, self.cfg.device, self.cfg.compute_type)
            self._model = WhisperModel(self.cfg.model, device=self.cfg.device, compute_type=self.cfg.compute_type)
        return self._model

    def transcribe(self, path, language=None) -> dict:
        with self._lock:
            model = self._load()
            kwargs = dict(
                beam_size=self.cfg.beam_size,
                vad_filter=self.cfg.vad,
                initial_prompt=_prompt(self.cfg),
                condition_on_previous_text=False,  # avoids repetition loops on long recordings
                task="transcribe",                  # never translate
            )
            if language:
                kwargs["language"] = language
            else:
                kwargs["multilingual"] = True       # re-detect language per segment (EN/FA switching)
            audio = load_audio(path)
            try:
                segments, info = model.transcribe(audio, **kwargs)
            except TypeError:                       # older faster-whisper without `multilingual`
                kwargs.pop("multilingual", None)
                segments, info = model.transcribe(audio, **kwargs)
            segs = [
                {"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip()}
                for s in segments
            ]
        return {
            "text": "\n".join(s["text"] for s in segs if s["text"]).strip(),
            "language": language or info.language,
            "language_probability": round(float(getattr(info, "language_probability", 0) or 0), 3),
            "duration": round(float(getattr(info, "duration", 0) or 0), 1),
            "segments": segs,
            "engine": f"faster-whisper/{self.cfg.model}",
        }


class TransformersTranscriber:
    """Fallback engine using Hugging Face transformers + PyTorch (cu128 build for RTX 50xx)."""

    HF_NAMES = {
        "large-v3": "openai/whisper-large-v3",
        "large-v3-turbo": "openai/whisper-large-v3-turbo",
        "medium": "openai/whisper-medium",
    }

    def __init__(self, cfg: STTConfig):
        self.cfg = cfg
        self._pipe = None
        self._lock = threading.Lock()

    def _load(self):
        if self._pipe is None:
            import torch
            from transformers import pipeline

            name = self.HF_NAMES.get(self.cfg.model, self.cfg.model)
            log.info("Loading transformers %s", name)
            self._pipe = pipeline(
                "automatic-speech-recognition",
                model=name,
                torch_dtype=torch.float16 if self.cfg.device.startswith("cuda") else torch.float32,
                device=self.cfg.device,
            )
        return self._pipe

    def transcribe(self, path, language=None) -> dict:
        with self._lock:
            pipe = self._load()
            gen = {"task": "transcribe"}
            if language:
                gen["language"] = language
            out = pipe(str(path), chunk_length_s=30, batch_size=8, return_timestamps=True, generate_kwargs=gen)
        segs = [
            {"start": (c.get("timestamp") or (0, 0))[0], "end": (c.get("timestamp") or (0, 0))[1], "text": c["text"].strip()}
            for c in out.get("chunks", [])
        ]
        return {
            "text": out["text"].strip(),
            "language": language or "",
            "language_probability": 0.0,
            "duration": segs[-1]["end"] if segs and segs[-1]["end"] else 0.0,
            "segments": segs,
            "engine": f"transformers/{self.cfg.model}",
        }


def make_transcriber(cfg: STTConfig) -> Transcriber:
    if cfg.engine == "transformers":
        return TransformersTranscriber(cfg)
    if cfg.engine == "faster-whisper":
        return FasterWhisperTranscriber(cfg)
    raise ValueError(f"Unknown stt.engine: {cfg.engine}")


def gpu_report() -> str:
    lines = []
    try:
        import ctranslate2

        lines.append(f"ctranslate2 {ctranslate2.__version__}, CUDA devices: {ctranslate2.get_cuda_device_count()}")
    except Exception as e:  # noqa: BLE001
        lines.append(f"ctranslate2 not usable: {e}")
    try:
        import torch

        if torch.cuda.is_available():
            lines.append(f"torch {torch.__version__}: {torch.cuda.get_device_name(0)} cc={torch.cuda.get_device_capability(0)}")
        else:
            lines.append(f"torch {torch.__version__}: CUDA not available")
    except ImportError:
        lines.append("torch not installed (only needed for engine=transformers)")
    if os.path.exists("/usr/lib/wsl/lib/libcuda.so.1"):
        lines.append("WSL GPU driver found (/usr/lib/wsl/lib)")
    return "\n".join(lines)
