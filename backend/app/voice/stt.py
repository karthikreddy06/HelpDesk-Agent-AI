"""Real CPU speech-to-text with faster-whisper.

The model is loaded lazily on first use and can be released again so the
approximately 1.9 GB sandbox can run STT and TTS sequentially. Concurrency is
bounded by a semaphore and every transcription runs under a timeout, so a
hostile or pathological upload cannot pin a worker.
"""
from __future__ import annotations

import asyncio
import logging
import threading

from app.config import get_settings
from app.voice.memory import release_memory

logger = logging.getLogger("helpdesk.voice")


class STTError(RuntimeError):
    """Speech-to-text is unavailable or failed; the message is always safe."""

    def __init__(self, message: str, code: str = "stt_unavailable"):
        super().__init__(message)
        self.code = code


class SpeechToText:
    def __init__(self, settings=None):
        self.settings = settings or get_settings()
        self._model = None
        self._lock = threading.Lock()
        self._semaphore = threading.BoundedSemaphore(
            max(1, int(self.settings.voice_max_concurrency))
        )
        self._load_error: str | None = None

    # -- model lifecycle ---------------------------------------------------
    @property
    def model_name(self) -> str:
        return self.settings.stt_model

    def is_available(self) -> bool:
        """Whether the configured model can be loaded (no inference performed)."""
        if self._model is not None:
            return True
        try:
            import faster_whisper  # noqa: F401
        except Exception:  # noqa: BLE001
            self._load_error = "The speech-to-text dependency is not installed."
            return False
        from pathlib import Path

        model_dir = Path(self.settings.stt_model_dir)
        cached = model_dir / f"models--Systran-faster-whisper-{self.settings.stt_model.replace('.', '.')}"
        if cached.exists():
            return True
        # Not cached locally: available only if a download is permitted.
        return bool(self.settings.stt_allow_download)

    def _ensure_model(self):
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is not None:
                return self._model
            try:
                from faster_whisper import WhisperModel
            except Exception:  # noqa: BLE001 - report a fixed, safe message
                self._load_error = "The speech-to-text dependency is not installed."
                raise STTError(self._load_error) from None
            try:
                self._model = WhisperModel(
                    self.settings.stt_model,
                    device=self.settings.stt_device,
                    compute_type=self.settings.stt_compute_type,
                    download_root=self.settings.stt_model_dir,
                    cpu_threads=max(1, int(self.settings.stt_cpu_threads)),
                )
            except Exception:  # noqa: BLE001 - model errors can contain paths
                logger.error("Speech-to-text model could not be loaded")
                self._load_error = "The speech-to-text model is unavailable."
                raise STTError(
                    "Speech-to-text is unavailable. Install the model or try the text chat.",
                    "stt_unavailable",
                ) from None
            return self._model

    def unload(self) -> None:
        """Release model memory and return it to the OS (sequential mode)."""
        with self._lock:
            self._model = None
        release_memory()

    # -- transcription -----------------------------------------------------
    def transcribe_samples(self, samples, sample_rate: int) -> dict:
        """Transcribe mono float32 samples; returns text plus non-sensitive stats."""
        model = self._ensure_model()
        with self._semaphore:
            try:
                segments, info = model.transcribe(
                    samples,
                    language=self.settings.stt_language,
                    beam_size=max(1, int(self.settings.stt_beam_size)),
                    initial_prompt=self.settings.stt_initial_prompt or None,
                    vad_filter=bool(self.settings.stt_vad_filter),
                    condition_on_previous_text=False,
                    temperature=0.0,
                )
                text = " ".join(segment.text.strip() for segment in segments).strip()
            except STTError:
                raise
            except Exception:  # noqa: BLE001 - never leak decoder/exception text
                logger.error("Speech-to-text failed")
                raise STTError(
                    "The audio could not be transcribed. Please try again.", "stt_failed"
                ) from None
        return {
            "text": text,
            "language": getattr(info, "language", self.settings.stt_language),
            "duration_seconds": round(float(getattr(info, "duration", 0.0)), 3),
            "model": self.settings.stt_model,
            "provider": "faster-whisper",
        }

    async def transcribe(self, samples, sample_rate: int, timeout: float | None = None) -> dict:
        """Async wrapper enforcing the configured transcription timeout."""
        limit = self.settings.stt_timeout if timeout is None else timeout
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(self.transcribe_samples, samples, sample_rate),
                timeout=limit,
            )
        except TimeoutError:
            logger.error("Speech-to-text timed out")
            raise STTError(
                "Transcription timed out. Please try a shorter recording.", "stt_timeout"
            ) from None


_stt: SpeechToText | None = None
_stt_lock = threading.Lock()


def get_stt() -> SpeechToText:
    global _stt
    with _stt_lock:
        if _stt is None:
            _stt = SpeechToText()
        return _stt


def reset_stt() -> None:
    global _stt
    with _stt_lock:
        if _stt is not None:
            _stt.unload()
        _stt = None
