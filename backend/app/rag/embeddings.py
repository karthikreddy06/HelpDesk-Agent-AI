"""Lazy CPU embedding-model loading shared by ingestion and retrieval."""
from __future__ import annotations

import logging
import threading

from app.config import get_settings

logger = logging.getLogger("helpdesk.rag")
_lock = threading.Lock()
_model = None
_model_name: str | None = None


def get_embedder(model_name: str | None = None):
    """Return the real all-MiniLM-L6-v2 SentenceTransformer, loaded once."""
    global _model, _model_name
    name = model_name or get_settings().embedding_model
    with _lock:
        if _model is None or _model_name != name:
            try:
                from sentence_transformers import SentenceTransformer

                _model = SentenceTransformer(name, device="cpu")
                _model_name = name
            except Exception:
                # Model paths and hub responses can contain implementation details.
                logger.error("Embedding model could not be loaded")
                _model = None
                _model_name = None
                raise RuntimeError("The embedding model could not be loaded.") from None
        return _model


def encode_texts(texts: list[str], model_name: str | None = None) -> list[list[float]]:
    if not texts:
        return []
    model = get_embedder(model_name)
    try:
        vectors = model.encode(
            texts,
            normalize_embeddings=True,
            show_progress_bar=False,
            convert_to_numpy=True,
        )
        return [vector.tolist() for vector in vectors]
    except Exception:
        logger.error("Embedding generation failed")
        raise RuntimeError("Text embedding failed.") from None


def reset_embedder() -> None:
    """Release the embedding model and return its memory to the OS.

    The real MiniLM model plus torch holds several hundred MB. On small CPU
    machines the voice pipeline loads speech models after retrieval, so the
    embedder can be released explicitly between stages; it is reloaded lazily on
    the next encode call.
    """
    global _model, _model_name
    with _lock:
        _model = None
        _model_name = None
    from app.voice.memory import release_memory

    release_memory()
