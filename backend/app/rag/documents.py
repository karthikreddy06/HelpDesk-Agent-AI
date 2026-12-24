"""Parse the versioned Markdown policy corpus into deterministic chunks."""
from __future__ import annotations

import re
from pathlib import Path

from app.rag.models import PolicyChunk, PolicyDocument, PolicySection

_REQUIRED_FIELDS = {"document_id", "title", "version", "owner", "effective_date"}
_SECTION_HEADING = re.compile(r"(?m)^##[ \t]+(.+?)[ \t]*$")


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or "section"


def _front_matter(text: str) -> tuple[dict[str, str], str]:
    if not text.startswith("---"):
        raise ValueError("Policy front matter is required.")
    lines = text.splitlines()
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        raise ValueError("Policy front matter is not closed.")
    metadata: dict[str, str] = {}
    for line in lines[1:end]:
        if ":" in line:
            key, value = line.split(":", 1)
            metadata[key.strip()] = value.strip().strip('"\'')
    missing = _REQUIRED_FIELDS - metadata.keys()
    if missing:
        raise ValueError(f"Policy metadata is incomplete: {', '.join(sorted(missing))}")
    return metadata, "\n".join(lines[end + 1 :])


def parse_policy(path: str | Path) -> PolicyDocument:
    path = Path(path)
    metadata, markdown = _front_matter(path.read_text(encoding="utf-8"))
    matches = list(_SECTION_HEADING.finditer(markdown))
    sections: list[PolicySection] = []
    used_ids: set[str] = set()
    if not matches:
        matches = [re.match(r"(?m)^#.*$", markdown)] if re.match(r"(?m)^#.*$", markdown) else []
    for index, match in enumerate(matches):
        if match is None:
            continue
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(markdown)
        title = match.group(1).strip() if match.lastindex else metadata["title"]
        title = re.sub(r"^#+\s*", "", title).strip() or metadata["title"]
        section_id = _slug(title)
        if section_id in used_ids:
            section_id = f"{section_id}-{index}"
        used_ids.add(section_id)
        text = " ".join(markdown[start:end].split())
        if text:
            sections.append(PolicySection(section_id=section_id, title=title, text=text))
    if not sections:
        sections = [
            PolicySection(
                section_id=_slug(metadata["title"]),
                title=metadata["title"],
                text=" ".join(markdown.split()),
            )
        ]
    return PolicyDocument(
        document_id=metadata["document_id"],
        title=metadata["title"],
        version=metadata["version"],
        owner=metadata["owner"],
        effective_date=metadata["effective_date"],
        source_file=path.name,
        sections=tuple(sections),
    )


def load_policy_documents(policy_dir: str | Path) -> list[PolicyDocument]:
    paths = sorted(Path(policy_dir).glob("*.md"))
    if not paths:
        raise ValueError("No policy Markdown files were found.")
    documents = [parse_policy(path) for path in paths]
    ids = [document.document_id for document in documents]
    if len(ids) != len(set(ids)):
        raise ValueError("Policy document IDs must be unique.")
    return documents


def chunk_document(
    document: PolicyDocument, *, max_chars: int = 1200, overlap: int = 150
) -> list[PolicyChunk]:
    if max_chars <= overlap or overlap < 0:
        raise ValueError("Chunk overlap must be smaller than the chunk size.")
    chunks: list[PolicyChunk] = []
    for section in document.sections:
        text = section.text
        start = 0
        chunk_index = 0
        while start < len(text):
            end = min(start + max_chars, len(text))
            piece = text[start:end].strip()
            if piece:
                chunks.append(
                    PolicyChunk(
                        document_id=document.document_id,
                        document_version=document.version,
                        source_file=document.source_file,
                        section_id=section.section_id,
                        section_title=section.title,
                        chunk_index=chunk_index,
                        text=piece,
                        owner=document.owner,
                        effective_date=document.effective_date,
                    )
                )
                chunk_index += 1
            if end >= len(text):
                break
            start = end - overlap
    return chunks
