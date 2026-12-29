"""The domain's entities, and the value objects built on a `Chunk`."""

from dataclasses import dataclass

from rag_retrieval.domain.values import (
    CollectionId,
    ContentHash,
    DocumentId,
    DocumentMetadata,
)


@dataclass(frozen=True, slots=True)
class Chunk:
    """A piece of a document, identified by `(document_id, position)`."""

    document_id: DocumentId
    position: int
    text: str

    def __post_init__(self) -> None:
        """Refuse a position before the first."""
        if self.position < 0:
            msg = "a chunk position counts from 0"
            raise ValueError(msg)


@dataclass(frozen=True, slots=True)
class IndexedDocument:
    """A document whose chunks are searchable."""

    document_id: DocumentId
    collection_id: CollectionId
    content_hash: ContentHash
    metadata: DocumentMetadata
    chunk_count: int


@dataclass(frozen=True, slots=True)
class RetrievedChunk:
    """A chunk a search returned, with its document's metadata and its score."""

    chunk: Chunk
    metadata: DocumentMetadata
    score: float


@dataclass(frozen=True, slots=True)
class Answer:
    """An answer and the chunks it was grounded on."""

    text: str
    grounded_on: tuple[RetrievedChunk, ...]
