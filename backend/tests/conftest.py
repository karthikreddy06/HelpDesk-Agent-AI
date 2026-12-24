"""Phase 2 fixtures using real local Qdrant and the real MiniLM model."""
from __future__ import annotations

import pytest
from app.config import Settings
from app.rag.ingest import ingest_policies
from app.rag.qdrant import create_qdrant_client
from app.rag.retrieve import PolicyRAG


@pytest.fixture(scope="session")
def phase2_settings(tmp_path_factory):
    return Settings(
        qdrant_url="",
        qdrant_path=str(tmp_path_factory.mktemp("phase2-qdrant") / "data"),
        qdrant_collection="phase2_test_policies",
        retrieval_threshold=0.30,
    )


@pytest.fixture(scope="session")
def phase2_qdrant(phase2_settings):
    client = create_qdrant_client(phase2_settings)
    yield client
    client.close()


@pytest.fixture(scope="session")
def phase2_rag(phase2_settings, phase2_qdrant):
    ingest_policies(
        phase2_settings.policy_dir,
        client=phase2_qdrant,
        collection_name=phase2_settings.qdrant_collection,
        model_name=phase2_settings.embedding_model,
    )
    return PolicyRAG(client=phase2_qdrant, settings=phase2_settings)
