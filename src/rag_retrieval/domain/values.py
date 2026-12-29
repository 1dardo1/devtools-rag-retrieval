"""The domain's value objects. It defines its own: retrieval ADR 0004."""

import re
from dataclasses import dataclass
from uuid import UUID

_SHA_256_HEX = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class DocumentId:
    """The identity ingestion gave a document."""

    value: UUID


@dataclass(frozen=True, slots=True)
class CollectionId:
    """The identity ingestion gave a collection."""

    value: UUID


@dataclass(frozen=True, slots=True)
class ContentHash:
    """The SHA-256 of a document's bytes, in lowercase hex."""

    value: str

    def __post_init__(self) -> None:
        """Refuse anything that is not a lowercase SHA-256 in hex."""
        if not _SHA_256_HEX.fullmatch(self.value):
            msg = "a content hash is 64 lowercase hex digits"
            raise ValueError(msg)


@dataclass(frozen=True, slots=True)
class DocumentMetadata:
    """What the corpus says about a document.

    `doc_type` is open text, never a closed set (contracts ADR 0007), and
    `source_url` may not be a usable URL.
    """

    source_library: str
    doc_type: str
    library_version: str | None = None
    source_url: str | None = None


@dataclass(frozen=True, slots=True)
class Embedding:
    """The vector a model gave for a text."""

    values: tuple[float, ...]

    def __post_init__(self) -> None:
        """Refuse an empty vector."""
        if not self.values:
            msg = "an embedding has at least one value"
            raise ValueError(msg)


@dataclass(frozen=True, slots=True)
class Query:
    """A question, asked of one collection."""

    question: str
    collection_id: CollectionId
