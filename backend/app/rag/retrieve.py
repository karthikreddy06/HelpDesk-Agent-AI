"""Semantic policy retrieval with configurable similarity thresholds."""
from __future__ import annotations

import threading

from app.config import get_settings
from app.rag.citations import citations_from_chunks
from app.rag.embeddings import encode_texts
from app.rag.models import PolicyChunk, is_valid_policy_chunk
from app.rag.qdrant import create_qdrant_client

_rag_lock = threading.Lock()
_default_rag = None


class PolicyRAG:
    def __init__(self, *, client=None, settings=None):
        self.settings = settings or get_settings()
        self.client = client or create_qdrant_client(self.settings)

    def retrieve(
        self,
        query: str,
        *,
        top_k: int | None = None,
        threshold: float | None = None,
    ) -> list[PolicyChunk]:
        if not query.strip():
            return []
        collection = self.settings.qdrant_collection
        if not self.client.collection_exists(collection):
            return []
        vector = encode_texts([query], self.settings.embedding_model)[0]
        response = self.client.query_points(
            collection_name=collection,
            query=vector,
            limit=top_k or self.settings.retrieval_top_k,
            with_payload=True,
        )
        threshold = self.settings.retrieval_threshold if threshold is None else threshold
        chunks: list[PolicyChunk] = []
        for point in response.points:
            score = float(point.score or 0.0)
            if score < threshold:
                continue
            payload = point.payload or {}
            try:
                chunk = PolicyChunk(**payload, score=score)
            except Exception:
                # A malformed vector payload is not evidence and must not reach
                # the answer or citation validator.
                continue
            if not is_valid_policy_chunk(chunk):
                # Reject out-of-domain or tampered metadata (document ID, version,
                # source file, section ID) at the retrieval boundary so it can
                # never be presented as validated policy evidence.
                continue
            chunks.append(chunk)
        return chunks

    def citation_objects(self, query: str) -> list:
        return citations_from_chunks(self.retrieve(query))

    def is_ready(self) -> bool:
        try:
            return self.client.collection_exists(self.settings.qdrant_collection)
        except Exception:
            return False


def get_default_rag() -> PolicyRAG:
    global _default_rag
    with _rag_lock:
        if _default_rag is None:
            _default_rag = PolicyRAG()
        return _default_rag


def reset_default_rag() -> None:
    global _default_rag
    with _rag_lock:
        if _default_rag is not None:
            try:
                _default_rag.client.close()
            except Exception:
                pass
        _default_rag = None
