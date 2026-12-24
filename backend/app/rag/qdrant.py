"""Qdrant client construction for Docker HTTP and local on-disk modes."""
from __future__ import annotations

from pathlib import Path

from qdrant_client import QdrantClient

from app.config import Settings, get_settings


def create_qdrant_client(settings: Settings | None = None) -> QdrantClient:
    settings = settings or get_settings()
    if settings.qdrant_remote:
        return QdrantClient(
            url=settings.qdrant_url,
            timeout=settings.qdrant_timeout,
            prefer_grpc=False,
        )
    path = Path(settings.qdrant_path)
    path.mkdir(parents=True, exist_ok=True)
    # Local mode is a real embedded Qdrant engine, not an in-memory fake.
    return QdrantClient(path=str(path), prefer_grpc=False)
