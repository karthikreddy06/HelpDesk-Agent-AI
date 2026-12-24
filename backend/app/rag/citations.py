"""Section-level citation creation and strict validation."""
from __future__ import annotations

import re
from collections.abc import Iterable

from app.rag.models import Citation, PolicyChunk, is_valid_policy_chunk

_CITATION_TOKEN = r"[A-Z0-9-]+#[a-z0-9-]+#\d+"
_CITATION_RE = re.compile(rf"\[({_CITATION_TOKEN})\]")
_CITATION_TOKEN_RE = re.compile(rf"(?<![A-Za-z0-9_-]){_CITATION_TOKEN}(?![A-Za-z0-9_-])")
_BRACKETED = re.compile(r"\[([^\]\n]{1,200})\]")


class CitationValidationError(ValueError):
    """Raised when an answer cites a chunk that was not retrieved."""


def citation_id(chunk: PolicyChunk) -> str:
    return chunk.citation_id


def citations_from_chunks(chunks: Iterable[PolicyChunk]) -> list[Citation]:
    return [Citation.from_chunk(chunk) for chunk in chunks]


def _chunk_map(chunks: Iterable[PolicyChunk]) -> dict[str, PolicyChunk]:
    allowed: dict[str, PolicyChunk] = {}
    for chunk in chunks:
        if not isinstance(chunk, PolicyChunk) or not is_valid_policy_chunk(chunk):
            raise CitationValidationError("Retrieved evidence metadata is invalid.")
        if chunk.citation_id in allowed:
            raise CitationValidationError("Retrieved citation IDs are ambiguous.")
        allowed[chunk.citation_id] = chunk
    return allowed


def validate_citations(
    raw_citations: Iterable[str] | str | None, chunks: Iterable[PolicyChunk]
) -> list[Citation]:
    """Accept only exact citations belonging to the retrieved chunk set."""
    allowed = _chunk_map(chunks)
    if raw_citations is None:
        values: list[str] = []
    elif isinstance(raw_citations, str):
        # Accept a single bracketed/unbracketed ID at this low-level boundary;
        # answer-level validation separately enforces bracket formatting.
        values = _CITATION_TOKEN_RE.findall(raw_citations)
        residue = _CITATION_TOKEN_RE.sub("", raw_citations)
        if "#" in residue and not values:
            raise CitationValidationError("Malformed policy citation.")
    else:
        try:
            values = list(raw_citations)
        except TypeError:
            raise CitationValidationError("Invalid citation collection.") from None
    if not values:
        raise CitationValidationError("No validated policy citation was provided.")
    citations: list[Citation] = []
    seen: set[str] = set()
    for value in values:
        if not isinstance(value, str):
            raise CitationValidationError("A citation is not a string.")
        citation_key = value.strip()
        if citation_key.startswith("[") and citation_key.endswith("]"):
            citation_key = citation_key[1:-1].strip()
        if not re.fullmatch(_CITATION_TOKEN, citation_key):
            raise CitationValidationError("Malformed policy citation.")
        if citation_key not in allowed or citation_key in seen:
            raise CitationValidationError("A citation does not match retrieved evidence.")
        seen.add(citation_key)
        citations.append(Citation.from_chunk(allowed[citation_key]))
    return citations


def validate_answer_citations(answer: str, chunks: Iterable[PolicyChunk]) -> list[Citation]:
    """Validate every citation-like token embedded in an LLM answer.

    Malformed bracketed citations, unbracketed IDs, and citations outside the
    retrieved set are rejected instead of being silently ignored.
    """
    if not isinstance(answer, str):
        raise CitationValidationError("Answer is not text.")
    allowed = _chunk_map(chunks)
    references: list[str] = []
    masked = answer
    for match in _BRACKETED.finditer(answer):
        content = match.group(1).strip()
        if "#" not in content:
            continue
        if not re.fullmatch(_CITATION_TOKEN, content) or content not in allowed:
            raise CitationValidationError("Answer contains an invalid citation.")
        references.append(content)
        masked = masked[: match.start()] + " " * (match.end() - match.start()) + masked[match.end() :]
    # A citation ID without its closing bracket is still citation-like text and
    # must not bypass the validator.
    if _CITATION_TOKEN_RE.search(masked):
        raise CitationValidationError("Answer contains an unbracketed citation.")
    # Reuse the exact allowlist check while deduplicating repeated references.
    unique = list(dict.fromkeys(references))
    return validate_citations(unique, list(allowed.values())) if unique else []


def format_citation(citation: Citation) -> str:
    return f"[{citation.citation_id}]"
