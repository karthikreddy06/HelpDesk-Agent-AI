"""Strict audio decoding and validation for the voice endpoints.

Uploaded bytes are treated as hostile input: format, size, duration, channel
count, and loudness are checked before any speech model sees them. Decoding is
done in memory, so the API path never writes caller audio to disk; the
``temporary_audio_file`` helper exists for callers that genuinely need a path and
always removes the file.
"""
from __future__ import annotations

import io
import logging
import math
import os
import tempfile
import wave
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

import numpy as np

from app.config import get_settings

logger = logging.getLogger("helpdesk.voice")

TARGET_SAMPLE_RATE = 16000


class AudioValidationError(ValueError):
    """Raised for audio that is empty, too large, too long, silent, or corrupt.

    Messages are fixed strings: caller-supplied bytes are never reflected back.
    """

    def __init__(self, message: str, code: str = "invalid_audio"):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ValidatedAudio:
    samples: np.ndarray  # mono float32 at TARGET_SAMPLE_RATE
    sample_rate: int
    duration_seconds: float
    source_format: str
    source_sample_rate: int
    rms: float

    @property
    def is_empty(self) -> bool:
        return self.samples.size == 0


def _decode_with_av(data: bytes, max_seconds: float) -> tuple[np.ndarray, int, str]:
    import av

    try:
        with av.open(io.BytesIO(data), mode="r") as container:
            if not container.streams.audio:
                raise AudioValidationError(
                    "The uploaded file does not contain an audio stream.", "unsupported_format"
                )
            stream = container.streams.audio[0]
            container_format = (container.format.name or "unknown").split(",")[0]
            try:
                source_rate = int(stream.rate or 0)
            except AttributeError:  # pragma: no cover - older PyAV
                source_rate = int(stream.codec_context.sample_rate or 0)
            resampler = av.AudioResampler(
                format="flt", layout="mono", rate=TARGET_SAMPLE_RATE
            )
            frames: list[np.ndarray] = []
            sample_count = 0
            for frame in container.decode(stream):
                for resampled in resampler.resample(frame):
                    samples = resampled.to_ndarray().reshape(-1)
                    sample_count += samples.size
                    if sample_count > max_seconds * TARGET_SAMPLE_RATE:
                        raise AudioValidationError(
                            f"The audio clip is too long. The limit is {int(max_seconds)} seconds.",
                            "audio_too_long",
                        )
                    frames.append(samples)
    except AudioValidationError:
        raise
    except Exception:  # noqa: BLE001 - a decode failure is a caller error, not a crash
        raise AudioValidationError(
            "The audio could not be decoded. Send a valid WAV, WebM, OGG, MP3, FLAC, or M4A file.",
            "corrupt_audio",
        ) from None
    if not frames:
        raise AudioValidationError("The uploaded audio contains no samples.", "corrupt_audio")
    samples = np.concatenate(frames).astype(np.float32)
    return samples, source_rate or TARGET_SAMPLE_RATE, container_format


def _decode_wave(data: bytes, max_seconds: float) -> tuple[np.ndarray, int, str]:
    """Stdlib fallback for plain PCM WAV (keeps the boundary usable without PyAV)."""
    try:
        with wave.open(io.BytesIO(data), "rb") as handle:
            channels = handle.getnchannels()
            width = handle.getsampwidth()
            rate = handle.getframerate()
            if rate > 0 and handle.getnframes() / rate > max_seconds:
                raise AudioValidationError(
                    f"The audio clip is too long. The limit is {int(max_seconds)} seconds.",
                    "audio_too_long",
                )
            raw = handle.readframes(handle.getnframes())
    except AudioValidationError:
        raise
    except Exception:  # noqa: BLE001
        raise AudioValidationError(
            "The audio could not be decoded. Send a valid WAV, WebM, OGG, MP3, FLAC, or M4A file.",
            "corrupt_audio",
        ) from None
    if width != 2:
        raise AudioValidationError(
            "Only 16-bit PCM WAV is supported by the fallback decoder.", "unsupported_format"
        )
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    if rate != TARGET_SAMPLE_RATE and samples.size:
        samples = _resample_linear(samples, rate, TARGET_SAMPLE_RATE)
    return samples, rate, "wav"


def _resample_linear(samples: np.ndarray, source_rate: int, target_rate: int) -> np.ndarray:
    if source_rate <= 0 or samples.size == 0:
        return samples
    duration = samples.size / float(source_rate)
    target_count = max(1, round(duration * target_rate))
    source_x = np.linspace(0.0, duration, num=samples.size, endpoint=False)
    target_x = np.linspace(0.0, duration, num=target_count, endpoint=False)
    return np.interp(target_x, source_x, samples).astype(np.float32)


