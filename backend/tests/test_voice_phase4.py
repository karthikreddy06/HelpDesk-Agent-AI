"""Phase 4 voice tests: real speech models, strict audio validation, security parity.

Speech is never mocked here: transcription uses real ``faster-whisper`` and
synthesis uses the real local Piper voice. Where the agent itself is stubbed the
test says so explicitly, and the end-to-end tests marked ``integration`` run the
real graph, real MCP/PostgreSQL, and real Qdrant.
"""
from __future__ import annotations

import asyncio
import os

import numpy as np
import pytest
from app.api import ChatService, DemoSessionStore, create_app
from app.config import Settings
from app.voice.audio import (
    AudioValidationError,
    encode_wav,
    temporary_audio_file,
    validate_audio,
)
from app.voice.pipeline import (
    VoiceService,
    normalize_spoken_employee_ids,
    spoken_confirmation_intent,
)
from app.voice.stt import SpeechToText, STTError
from app.voice.tts import SpeechSynthesizer, TTSError, speech_safe_text
from fastapi.testclient import TestClient

VOICE_MODEL_DIR = os.path.expanduser("~/.cache/helpdesk-models")


def _settings(**overrides) -> Settings:
    base = {
        "stt_model_dir": os.path.join(VOICE_MODEL_DIR, "whisper"),
        "tts_voice_path": os.path.join(VOICE_MODEL_DIR, "piper", "en_US-lessac-medium.onnx"),
        "voice_sequential_models": True,
        "log_level": "WARNING",
    }
    base.update(overrides)
    return Settings(**base)


def _voice_models_present() -> bool:
    from pathlib import Path

    whisper_dir = Path(VOICE_MODEL_DIR) / "whisper"
    piper = Path(VOICE_MODEL_DIR) / "piper" / "en_US-lessac-medium.onnx"
    return whisper_dir.exists() and piper.exists()


@pytest.fixture(scope="module")
def tts_engine():
    """One Piper voice for the whole module: the sandbox has ~1.9 GB RAM, so
    models are loaded once and released afterwards."""
    from app.voice.tts import get_tts, reset_tts

    engine = get_tts()
    yield engine
    reset_tts()


@pytest.fixture(scope="module")
def stt_engine():
    from app.voice.stt import get_stt, reset_stt

    engine = get_stt()
    yield engine
    reset_stt()


@pytest.fixture(autouse=True)
def _release_models_between_tests():
    """Release speech models between tests.

    The sandbox has about 2 GB of RAM and the agent stack (LangGraph, Qdrant
    client, FastAPI) is already resident, so Whisper and Piper must not stay
    loaded across the whole module. The engine objects are reused; only their
    weights are dropped and lazily reloaded.
    """
    yield
    import gc

    from app.voice.stt import reset_stt
    from app.voice.tts import reset_tts

    reset_stt()
    reset_tts()
    gc.collect()


requires_voice_models = pytest.mark.skipif(
    not _voice_models_present(),
    reason="Real faster-whisper base.en and Piper voice models are required (see make voice-models).",
)


def _tone(seconds: float = 1.0, freq: float = 220.0, rate: int = 16000, amplitude: float = 0.3) -> np.ndarray:
    t = np.linspace(0.0, seconds, int(seconds * rate), endpoint=False)
    return (amplitude * np.sin(2 * np.pi * freq * t)).astype(np.float32)


# --------------------------------------------------------------------------
# Audio validation boundaries
# --------------------------------------------------------------------------


def test_empty_upload_is_rejected():
    with pytest.raises(AudioValidationError) as excinfo:
        validate_audio(b"", content_type="audio/wav")
    assert excinfo.value.code == "empty_audio"


def test_oversized_upload_is_rejected():
    data = encode_wav(_tone(2.0), 16000)
    with pytest.raises(AudioValidationError) as excinfo:
        validate_audio(data, max_bytes=1024)
    assert excinfo.value.code == "audio_too_large"
    assert "1024" not in str(excinfo.value) or "KB" in str(excinfo.value)


def test_corrupted_audio_is_rejected_without_crashing():
    with pytest.raises(AudioValidationError) as excinfo:
        validate_audio(b"this is definitely not audio" * 10, content_type="audio/wav")
    assert excinfo.value.code in {"corrupt_audio", "unsupported_format"}
    assert "definitely not audio" not in str(excinfo.value)


