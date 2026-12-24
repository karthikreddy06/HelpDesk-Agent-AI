"""Idempotent policy ingestion into a real Qdrant collection."""
from __future__ import annotations

import uuid
from pathlib import Path

from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    FilterSelector,
    MatchValue,
    PointStruct,
    VectorParams,
)

from app.config import get_settings
from app.rag.documents import chunk_document, load_policy_documents
from app.rag.embeddings import encode_texts
from app.rag.qdrant import create_qdrant_client

_NAMESPACE = uuid.UUID("6f3f0d2f-6f3f-4f6f-9f6f-6f3f0d2f6f3f")


def _point_id(document_id: str, version: str, section_id: str, chunk_index: int) -> str:
    key = f"{document_id}|{version}|{section_id}|{chunk_index}"
    return str(uuid.uuid5(_NAMESPACE, key))


def ingest_policies(
    policy_dir: str | Path | None = None,
    *,
    client=None,
    collection_name: str | None = None,
    model_name: str | None = None,
) -> dict:
    """Replace each document's points deterministically and return real counts.

    Re-running ingestion updates the same stable IDs and removes stale chunks
    for that document. It never requires a running Docker daemon in local mode.
    """
    settings = get_settings()
    policy_dir = policy_dir or settings.policy_dir
    collection_name = collection_name or settings.qdrant_collection
    client = client or create_qdrant_client(settings)
    documents = load_policy_documents(policy_dir)
    chunks = [chunk for document in documents for chunk in chunk_document(document)]
    if not chunks:
        raise ValueError("The policy corpus produced no chunks.")
    vectors = encode_texts([chunk.text for chunk in chunks], model_name)
    if len(vectors[0]) != 384:
        raise ValueError("all-MiniLM-L6-v2 must produce 384-dimensional vectors.")
    if not client.collection_exists(collection_name):
        client.create_collection(
            collection_name=collection_name,
            vectors_config=VectorParams(size=384, distance=Distance.COSINE),
        )
    for document in documents:
        # Replace one document at a time, removing stale sections/chunks while
        # leaving other documents untouched.
        client.delete(
            collection_name=collection_name,
            points_selector=FilterSelector(
                filter=Filter(
                    must=[
                        FieldCondition(
                            key="document_id",
                            match=MatchValue(value=document.document_id),
                        )
                    ]
                )
            ),
        )
    points = []
    for chunk, vector in zip(chunks, vectors, strict=True):
        points.append(
            PointStruct(
                id=_point_id(
                    chunk.document_id,
                    chunk.document_version,
                    chunk.section_id,
                    chunk.chunk_index,
                ),
                vector=vector,
                payload=chunk.model_dump(exclude={"score"}),
            )
        )
    client.upsert(collection_name=collection_name, points=points, wait=True)
    count = client.count(collection_name=collection_name, exact=True).count
    return {
        "collection": collection_name,
        "documents": len(documents),
        "chunks": len(chunks),
        "points": count,
        "model": model_name or settings.embedding_model,
        "mode": "docker" if settings.qdrant_remote else "local",
    }
