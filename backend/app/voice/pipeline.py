"""Voice → agent → voice exchange on top of the existing text pipeline.

There is no second agent here. ``VoiceService`` validates and transcribes the
uploaded audio, then calls the same :class:`~app.api.ChatService` used by
``/api/chat`` with the same demo session, so authorization, injection screening,
PII redaction, domain restriction, citations, and session-bound ticket
confirmation are enforced identically for speech. Only the sanitized final
answer is synthesized.
"""
from __future__ import annotations

import logging
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import urlencode

from app.config import get_settings
from app.voice.audio import AudioValidationError, validate_audio
from app.voice.stt import SpeechToText, STTError
from app.voice.tts import SpeechSynthesizer, TTSError

logger = logging.getLogger("helpdesk.voice")

# Spoken confirmation words. Setting `confirmed` from speech is only ever a
# *request*: ChatService still honors it solely when the server holds a pending
# ticket for this session, so voice cannot bypass the confirmation control.
_AFFIRMATIVE = re.compile(
    r"^\s*(?:yes|yeah|yep|yup|sure|ok|okay|confirm|confirmed|correct|"
    r"go ahead|please do|do it|create it|that's right)\b",
    re.IGNORECASE,
)
_NEGATIVE = re.compile(
    r"^\s*(?:no|nope|cancel|cancelled|canceled|stop|don't|do not|never mind|nevermind)\b",
    re.IGNORECASE,
)
_SPOKEN_EMPLOYEE_ID = re.compile(r"\b(?:e|he)[\s-]+([0-9]{3,})(['’]?s)?\b", re.IGNORECASE)
_SPOKEN_EMPLOYEE_NUMBER = re.compile(
    r"\bemployee\s+(?:(?:number|id)\s+)?([0-9]{3,})(['’]?s)?\b", re.IGNORECASE
)


def spoken_confirmation_intent(transcript: str) -> str | None:
    """Return 'confirm', 'cancel', or None for a spoken reply."""
    if not isinstance(transcript, str) or not transcript.strip():
        return None
    if _NEGATIVE.match(transcript):
        return "cancel"
    if _AFFIRMATIVE.match(transcript):
        return "confirm"
    return None


def normalize_spoken_employee_ids(transcript: str) -> str:
    """Restore clearly spoken E-numbers before the existing classifier runs."""
    def canonical(match: re.Match[str]) -> str:
        return "E" + match.group(1) + ("'s" if match.group(2) else "")

    transcript = _SPOKEN_EMPLOYEE_ID.sub(canonical, transcript)
    return _SPOKEN_EMPLOYEE_NUMBER.sub(canonical, transcript)


@dataclass
class StoredAudio:
    audio_id: str
    data: bytes
    media_type: str
    created_at: float
    session_id: str
    characters: int = 0
    format: str = "wav"


@dataclass
class AudioStore:
    """Bounded in-memory store for synthesized replies (no files on disk)."""

    max_items: int = 32
    ttl_seconds: float = 900.0
    _items: dict[str, StoredAudio] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def put(self, data: bytes, media_type: str, session_id: str, characters: int, fmt: str) -> StoredAudio:
        record = StoredAudio(
            audio_id=str(uuid.uuid4()),
            data=data,
            media_type=media_type,
            created_at=time.time(),
            session_id=session_id,
            characters=characters,
            format=fmt,
        )
        with self._lock:
            self._evict_locked()
            while len(self._items) >= self.max_items:
                oldest = min(self._items.values(), key=lambda item: item.created_at)
                self._items.pop(oldest.audio_id, None)
            self._items[record.audio_id] = record
        return record

    def get(self, audio_id: str) -> StoredAudio | None:
        with self._lock:
            self._evict_locked()
            return self._items.get(audio_id)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    def _evict_locked(self) -> None:
        now = time.time()
        expired = [
            key for key, item in self._items.items() if now - item.created_at > self.ttl_seconds
        ]
        for key in expired:
            self._items.pop(key, None)