def validate_audio(
    data: bytes,
    *,
    content_type: str | None = None,
    max_bytes: int | None = None,
    max_seconds: float | None = None,
    min_seconds: float | None = None,
    silence_rms: float | None = None,
) -> ValidatedAudio:
    """Decode and validate caller audio, or raise :class:`AudioValidationError`."""
    settings = get_settings()
    max_bytes = settings.voice_max_bytes if max_bytes is None else max_bytes
    max_seconds = settings.voice_max_seconds if max_seconds is None else max_seconds
    min_seconds = settings.voice_min_seconds if min_seconds is None else min_seconds
    silence_rms = settings.voice_silence_rms if silence_rms is None else silence_rms

    if data is None or len(data) == 0:
        raise AudioValidationError("No audio was received.", "empty_audio")
    if len(data) > max_bytes:
        raise AudioValidationError(
            "The audio file is too large. The limit is "
            f"{max_bytes // 1024} KB.",
            "audio_too_large",
        )
    _reject_unsupported_content_type(content_type)

    try:
        samples, source_rate, source_format = _decode_with_av(data, max_seconds)
    except AudioValidationError as exc:
        if exc.code == "unsupported_format":
            raise
        samples, source_rate, source_format = _decode_wave(data, max_seconds)

    if samples.size == 0:
        raise AudioValidationError("The uploaded audio contains no samples.", "corrupt_audio")
    samples = np.nan_to_num(samples, nan=0.0, posinf=0.0, neginf=0.0)
    samples = np.clip(samples, -1.0, 1.0).astype(np.float32)
    duration = samples.size / float(TARGET_SAMPLE_RATE)
    if not math.isfinite(duration) or duration <= 0:
        raise AudioValidationError("The uploaded audio contains no samples.", "corrupt_audio")
    if duration < min_seconds:
        raise AudioValidationError(
            "The audio clip is too short to transcribe. Please record a full sentence.",
            "audio_too_short",
        )
    if duration > max_seconds:
        raise AudioValidationError(
            f"The audio clip is too long. The limit is {int(max_seconds)} seconds.",
            "audio_too_long",
        )
    rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))
    if rms < silence_rms:
        raise AudioValidationError(
            "No speech was detected in the recording. Please speak closer to the microphone and try again.",
            "silent_audio",
        )
    return ValidatedAudio(
        samples=samples,
        sample_rate=TARGET_SAMPLE_RATE,
        duration_seconds=duration,
        source_format=source_format,
        source_sample_rate=source_rate,
        rms=rms,
    )


def _reject_unsupported_content_type(content_type: str | None) -> None:
    """Reject obviously non-audio declarations; absent/ generic types are allowed.

    The container itself is still validated by decoding, so this is an early,
    cheap rejection rather than the only check.
    """
    if not content_type:
        return
    base = content_type.split(";")[0].strip().lower()
    if not base or base in {"application/octet-stream", "binary/octet-stream"}:
        return
    if base.startswith("audio/"):
        return
    if base in {"video/webm", "video/ogg", "video/mp4", "application/ogg"}:
        return
    raise AudioValidationError(
        "Unsupported audio format. Send WAV, WebM, OGG, MP3, FLAC, or M4A audio.",
        "unsupported_format",
    )


def encode_wav(samples: np.ndarray, sample_rate: int) -> bytes:
    """Encode mono float32 samples as 16-bit PCM WAV bytes."""
    clipped = np.clip(np.nan_to_num(samples, nan=0.0), -1.0, 1.0)
    pcm = (clipped * 32767.0).astype(np.int16)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(pcm.tobytes())
    return buffer.getvalue()


def encode_opus(samples: np.ndarray, sample_rate: int, bitrate: int = 24000) -> bytes:
    """Encode mono float32 samples as OGG/Opus bytes (compact for browsers)."""
    import av

    buffer = io.BytesIO()
    with av.open(buffer, mode="w", format="ogg") as container:
        stream = container.add_stream("libopus", rate=48000)
        stream.bit_rate = bitrate
        resampler = av.AudioResampler(format="s16", layout="mono", rate=48000)
        frame = av.AudioFrame.from_ndarray(
            (np.clip(samples, -1.0, 1.0) * 32767.0).astype(np.int16).reshape(1, -1),
            format="s16",
            layout="mono",
        )
        frame.sample_rate = sample_rate
        frame.pts = 0
        for resampled in resampler.resample(frame):
            for packet in stream.encode(resampled):
                container.mux(packet)
        for packet in stream.encode(None):
            container.mux(packet)
    return buffer.getvalue()


@contextmanager
def temporary_audio_file(data: bytes, suffix: str = ".wav") -> Iterator[str]:
    """Write audio to a private temporary path and always delete it afterwards."""
    handle, path = tempfile.mkstemp(prefix="helpdesk-voice-", suffix=suffix)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        yield path
    finally:
        try:
            os.unlink(path)
        except OSError:  # pragma: no cover - best effort cleanup
            logger.warning("Temporary voice file could not be removed")


def audio_stats(samples: np.ndarray, sample_rate: int) -> dict:
    """Small, non-sensitive summary used in responses and tests."""
    return {
        "duration_seconds": round(samples.size / float(sample_rate), 3) if samples.size else 0.0,
        "rms": round(float(np.sqrt(np.mean(np.square(samples, dtype=np.float64)))), 5)
        if samples.size
        else 0.0,
    }