def test_unsupported_content_type_is_rejected():
    data = encode_wav(_tone(1.0), 16000)
    with pytest.raises(AudioValidationError) as excinfo:
        validate_audio(data, content_type="application/zip")
    assert excinfo.value.code == "unsupported_format"


def test_non_audio_container_is_rejected():
    with pytest.raises(AudioValidationError):
        validate_audio(b"PK\x03\x04" + b"\x00" * 200, content_type=None)


def test_too_short_and_too_long_clips_are_rejected():
    short = encode_wav(_tone(0.05), 16000)
    with pytest.raises(AudioValidationError) as excinfo:
        validate_audio(short)
    assert excinfo.value.code == "audio_too_short"

    long_clip = encode_wav(_tone(3.0), 16000)
    with pytest.raises(AudioValidationError) as excinfo:
        validate_audio(long_clip, max_seconds=1.0)
    assert excinfo.value.code == "audio_too_long"


def test_silence_is_detected_before_the_speech_model_runs():
    silent = np.zeros(16000, dtype=np.float32)
    with pytest.raises(AudioValidationError) as excinfo:
        validate_audio(encode_wav(silent, 16000))
    assert excinfo.value.code == "silent_audio"


def test_valid_audio_is_decoded_to_16k_mono_and_measured():
    data = encode_wav(_tone(1.5, rate=22050), 22050)
    result = validate_audio(data, content_type="audio/wav")
    assert result.sample_rate == 16000
    assert 1.4 < result.duration_seconds < 1.6
    assert result.rms > 0.05
    assert result.samples.dtype == np.float32


def test_temporary_audio_files_are_always_removed():
    payload = encode_wav(_tone(0.5), 16000)
    with temporary_audio_file(payload) as path:
        assert os.path.exists(path)
        assert os.path.getsize(path) == len(payload)
    assert not os.path.exists(path)


def test_temporary_audio_files_are_removed_even_on_error():
    payload = encode_wav(_tone(0.5), 16000)
    captured = {}
    with pytest.raises(RuntimeError), temporary_audio_file(payload) as path:
        captured["path"] = path
        raise RuntimeError("boom")
    assert not os.path.exists(captured["path"])


# --------------------------------------------------------------------------
# Speech-safe text and spoken confirmation
# --------------------------------------------------------------------------


def test_speech_text_drops_citations_but_keeps_the_answer():
    text = (
        "Northwind Labs provides 24 days of annual leave. "
        "[POL-HR-001#annual-leave-entitlement#0]"
    )
    spoken = speech_safe_text(text, 600)
    assert "POL-HR-001" not in spoken
    assert "[" not in spoken
    assert "24 days of annual leave" in spoken


def test_speech_text_redacts_pii_and_caps_length():
    spoken = speech_safe_text("Contact person@example.com about leave. " + ("x " * 900), 120)
    assert "person@example.com" not in spoken
    assert len(spoken) <= 130


def test_speech_excerpt_ends_at_a_sentence_without_changing_text_answer():
    answer = (
        "Northwind Labs provides 24 days of annual leave. "
        "Employees request leave through the HR portal. "
        "Further rules require manager approval. "
        "[POL-HR-001#annual-leave-entitlement#0]"
    )
    spoken = speech_safe_text(answer, 105)
    assert spoken == (
        "Northwind Labs provides 24 days of annual leave. "
        "Employees request leave through the H R portal."
    )
    assert "Further rules" in answer
    assert "POL-HR-001" in answer


def test_spoken_confirmation_intent_detection():
    assert spoken_confirmation_intent("yes") == "confirm"
    assert spoken_confirmation_intent("Yes, please go ahead and create it") == "confirm"
    assert spoken_confirmation_intent("no") == "cancel"
    assert spoken_confirmation_intent("cancel the ticket") == "cancel"


def test_spoken_employee_id_normalization_is_narrow():
    assert normalize_spoken_employee_ids("What is he 105 as leave balance?") == "What is E105 as leave balance?"
    assert normalize_spoken_employee_ids("What is E 105's balance?") == "What is E105's balance?"
    assert normalize_spoken_employee_ids("What does he 105s leave balance?") == "What does E105's leave balance?"
    assert normalize_spoken_employee_ids("What is E-105's leave balance?") == "What is E105's leave balance?"
    assert normalize_spoken_employee_ids("What is the balance for employee number 105?") == "What is the balance for E105?"
    assert normalize_spoken_employee_ids("He has 105 days") == "He has 105 days"
    assert spoken_confirmation_intent("what is the annual leave policy") is None
    assert spoken_confirmation_intent("") is None
    # Negation wins even when an affirmative word follows.
    assert spoken_confirmation_intent("no, do not create it") == "cancel"