class VoiceService:
    """Speech in, speech out, through the existing secured chat pipeline."""

    def __init__(self, *, chat_service, stt=None, tts=None, store: AudioStore | None = None, settings=None):
        self.chat_service = chat_service
        self.settings = settings or get_settings()
        self._stt = stt
        self._tts = tts
        self.store = store or AudioStore()

    @property
    def stt(self) -> SpeechToText:
        # Built from this service's own settings so a deployment (or a test)
        # cannot accidentally use another instance's configuration.
        if self._stt is None:
            self._stt = SpeechToText(self.settings)
        return self._stt

    @property
    def tts(self) -> SpeechSynthesizer:
        if self._tts is None:
            self._tts = SpeechSynthesizer(self.settings)
        return self._tts

    def status(self) -> dict:
        """Availability for the UI; booleans and names only, never secrets."""
        try:
            tts_status = self.tts.status()
        except Exception:  # noqa: BLE001
            tts_status = {"provider": "unknown", "available": False}
        return {
            "enabled": bool(self.settings.voice_enabled),
            "stt": {
                "provider": "faster-whisper",
                "model": self.settings.stt_model,
                "available": bool(self.stt.is_available()),
                "max_seconds": float(self.settings.voice_max_seconds),
                "max_bytes": int(self.settings.voice_max_bytes),
            },
            "tts": tts_status,
            "reply_format": self.settings.voice_reply_format,
            "sequential_models": bool(self.settings.voice_sequential_models),
            "checked_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }

    def _release_stt(self) -> None:
        """Free whisper before loading Piper when memory is constrained."""
        if self.settings.voice_sequential_models and self._stt is not None:
            self._stt.unload()

    async def transcribe(self, data: bytes, content_type: str | None = None) -> dict:
        """Validate and transcribe uploaded audio; no agent call is made here."""
        if not self.settings.voice_enabled:
            raise AudioValidationError("Voice input is disabled for this deployment.", "voice_disabled")
        audio = validate_audio(data, content_type=content_type)
        result = await self.stt.transcribe(audio.samples, audio.sample_rate)
        if not result["text"].strip():
            raise AudioValidationError(
                "No speech was detected in the recording. Please try again.", "silent_audio"
            )
        return {
            "transcript": result["text"],
            "language": result["language"],
            "audio_seconds": round(audio.duration_seconds, 3),
            "source_format": audio.source_format,
            "model": result["model"],
            "provider": result["provider"],
        }

    async def speak(self, text: str, session_id: str = "") -> dict:
        """Synthesize already-sanitized text and store it for playback."""
        self._release_stt()
        result = await self.tts.synthesize(text)
        record = self.store.put(
            result["audio"],
            result["media_type"],
            session_id,
            int(result["characters"]),
            result["format"],
        )
        return {
            "audio_id": record.audio_id,
            "audio_url": f"/api/voice/audio/{record.audio_id}?{urlencode({'session_id': session_id})}",
            "media_type": record.media_type,
            "format": record.format,
            "provider": result["provider"],
            "characters": result["characters"],
            "duration_seconds": result.get("duration_seconds"),
        }

    async def chat(
        self,
        *,
        data: bytes,
        content_type: str | None,
        session_id: str | None,
        employee_id: str | None,
        speak_reply: bool = True,
        authenticated_employee_id: str | None = None,
    ) -> dict:
        """Full exchange: audio → transcript → existing chat pipeline → speech."""
        from app.api import ChatRequest

        started = time.time()
        transcription = await self.transcribe(data, content_type)
        transcript = transcription["transcript"]
        message = normalize_spoken_employee_ids(transcript)
        intent = spoken_confirmation_intent(transcript)
        request = ChatRequest(
            session_id=session_id,
            employee_id=employee_id,
            message=message,
            # Honored only when this session already holds a pending ticket.
            confirmed=intent == "confirm",
        )
        if authenticated_employee_id is None:
            response = await self.chat_service.chat(request)
        else:
            response = await self.chat_service.chat(
                request, authenticated_employee_id=authenticated_employee_id, channel="voice"
            )
        payload = response.model_dump()
        payload["transcript"] = transcript
        if message != transcript:
            payload["normalized_transcript"] = message
        payload["transcript_language"] = transcription["language"]
        payload["audio_seconds"] = transcription["audio_seconds"]
        payload["spoken_confirmation_intent"] = intent
        payload["stt_model"] = transcription["model"]
        if speak_reply and payload.get("answer"):
            try:
                speech = await self.speak(payload["answer"], session_id=payload["session_id"])
                payload.update(
                    {
                        "audio_id": speech["audio_id"],
                        "audio_url": speech["audio_url"],
                        "audio_media_type": speech["media_type"],
                        "audio_format": speech["format"],
                        "tts_provider": speech["provider"],
                        "tts_error": None,
                    }
                )
            except TTSError as exc:
                # A TTS failure never suppresses the text answer.
                payload.update(
                    {
                        "audio_id": None,
                        "audio_url": None,
                        "tts_provider": self.tts.provider() if self._tts else None,
                        "tts_error": {"code": exc.code, "message": str(exc)},
                    }
                )
        payload["elapsed_seconds"] = round(time.time() - started, 2)
        return payload

    def safe_error(self, exc: Exception) -> dict:
        """Map a voice exception to a fixed, safe client error."""
        if isinstance(exc, AudioValidationError):
            return {"code": exc.code, "message": str(exc)}
        if isinstance(exc, STTError):
            return {"code": exc.code, "message": str(exc)}
        if isinstance(exc, TTSError):
            return {"code": exc.code, "message": str(exc)}
        return {"code": "voice_failure", "message": "The voice request could not be completed."}


_voice_service: VoiceService | None = None
_voice_lock = threading.Lock()


def get_voice_service(chat_service) -> VoiceService:
    global _voice_service
    with _voice_lock:
        if _voice_service is None or _voice_service.chat_service is not chat_service:
            _voice_service = VoiceService(chat_service=chat_service)
        return _voice_service


def reset_voice_service() -> None:
    global _voice_service
    with _voice_lock:
        if _voice_service is not None:
            _voice_service.store.clear()
        _voice_service = None
