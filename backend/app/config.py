"""Central configuration for HelpDesk-Agent-AI.

Secrets come from environment variables or ``.env``. The configuration object
is never included in API responses or traces. Phase 1 database/MCP settings are
preserved; Phase 2 adds local/remote Qdrant, embeddings, LLM, and API settings.
"""
from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: str = "development"
    auth_mode: str = "demo"
    log_level: str = "INFO"

    # Phase 1: least-privilege database and server-bound demo identity.
    postgres_dsn: str = "postgresql://helpdesk_app@localhost:5432/helpdesk"
    demo_employee_id: str = "E102"
    # Comma-separated synthetic identities allowed by the demo session API.
    # This is not authentication and must not be exposed as production auth.
    demo_allowed_employee_ids: str = "E102"

    # MCP server transport and optional remote endpoint.
    mcp_transport: str = "stdio"
    mcp_host: str = "0.0.0.0"
    mcp_port: int = 8001
    mcp_url: str = "http://localhost:8001/sse"
    mcp_timeout: float = 20.0

    # Phase 2: Qdrant remote Docker mode or local on-disk mode.
    qdrant_url: str = ""
    qdrant_path: str = str(_PROJECT_ROOT / "qdrant_storage" / "policies")
    qdrant_collection: str = "northwind_policies"
    qdrant_timeout: float = 5.0
    policy_dir: str = str(_PROJECT_ROOT / "data" / "policies")
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    retrieval_top_k: int = 5
    retrieval_threshold: float = 0.30
    # Confidence bar for the *deterministic extractive fallback only* (MR5).
    # Measured on this corpus with MiniLM-L6-v2: clearly relevant questions
    # score 0.48-0.74 on their best chunk, off-corpus questions score 0.33-0.41.
    # Retrieval itself stays at the looser `retrieval_threshold` because weak
    # matches can still be correct ("How long do I keep emails?" scores 0.34 on
    # the right chunk); only the fallback that quotes policy text as the answer
    # demands this higher bar, so an unanswerable question is refused instead of
    # being answered from unrelated chunks.
    fallback_min_score: float = 0.50
    fallback_score_margin: float = 0.10

    # Phase 2: real LLM providers. No API key is required to develop/test the
    # non-inference paths; inference fails explicitly when no provider works.
    llm_provider: str = "groq"  # groq | ollama | auto
    llm_fallback_enabled: bool = True
    groq_api_key: str = ""
    groq_model: str = "llama-3.1-8b-instant"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:3b"
    llm_timeout: float = 20.0

    # Phase 4: real two-way voice. Models live outside the repository so weights
    # are never committed; both paths load lazily and can run sequentially to fit
    # small CPU-only machines.
    voice_enabled: bool = True
    voice_max_concurrency: int = 1
    voice_sequential_models: bool = True
    voice_max_bytes: int = 5_000_000
    voice_max_seconds: float = 60.0
    voice_min_seconds: float = 0.3
    voice_silence_rms: float = 0.005
    voice_reply_format: str = "wav"  # wav | opus
    stt_model: str = "base.en"
    stt_device: str = "cpu"
    stt_compute_type: str = "int8"
    stt_language: str = "en"
    stt_beam_size: int = 1
    stt_initial_prompt: str = ""
    stt_vad_filter: bool = True
    stt_cpu_threads: int = 2
    stt_timeout: float = 60.0
    stt_allow_download: bool = True
    stt_model_dir: str = str(Path.home() / ".cache" / "helpdesk-models" / "whisper")
    tts_provider: str = "piper"  # piper | edge | disabled
    tts_voice_path: str = str(
        Path.home() / ".cache" / "helpdesk-models" / "piper" / "en_US-lessac-medium.onnx"
    )
    tts_length_scale: float = 1.0
    tts_timeout: float = 30.0
    tts_max_chars: int = 600
    # edge-tts is a network service and stays off unless explicitly enabled.
    tts_edge_enabled: bool = False
    tts_edge_voice: str = "en-US-AriaNeural"

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() in ("production", "prod", "true")

    @property
    def allowed_demo_employees(self) -> tuple[str, ...]:
        return tuple(
            item.strip().upper()
            for item in self.demo_allowed_employee_ids.split(",")
            if item.strip()
        )

    @property
    def qdrant_remote(self) -> bool:
        return bool(self.qdrant_url.strip())


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def reset_settings() -> None:
    """Test helper: force re-read of environment on next get_settings()."""
    global _settings
    _settings = None