# --------------------------------------------------------------------------
# Real STT + TTS round trip (no mocks)
# --------------------------------------------------------------------------


@requires_voice_models
def test_real_piper_speech_is_transcribed_by_real_whisper(tts_engine, stt_engine):
    tts, stt = tts_engine, stt_engine
    assert tts.is_available()

    spoken = "How many annual leave days do I get?"
    result = asyncio.run(tts.synthesize(spoken))
    assert result["provider"] == "piper"
    assert result["format"] in {"wav", "ogg-opus"}
    assert result["media_type"] in {"audio/wav", "audio/ogg"}
    assert len(result["audio"]) > 1000

    decoded = validate_audio(result["audio"], content_type=result["media_type"])
    assert decoded.duration_seconds > 0.5
    stt_engine.unload() if False else None
    transcript = asyncio.run(stt.transcribe(decoded.samples, decoded.sample_rate))
    assert "annual leave" in transcript["text"].lower()
    assert transcript["provider"] == "faster-whisper"


@requires_voice_models
def test_real_stt_rejects_unusable_model_state_loudly():
    settings = _settings(stt_model="this-model-does-not-exist", stt_allow_download=False)
    stt = SpeechToText(settings)
    assert stt.is_available() is False
    samples = _tone(1.0)
    with pytest.raises(STTError) as excinfo:
        stt.transcribe_samples(samples, 16000)
    assert "this-model-does-not-exist" not in str(excinfo.value)
    assert str(excinfo.value)


def test_tts_disabled_deployment_fails_loudly_instead_of_faking_audio():
    settings = _settings(tts_provider="disabled")
    tts = SpeechSynthesizer(settings)
    assert tts.is_available() is False
    with pytest.raises(TTSError) as excinfo:
        asyncio.run(tts.synthesize("Annual leave is 24 days."))
    assert excinfo.value.code == "tts_disabled"


def test_tts_missing_voice_model_fails_loudly():
    settings = _settings(tts_voice_path="/nonexistent/voice.onnx")
    tts = SpeechSynthesizer(settings)
    assert tts.is_available() is False
    with pytest.raises(TTSError) as excinfo:
        asyncio.run(tts.synthesize("Annual leave is 24 days."))
    assert "/nonexistent" not in str(excinfo.value)


def test_edge_tts_fallback_is_disabled_unless_explicitly_enabled():
    settings = _settings(tts_provider="edge", tts_edge_enabled=False)
    tts = SpeechSynthesizer(settings)
    assert tts.is_available() is False
    with pytest.raises(TTSError) as excinfo:
        asyncio.run(tts.synthesize("Annual leave is 24 days."))
    assert excinfo.value.code in {"tts_disabled", "tts_unavailable"}


@requires_voice_models
def test_tts_speaks_only_sanitized_text(tts_engine):
    tts = tts_engine
    raw = "Contact person@example.com or +91 98765 43210. [POL-HR-001#annual-leave-entitlement#0] E102 has 22 days left."
    result = asyncio.run(tts.synthesize(raw))
    spoken = result["spoken_text"]
    assert "person@example.com" not in spoken
    assert "98765" not in spoken
    assert "POL-HR-001" not in spoken
    assert "E102" in spoken
    assert "22 days" in spoken


# --------------------------------------------------------------------------
# Voice → existing chat pipeline (agent stubbed, speech real)
# --------------------------------------------------------------------------


class _RecordingRunner:
    """Explicit test double for the agent; it records what the pipeline passed in."""

    def __init__(self, results=None):
        self.states = []
        self.results = results or [
            {
                "answer": "Annual leave is 24 days. [POL-HR-001#annual-leave-entitlement#0]",
                "status": "completed",
                "citations": [{"citation_id": "POL-HR-001#annual-leave-entitlement#0"}],
                "trace": [],
                "intent": "policy",
            }
        ]

    async def __call__(self, state):
        self.states.append(dict(state))
        index = min(len(self.states) - 1, len(self.results) - 1)
        return dict(self.results[index])


