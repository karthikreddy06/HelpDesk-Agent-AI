"""LLM router tests: explicit mocks are distinct from opt-in real inference."""
from __future__ import annotations

import os

import pytest
from app.agent.llm import GroundedAnswer, LLMRouter, LLMUnavailableError
from app.config import Settings


class _FakeRunnable:
    def __init__(self, result):
        self.result = result

    def invoke(self, messages):
        assert messages
        return self.result


class _FakeModel:
    def __init__(self, result):
        self.result = result

    def with_structured_output(self, schema):
        assert schema is GroundedAnswer
        return _FakeRunnable(self.result)


@pytest.mark.mocked_llm
def test_structured_output_contract_with_explicit_fake_provider():
    expected = GroundedAnswer(answer="24 days", citations=["POL-HR-001#annual#0"])
    settings = Settings(
        llm_provider="groq",
        groq_api_key="test-only",
        llm_fallback_enabled=False,
    )
    router = LLMRouter(settings, provider_factories={"groq": lambda: _FakeModel(expected)})
    result, provider = router.structured(GroundedAnswer, "system", "question")
    assert result == expected
    assert provider == "groq"


@pytest.mark.mocked_llm
def test_groq_failure_falls_back_to_real_provider_interface():
    expected = GroundedAnswer(answer="fallback", citations=[])

    def fail_groq():
        raise RuntimeError("do not expose this")

    settings = Settings(
        llm_provider="groq",
        groq_api_key="test-only",
        llm_fallback_enabled=True,
    )
    router = LLMRouter(
        settings,
        provider_factories={"groq": fail_groq, "ollama": lambda: _FakeModel(expected)},
    )
    result, provider = router.structured(GroundedAnswer, "system", "question")
    assert result.answer == "fallback"
    assert provider == "ollama"


@pytest.mark.mocked_llm
def test_missing_provider_fails_loudly_without_mock_inference():
    settings = Settings(
        llm_provider="groq",
        groq_api_key="",
        llm_fallback_enabled=False,
    )
    router = LLMRouter(settings)
    with pytest.raises(LLMUnavailableError):
        router.structured(GroundedAnswer, "system", "question")


@pytest.mark.real_inference
@pytest.mark.skipif(
    os.getenv("RUN_REAL_INFERENCE") != "1",
    reason="Opt-in real Groq/Ollama inference; no mock is substituted.",
)
def test_real_provider_structured_inference():
    # This test is intentionally opt-in. It uses actual retrieved policy text,
    # not a fake citation or a mocked model response.
    from app.rag.models import PolicyChunk

    chunk = PolicyChunk(
        document_id="POL-HR-001",
        document_version="1.0",
        source_file="POL-HR-001_annual_leave.md",
        section_id="annual-leave-entitlement",
        section_title="Annual leave entitlement",
        chunk_index=0,
        text="Northwind Labs provides 24 days of annual leave per calendar year.",
        owner="HR Operations",
        effective_date="2026-01-01",
        score=0.9,
        citation_id="POL-HR-001#annual-leave-entitlement#0",
    )
    evidence = {
        **chunk.model_dump(),
        "citation_id": "POL-HR-001#annual-leave-entitlement#0",
    }
    result, provider = LLMRouter().grounded_answer(
        "How many annual leave days are provided?", [evidence]
    )
    assert provider in {"groq", "ollama"}
    assert result.answer
