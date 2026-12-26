"""Real text-to-speech: local Piper voices, with edge-tts as an explicit opt-in.

Only sanitized, redacted agent text is ever synthesized. The spoken form drops
citation markers and control characters and is length-capped, but never adds
content. Audio is returned as bytes; nothing is written to disk.
"""
from __future__ import annotations

import asyncio
import logging
import re
import threading

import numpy as np

from app.config import get_settings
from app.security.pii import redact_text
from app.voice.audio import encode_opus, encode_wav
from app.voice.memory import release_memory

logger = logging.getLogger("helpdesk.voice")


class TTSError(RuntimeError):
    """Speech synthesis is unavailable or failed; the message is always safe."""

    def __init__(self, message: str, code: str = "tts_unavailable"):
        super().__init__(message)
        self.code = code


_CITATION_MARKER = re.compile(r"\[[A-Z0-9-]+#[a-z0-9-]+#\d+\]")
_BRACKET_NOISE = re.compile(r"[\[\]{}<>]")
_WHITESPACE = re.compile(r"\s+")
_SPOKEN_ABBREVIATIONS = {
    "wfh": "work from home",
    "WFH": "work from home",
    "HR": "H R",
    "IT": "I T",
    "PII": "personal information",
}


def speech_safe_text(text: str, max_chars: int) -> str:
    """Reduce an already-sanitized answer to speakable text.

    This function only removes material (citations, brackets, extra whitespace)
    and expands a few abbreviations for pronunciation. It never introduces new
    claims, so the spoken answer cannot diverge from the displayed answer.
    """
    if not isinstance(text, str):
        return ""
    cleaned = redact_text(text)
    cleaned = _CITATION_MARKER.sub("", cleaned)
    cleaned = _BRACKET_NOISE.sub(" ", cleaned)
    cleaned = cleaned.replace("’", "'").replace("“", '"').replace("”", '"')
    for source, spoken in _SPOKEN_ABBREVIATIONS.items():
        cleaned = re.sub(rf"\b{re.escape(source)}\b", spoken, cleaned)
    cleaned = _WHITESPACE.sub(" ", cleaned).strip()
    if len(cleaned) > max_chars:
        # Prefer a complete sentence in the spoken excerpt. The full grounded
        # answer and all validated citations remain in the text response.
        excerpt = cleaned[:max_chars]
        sentence_ends = [match.end() for match in re.finditer(r"[.!?](?:\s|$)", excerpt)]
        if sentence_ends and sentence_ends[-1] >= max_chars // 2:
            cleaned = excerpt[:sentence_ends[-1]].strip()
        else:
            clipped = excerpt.rsplit(" ", 1)[0]
            cleaned = f"{clipped}." if clipped else excerpt
    return cleaned