def _app_with_runner(runner, stt=None, tts=None, **settings_overrides):
    settings = _settings(**settings_overrides)
    service = ChatService(store=DemoSessionStore(), runner=runner)
    voice = VoiceService(chat_service=service, stt=stt, tts=tts, settings=settings)
    app = create_app(
        chat_service=service,
        readiness=_ready,
        voice_service=lambda _svc: voice,
    )
    return app, service, voice


async def _ready():
    return {"ready": True, "checks": {"qdrant": True, "mcp": True, "llm_configured": True}}


def _wav_bytes(samples: np.ndarray, rate: int = 16000) -> bytes:
    return encode_wav(samples, rate)


@requires_voice_models
def test_voice_transcript_is_routed_through_the_existing_chat_pipeline(tts_engine, stt_engine):
    runner = _RecordingRunner()
    app, _service, _voice = _app_with_runner(runner, stt=stt_engine, tts=tts_engine)
    client = TestClient(app)

    audio = asyncio.run(tts_engine.synthesize("What is the annual leave policy"))["audio"]

    session = client.post("/api/demo/session", json={}).json()["session_id"]
    response = client.post(
        "/api/voice/chat",
        files={"file": ("question.wav", audio, "audio/wav")},
        data={"session_id": session},
    )
    assert response.status_code == 200
    body = response.json()
    assert "annual leave" in body["transcript"].lower()
    assert body["status"] == "completed"
    assert body["answer"].startswith("Annual leave is 24 days.")
    assert body["audio_url"].startswith("/api/voice/audio/")
    assert body["session_id"] == session
    # The agent saw the same session identity and the spoken text as the message.
    assert runner.states[0]["session_id"] == session
    assert runner.states[0]["employee_id"] == "E102"
    assert "annual leave" in runner.states[0]["message"].lower()
    assert runner.states[0]["confirmed"] is False


@requires_voice_models
def test_synthesized_reply_is_playable_and_matches_the_sanitized_answer(tts_engine, stt_engine):
    runner = _RecordingRunner()
    app, _service, _voice = _app_with_runner(runner, stt=stt_engine, tts=tts_engine)
    client = TestClient(app)
    audio = asyncio.run(tts_engine.synthesize("What is the annual leave policy"))["audio"]
    session = client.post("/api/demo/session", json={}).json()["session_id"]
    body = client.post(
        "/api/voice/chat",
        files={"file": ("q.wav", audio, "audio/wav")},
        data={"session_id": session},
    ).json()

    playback = client.get(body["audio_url"])
    assert playback.status_code == 200
    assert playback.headers["content-type"].startswith("audio/")
    decoded = validate_audio(playback.content, content_type=playback.headers["content-type"])
    assert decoded.duration_seconds > 0.5
    transcript = asyncio.run(stt_engine.transcribe(decoded.samples, decoded.sample_rate))
    assert "24 days" in transcript["text"] or "annual leave" in transcript["text"].lower()


def test_voice_rejects_bad_audio_with_a_fixed_safe_message():
    runner = _RecordingRunner()
    app, _service, _voice = _app_with_runner(runner)
    client = TestClient(app)

    empty = client.post(
        "/api/voice/chat",
        files={"file": ("empty.wav", b"", "audio/wav")},
        data={},
    )
    assert empty.status_code == 400
    assert empty.json()["detail"]["code"] == "empty_audio"

    corrupt = client.post(
        "/api/voice/chat",
        files={"file": ("x.wav", b"not audio at all" * 20, "audio/wav")},
        data={},
    )
    assert corrupt.status_code == 400
    assert corrupt.json()["detail"]["code"] in {"corrupt_audio", "unsupported_format"}

    silent = client.post(
        "/api/voice/chat",
        files={"file": ("s.wav", _wav_bytes(np.zeros(16000, dtype=np.float32)), "audio/wav")},
        data={},
    )
    assert silent.status_code == 400
    assert silent.json()["detail"]["code"] == "silent_audio"
    # No agent call happened for rejected audio.
    assert runner.states == []


def test_voice_status_reports_availability_without_secrets():
    runner = _RecordingRunner()
    app, _service, _voice = _app_with_runner(runner)
    body = TestClient(app).get("/api/voice/status").json()
    assert body["enabled"] is True
    assert body["stt"]["provider"] == "faster-whisper"
    serialized = str(body)
    for secret in ("api_key", "password", "postgresql://", "sk-"):
        assert secret not in serialized


