"""Profile two genuine authenticated voice exchanges without recording secrets."""
from __future__ import annotations

import asyncio
import atexit
import os
import shutil
import tempfile
import time
from pathlib import Path

from app.agent.graph import build_graph
from app.api import ChatService
from app.config import get_settings, reset_settings
from app.voice import pipeline


async def main() -> None:
    settings = get_settings()
    if settings.auth_mode != "employee":
        raise SystemExit("Set AUTH_MODE=employee before profiling.")
    # Embedded Qdrant permits one process per path. Profile a temporary copy
    # while the live API keeps serving the original policy index.
    copied = Path(tempfile.mkdtemp(prefix="helpdesk-voice-qdrant-")) / "policies"
    shutil.copytree(settings.qdrant_path, copied, ignore=shutil.ignore_patterns(".lock"))
    atexit.register(shutil.rmtree, copied.parent, ignore_errors=True)
    os.environ["QDRANT_PATH"] = str(copied)
    reset_settings()
    settings = get_settings()
    service = ChatService()
    graph = build_graph()
    service._graph = graph
    voice = pipeline.VoiceService(chat_service=service)
    measurements: dict[str, float] = {}

    def wrap_sync(obj, name: str, label: str) -> None:
        original = getattr(obj, name)

        def measured(*args, **kwargs):
            started = time.perf_counter()
            try:
                return original(*args, **kwargs)
            finally:
                measurements[label] = measurements.get(label, 0) + time.perf_counter() - started

        setattr(obj, name, measured)

    def wrap_async(obj, name: str, label: str) -> None:
        original = getattr(obj, name)

        async def measured(*args, **kwargs):
            started = time.perf_counter()
            try:
                return await original(*args, **kwargs)
            finally:
                measurements[label] = measurements.get(label, 0) + time.perf_counter() - started

        setattr(obj, name, measured)

    wrap_sync(pipeline, "validate_audio", "decode")
    wrap_async(voice.stt, "transcribe", "stt")
    wrap_sync(graph.rag, "retrieve", "retrieval")
    wrap_sync(graph.llm, "grounded_answer", "llm")
    wrap_async(graph.mcp_client, "call_tools", "mcp")
    wrap_async(voice.tts, "synthesize", "tts")
    fixture = Path("docs/voice/01_policy_question_question.wav").read_bytes()
    rows = []
    for label in ("first", "warm"):
        measurements.clear()
        started = time.perf_counter()
        reply = await voice.chat(data=fixture, content_type="audio/wav", session_id=None,
                                 employee_id=None, authenticated_employee_id="E102")
        total = time.perf_counter() - started
        providers = [item.get("provider") for item in reply.get("trace", []) if item.get("provider")]
        rows.append((label, reply.get("status"), providers[-1] if providers else "none",
                     len(reply.get("citations", [])), bool(reply.get("audio_id")),
                     dict(measurements), total))
    lines = ["# Authenticated voice release profile", "",
             "Real archived policy WAV; E102 authenticated identity; shared ChatService/LangGraph; real Whisper, RAG, LLM, and Piper.",
             f"Configuration: primary `{settings.llm_provider}` / `{settings.groq_model}`, fallback `{settings.ollama_model}`, timeout {settings.llm_timeout}s.", "",
             "| Request | Status | Actual answer provider | Citations | Audio | Decode | STT | Retrieval | MCP | LLM | TTS | Other | Total |",
             "|---|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for label, status, provider, citations, audio, stages, total in rows:
        other = max(0, total - sum(stages.values()))
        values = [stages.get(key, 0) for key in ("decode", "stt", "retrieval", "mcp", "llm", "tts")]
        lines.append(f"| {label} | {status} | {provider} | {citations} | {audio} | " +
                     " | ".join(f"{value:.3f}" for value in values) + f" | {other:.3f} | {total:.3f} |")
    Path("docs/VOICE_RELEASE_PROFILE.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    for label, status, provider, citations, audio, stages, total in rows:
        print(label, status, provider, citations, audio, round(total, 3),
              {key: round(value, 3) for key, value in stages.items()})


if __name__ == "__main__":
    asyncio.run(main())