class SpeechSynthesizer:
    def __init__(self, settings=None):
        self.settings = settings or get_settings()
        self._voice = None
        self._lock = threading.Lock()
        self._semaphore = threading.BoundedSemaphore(
            max(1, int(self.settings.voice_max_concurrency))
        )

    # -- availability ------------------------------------------------------
    def provider(self) -> str:
        return (self.settings.tts_provider or "disabled").strip().lower()

    def is_available(self) -> bool:
        provider = self.provider()
        if provider == "disabled":
            return False
        if provider == "edge":
            return bool(self.settings.tts_edge_enabled) and self._edge_importable()
        if provider == "piper":
            return self._piper_importable() and self._voice_path().exists()
        return False

    def _voice_path(self):
        from pathlib import Path

        return Path(self.settings.tts_voice_path)

    @staticmethod
    def _piper_importable() -> bool:
        try:
            from piper import PiperVoice  # noqa: F401
        except Exception:  # noqa: BLE001
            return False
        return True

    @staticmethod
    def _edge_importable() -> bool:
        try:
            import edge_tts  # noqa: F401
        except Exception:  # noqa: BLE001
            return False
        return True

    def status(self) -> dict:
        """Non-sensitive availability summary (no paths, keys, or endpoints)."""
        return {
            "provider": self.provider(),
            "available": self.is_available(),
            "voice_configured": self._voice_path().name if self.provider() == "piper" else None,
            "edge_fallback_enabled": bool(self.settings.tts_edge_enabled),
            "max_chars": int(self.settings.tts_max_chars),
            "format": self.settings.voice_reply_format,
        }

    # -- model lifecycle ---------------------------------------------------
    def _ensure_voice(self):
        if self._voice is not None:
            return self._voice
        with self._lock:
            if self._voice is not None:
                return self._voice
            if not self._piper_importable():
                raise TTSError("The speech synthesis dependency is not installed.")
            path = self._voice_path()
            if not path.exists():
                raise TTSError(
                    "The speech voice model is not installed. Run the voice model setup or use text chat."
                )
            try:
                from piper import PiperVoice

                self._voice = PiperVoice.load(str(path))
            except Exception:  # noqa: BLE001 - load errors can contain paths
                logger.error("Piper voice could not be loaded")
                raise TTSError("Speech synthesis is unavailable.") from None
            return self._voice

    def unload(self) -> None:
        with self._lock:
            self._voice = None
        release_memory()

    # -- synthesis ---------------------------------------------------------
    def synthesize_samples(self, text: str) -> tuple[np.ndarray, int]:
        """Return mono float32 samples and sample rate from the local Piper voice."""
        voice = self._ensure_voice()
        from piper import SynthesisConfig

        config = SynthesisConfig(length_scale=float(self.settings.tts_length_scale))
        with self._semaphore:
            try:
                chunks = list(voice.synthesize(text, config))
            except Exception:  # noqa: BLE001
                logger.error("Speech synthesis failed")
                raise TTSError("The response could not be spoken aloud.", "tts_failed") from None
        if not chunks:
            raise TTSError("The response could not be spoken aloud.", "tts_failed")
        samples = np.concatenate([chunk.audio_float_array for chunk in chunks]).astype(np.float32)
        rate = int(chunks[0].sample_rate)
        return samples, rate

    async def _synthesize_edge(self, text: str) -> bytes:
        """Explicitly enabled optional fallback (network service, off by default)."""
        if not self.settings.tts_edge_enabled:
            raise TTSError("The edge-tts fallback is disabled.", "tts_disabled")
        try:
            import edge_tts
        except Exception:  # noqa: BLE001
            raise TTSError("The edge-tts dependency is not installed.") from None
        try:
            communicate = edge_tts.Communicate(text, self.settings.tts_edge_voice)
            buffer = bytearray()
            async for chunk in communicate.stream():
                if chunk.get("type") == "audio":
                    buffer.extend(chunk["data"])
        except Exception:  # noqa: BLE001 - network failures must not leak details
            logger.error("edge-tts synthesis failed")
            raise TTSError("The fallback speech service is unavailable.", "tts_failed") from None
        if not buffer:
            raise TTSError("The fallback speech service returned no audio.", "tts_failed")
        return bytes(buffer)

    async def synthesize(self, text: str, *, fmt: str | None = None, timeout: float | None = None) -> dict:
        """Synthesize sanitized text and return audio bytes plus metadata."""
        limit = self.settings.tts_timeout if timeout is None else timeout
        spoken = speech_safe_text(text, int(self.settings.tts_max_chars))
        if not spoken:
            raise TTSError("There was no speakable text in the response.", "tts_empty_text")
        fmt = (fmt or self.settings.voice_reply_format).strip().lower()
        provider = self.provider()
        if provider == "disabled":
            raise TTSError("Speech synthesis is disabled for this deployment.", "tts_disabled")

        try:
            if provider == "edge":
                audio = await asyncio.wait_for(self._synthesize_edge(spoken), timeout=limit)
                return {
                    "audio": audio,
                    "media_type": "audio/mpeg",
                    "format": "mp3",
                    "provider": "edge-tts",
                    "characters": len(spoken),
                    "spoken_text": spoken,
                }
            samples, rate = await asyncio.wait_for(
                asyncio.to_thread(self.synthesize_samples, spoken), timeout=limit
            )
        except TTSError:
            raise
        except TimeoutError:
            logger.error("Speech synthesis timed out")
            raise TTSError("Speech synthesis timed out.", "tts_timeout") from None

        if fmt == "opus":
            try:
                audio = encode_opus(samples, rate)
                media_type, out_format = "audio/ogg", "ogg-opus"
            except Exception:  # noqa: BLE001 - codec missing: fall back to WAV, still real audio
                logger.warning("Opus encoding unavailable; returning WAV")
                audio, media_type, out_format = encode_wav(samples, rate), "audio/wav", "wav"
        else:
            audio, media_type, out_format = encode_wav(samples, rate), "audio/wav", "wav"
        return {
            "audio": audio,
            "media_type": media_type,
            "format": out_format,
            "provider": "piper",
            "characters": len(spoken),
            "spoken_text": spoken,
            "sample_rate": rate,
            "duration_seconds": round(samples.size / float(rate), 3),
        }


_tts: SpeechSynthesizer | None = None
_tts_lock = threading.Lock()


def get_tts() -> SpeechSynthesizer:
    global _tts
    with _tts_lock:
        if _tts is None:
            _tts = SpeechSynthesizer()
        return _tts


def reset_tts() -> None:
    global _tts
    with _tts_lock:
        if _tts is not None:
            _tts.unload()
        _tts = None