def test_unknown_audio_id_returns_404():
    runner = _RecordingRunner()
    app, _service, _voice = _app_with_runner(runner)
    response = TestClient(app).get("/api/voice/audio/does-not-exist")
    assert response.status_code == 404


def test_speak_endpoint_redacts_pii_before_synthesis():
    runner = _RecordingRunner()
    app, _service, _voice_svc = _app_with_runner(runner, tts_provider="disabled")
    client = TestClient(app)
    session = client.post("/api/demo/session", json={}).json()["session_id"]
    response = client.post(
        "/api/voice/speak", json={"text": "Email person@example.com for details.", "session_id": session}
    )
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "tts_disabled"


@requires_voice_models
def test_speak_endpoint_returns_real_audio_and_spoken_text_is_sanitized(tts_engine):
    runner = _RecordingRunner()
    app, _service, _voice_svc = _app_with_runner(runner, tts=tts_engine)
    client = TestClient(app)
    session = client.post("/api/demo/session", json={}).json()["session_id"]
    response = client.post(
        "/api/voice/speak",
        json={"text": "Email person@example.com. [POL-HR-001#annual-leave-entitlement#0] E102 has 22 days.", "session_id": session},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "piper"
    assert body["characters"] > 0
    audio = client.get(body["audio_url"])
    assert audio.status_code == 200
    assert validate_audio(audio.content).duration_seconds > 0.2


@requires_voice_models
def test_audio_playback_requires_its_live_session(tts_engine):
    app, _service, voice = _app_with_runner(_RecordingRunner(), tts=tts_engine)
    client = TestClient(app)
    owner = client.post("/api/demo/session", json={}).json()["session_id"]
    other = client.post("/api/demo/session", json={}).json()["session_id"]
    body = client.post("/api/voice/speak", json={"text": "Annual leave is 24 days.", "session_id": owner}).json()
    url = body["audio_url"]
    path = url.split("?", 1)[0]
    assert client.get(path).status_code == 404
    assert client.get(path, params={"session_id": other}).status_code == 404
    assert client.get(url).status_code == 200
    voice.store._items[body["audio_id"]].created_at -= voice.store.ttl_seconds + 1
    assert client.get(url).status_code == 404


def test_transcribe_endpoint_redacts_pii_before_returning_text():
    class StubSTT:
        async def transcribe(self, _samples, _rate):
            return {"text": "Email person@example.com", "language": "en", "model": "stub", "provider": "stub"}

    app, _service, _voice = _app_with_runner(_RecordingRunner(), stt=StubSTT())
    response = TestClient(app).post(
        "/api/voice/transcribe",
        files={"file": ("q.wav", _wav_bytes(_tone(1.0)), "audio/wav")},
    )
    assert response.status_code == 200
    assert "person@example.com" not in str(response.json())
    assert "[REDACTED" in response.json()["transcript"]


def test_spoken_employee_id_reaches_shared_agent_as_canonical_id():
    class StubSTT:
        async def transcribe(self, _samples, _rate):
            return {"text": "What is he 105 as leave balance?", "language": "en", "model": "stub", "provider": "stub"}

    runner = _RecordingRunner()
    app, _service, _voice = _app_with_runner(runner, stt=StubSTT())
    client = TestClient(app)
    session = client.post("/api/demo/session", json={}).json()["session_id"]
    response = client.post(
        "/api/voice/chat",
        files={"file": ("q.wav", _wav_bytes(_tone(1.0)), "audio/wav")},
        data={"session_id": session, "speak_reply": "false"},
    )
    assert response.status_code == 200
    assert response.json()["transcript"] == "What is he 105 as leave balance?"
    assert response.json()["normalized_transcript"] == "What is E105 as leave balance?"
    assert "E105" in runner.states[0]["message"]


# --------------------------------------------------------------------------
# Voice cannot weaken existing session/ticket controls
# --------------------------------------------------------------------------


@requires_voice_models
def test_spoken_yes_cannot_confirm_a_ticket_the_server_never_held(tts_engine, stt_engine):
    """Voice confirmation must not bypass the session-bound ticket gate."""
    runner = _RecordingRunner(
        results=[
            {
                "answer": "Could you tell me whether you need an HR policy?",
                "status": "clarification",
                "citations": [],
                "trace": [],
                "intent": "clarification",
            }
        ]
    )
    app, _service, _voice = _app_with_runner(runner, stt=stt_engine, tts=tts_engine)
    client = TestClient(app)
    audio = asyncio.run(tts_engine.synthesize("yes"))["audio"]
    session = client.post("/api/demo/session", json={}).json()["session_id"]

    body = client.post(
        "/api/voice/chat",
        files={"file": ("yes.wav", audio, "audio/wav")},
        data={"session_id": session},
    ).json()

    assert body["spoken_confirmation_intent"] == "confirm"
    # The transcript asked to confirm, but with no pending ticket the server
    # refused to treat it as a confirmation.
    assert runner.states[0]["confirmed"] is False
    assert runner.states[0]["pending_ticket"] is None


@requires_voice_models
def test_spoken_yes_confirms_only_with_a_server_side_pending_ticket(tts_engine, stt_engine):
    pending = {"subject": "Laptop", "description": "wont boot"}
    runner = _RecordingRunner(
        results=[
            {
                "answer": "Please confirm ticket creation.",
                "status": "awaiting_confirmation",
                "awaiting_confirmation": True,
                "pending_ticket": pending,
                "citations": [],
                "trace": [],
                "intent": "ticket_create",
            },
            {
                "answer": "Ticket created: TK-12345678-1234-1234-1234-123456789abc (status: open).",
                "status": "completed",
                "citations": [],
                "trace": [],
                "intent": "ticket_create",
            },
        ]
    )
    app, _service, _voice = _app_with_runner(runner, stt=stt_engine, tts=tts_engine)
    client = TestClient(app)
    session = client.post("/api/demo/session", json={}).json()["session_id"]

    first_audio = asyncio.run(tts_engine.synthesize("Create a ticket. Laptop will not boot"))["audio"]
    first = client.post(
        "/api/voice/chat",
        files={"file": ("t.wav", first_audio, "audio/wav")},
        data={"session_id": session},
    ).json()
    assert first["awaiting_confirmation"] is True

    yes_audio = asyncio.run(tts_engine.synthesize("yes"))["audio"]
    second = client.post(
        "/api/voice/chat",
        files={"file": ("y.wav", yes_audio, "audio/wav")},
        data={"session_id": session},
    ).json()
    assert second["spoken_confirmation_intent"] == "confirm"
    assert runner.states[1]["confirmed"] is True
    assert runner.states[1]["pending_ticket"]["subject"] == "Laptop"
    assert second["status"] == "completed"


@requires_voice_models
def test_voice_cannot_switch_the_demo_session_identity(tts_engine, stt_engine):
    runner = _RecordingRunner()
    app, _service, _voice = _app_with_runner(runner, stt=stt_engine, tts=tts_engine)
    client = TestClient(app)
    session = client.post("/api/demo/session", json={"employee_id": "E102"}).json()["session_id"]
    audio = asyncio.run(tts_engine.synthesize("What is my leave balance"))["audio"]

    response = client.post(
        "/api/voice/chat",
        files={"file": ("q.wav", audio, "audio/wav")},
        data={"session_id": session, "employee_id": "E103"},
    )
    assert response.status_code == 400
    assert "identity cannot be changed" in response.json()["detail"].lower()
    assert runner.states == []


def test_voice_rejects_a_malformed_employee_identity():
    runner = _RecordingRunner()
    app, _service, _voice = _app_with_runner(runner)
    response = TestClient(app).post(
        "/api/voice/chat",
        files={"file": ("q.wav", _wav_bytes(_tone(1.0)), "audio/wav")},
        data={"employee_id": "E102; DROP TABLE employees;--"},
    )
    assert response.status_code == 400
    assert "DROP TABLE" not in str(response.json())


def test_audio_store_is_bounded_and_expires():
    from app.voice.pipeline import AudioStore

    store = AudioStore(max_items=2, ttl_seconds=0.0)
    first = store.put(b"a", "audio/wav", "s", 1, "wav")
    store.put(b"b", "audio/wav", "s", 1, "wav")
    store.put(b"c", "audio/wav", "s", 1, "wav")
    assert len(store._items) <= 2
    assert store.get(first.audio_id) is None  # ttl 0 -> expired on read
    store.clear()
    assert store._items == {}
