"""Real two-way voice for the helpdesk agent (Phase 4).

Speech-to-text is a real CPU ``faster-whisper`` model and text-to-speech is a
real local Piper voice. Nothing in this package is mocked: if a model is
missing the request fails loudly with a safe message instead of returning fake
audio or a fabricated transcript.

The voice path deliberately owns no agent logic. A transcript is handed to the
same :class:`~app.api.ChatService` pipeline that ``/api/chat`` uses, so every
existing control (session identity, authorization, injection screening, PII
redaction, domain restriction, citations, and session-bound ticket
confirmation) applies unchanged. Only the already-sanitized final answer is
ever sent to the speech synthesizer.
"""
from __future__ import annotations

from app.voice.audio import AudioValidationError, ValidatedAudio, validate_audio
from app.voice.memory import release_memory, resident_mb
from app.voice.pipeline import VoiceService, get_voice_service, reset_voice_service
from app.voice.stt import SpeechToText, STTError, get_stt, reset_stt
from app.voice.tts import SpeechSynthesizer, TTSError, get_tts, reset_tts

__all__ = [
    "AudioValidationError",
    "STTError",
    "SpeechSynthesizer",
    "SpeechToText",
    "TTSError",
    "ValidatedAudio",
    "VoiceService",
    "get_stt",
    "get_tts",
    "get_voice_service",
    "release_memory",
    "reset_stt",
    "reset_tts",
    "reset_voice_service",
    "resident_mb",
    "validate_audio",
]
