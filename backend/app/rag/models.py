"""Typed policy-document and retrieval contracts."""
from __future__ import annotations

import re
from dataclasses import dataclass

from pydantic import BaseModel, Field

_POLICY_DOCUMENT_ID = re.compile(r"^POL-(?:HR|IT)-[0-9]{3}$")
_POLICY_VERSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,49}$")
_POLICY_SOURCE_FILE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,198}\.md$")
_POLICY_SECTION_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")
_POLICY_CITATION_ID = re.compile(r"^[A-Z0-9-]+#[a-z0-9-]+#\d+$")
POLICY_CHUNK_FIELDS = (
    "document_id",
    "document_version",
    "source_file",
    "section_id",
    "section_title",
    "chunk_index",
    "text",
    "owner",
    "effective_date",
    "score",
)


@dataclass(frozen=True)
class PolicySection:
    section_id: str
    title: str
    text: str


@dataclass(frozen=True)
class PolicyDocument:
    document_id: str
    title: str
    version: str
    owner: str
    effective_date: str
    source_file: str
    sections: tuple[PolicySection, ...]


class PolicyChunk(BaseModel):
    document_id: str
    document_version: str
    source_file: str
    section_id: str
    section_title: str
    chunk_index: int = Field(ge=0)
    text: str
    owner: str
    effective_date: str
    score: float | None = None

    @property
    def citation_id(self) -> str:
        return f"{self.document_id}#{self.section_id}#{self.chunk_index}"


def is_valid_policy_chunk(chunk: PolicyChunk) -> bool:
    """Reject malformed or out-of-domain retrieval metadata before citation use."""
    return bool(
        _POLICY_DOCUMENT_ID.fullmatch(chunk.document_id)
        and _POLICY_VERSION.fullmatch(chunk.document_version)
        and _POLICY_SOURCE_FILE.fullmatch(chunk.source_file)
        and _POLICY_SECTION_ID.fullmatch(chunk.section_id)
        and _POLICY_CITATION_ID.fullmatch(chunk.citation_id)
        and chunk.section_title.strip()
        and chunk.text.strip()
        and chunk.owner.strip()
        and isinstance(chunk.chunk_index, int)
        and chunk.chunk_index >= 0
    )


class Citation(BaseModel):
    document_id: str
    document_version: str
    section_id: str
    section_title: str
    chunk_index: int
    citation_id: str
    score: float | None = None

    @classmethod
    def from_chunk(cls, chunk: PolicyChunk) -> Citation:
        return cls(
            document_id=chunk.document_id,
            document_version=chunk.document_version,
            section_id=chunk.section_id,
            section_title=chunk.section_title,
            chunk_index=chunk.chunk_index,
            citation_id=chunk.citation_id,
            score=chunk.score,
        )
