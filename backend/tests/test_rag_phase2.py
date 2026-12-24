"""Real policy parsing, MiniLM embeddings, Qdrant ingestion, and retrieval."""
from __future__ import annotations

import pytest
from app.rag.documents import chunk_document, load_policy_documents


@pytest.mark.integration
def test_policy_corpus_has_twelve_versioned_documents():
    documents = load_policy_documents("data/policies")
    assert len(documents) == 12
    assert len({document.document_id for document in documents}) == 12
    assert all(document.version for document in documents)
    assert all(document.sections for document in documents)
    assert sum(len(chunk_document(document)) for document in documents) == 60


@pytest.mark.integration
def test_ingestion_is_idempotent_and_retrieval_is_semantic(phase2_rag, phase2_qdrant, phase2_settings):
    collection = phase2_settings.qdrant_collection
    before = phase2_qdrant.count(collection_name=collection, exact=True).count
    assert before == 60

    # Re-ingestion replaces stable document points rather than duplicating them.
    from app.rag.ingest import ingest_policies

    result = ingest_policies(
        phase2_settings.policy_dir,
        client=phase2_qdrant,
        collection_name=collection,
        model_name=phase2_settings.embedding_model,
    )
    assert result["documents"] == 12
    assert result["points"] == before
    assert phase2_qdrant.count(collection_name=collection, exact=True).count == before

    chunks = phase2_rag.retrieve("How do I request work from home?")
    assert chunks
    assert chunks[0].document_id == "POL-HR-002"
    assert chunks[0].section_id == "request-process"
    assert chunks[0].citation_id.endswith("#0")
    assert phase2_rag.retrieve("What is the 2030 carbon neutral target?") == []


@pytest.mark.integration
def test_retrieval_threshold_blocks_insufficient_evidence(phase2_rag):
    assert phase2_rag.retrieve("annual leave", threshold=1.01) == []
