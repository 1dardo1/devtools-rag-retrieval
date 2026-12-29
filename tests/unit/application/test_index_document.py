"""`IndexDocument` against in-memory ports: every way it can end."""

import hashlib
import uuid

import pytest
from fakes import (
    InMemoryContentSource,
    InMemoryVectorStore,
    LengthEmbeddings,
    ParagraphChunker,
)

from rag_retrieval.application.index_document import IndexDocument, IndexOutcome
from rag_retrieval.domain.entities import Chunk, IndexedDocument
from rag_retrieval.domain.values import (
    CollectionId,
    ContentHash,
    DocumentId,
    DocumentMetadata,
    Embedding,
)

_DOCUMENT = DocumentId(uuid.UUID(int=1))
_COLLECTION = CollectionId(uuid.UUID(int=2))
_METADATA = DocumentMetadata(source_library="fastapi", doc_type="guide")
_CONTENT = b"first\n\nsecond one"


def _hash_of(content: bytes) -> ContentHash:
    return ContentHash(hashlib.sha256(content).hexdigest())


class _Service:
    def __init__(self, content: bytes | None = _CONTENT) -> None:
        self.source = InMemoryContentSource()
        if content is not None:
            self.source.contents[_DOCUMENT] = content
        self.store = InMemoryVectorStore()
        self._use_case = IndexDocument(
            self.source, ParagraphChunker(), LengthEmbeddings(), self.store
        )

    def index(self, content_hash: ContentHash | None = None) -> IndexOutcome:
        return self._use_case.execute(
            _DOCUMENT,
            _COLLECTION,
            content_hash or _hash_of(_CONTENT),
            _METADATA,
        )


def test_a_document_is_stored_as_numbered_chunks_with_their_embeddings() -> None:
    service = _Service()

    outcome = service.index()

    assert outcome is IndexOutcome.INDEXED
    assert service.store.documents[_DOCUMENT] == IndexedDocument(
        _DOCUMENT, _COLLECTION, _hash_of(_CONTENT), _METADATA, chunk_count=2
    )
    assert service.store.entries[_DOCUMENT] == [
        (Chunk(_DOCUMENT, 0, "first"), Embedding((5.0,))),
        (Chunk(_DOCUMENT, 1, "second one"), Embedding((10.0,))),
    ]


def test_an_already_indexed_document_is_not_fetched_again() -> None:
    service = _Service()
    service.index()

    outcome = service.index()

    assert outcome is IndexOutcome.ALREADY_INDEXED
    assert service.source.fetched == [_DOCUMENT]


def test_a_document_ingestion_does_not_have_is_reported() -> None:
    service = _Service(content=None)

    assert service.index() is IndexOutcome.CONTENT_NOT_FOUND
    assert not service.store.documents


def test_bytes_that_do_not_match_the_hash_are_not_indexed() -> None:
    service = _Service()

    outcome = service.index(content_hash=_hash_of(b"something else"))

    assert outcome is IndexOutcome.HASH_MISMATCH
    assert not service.store.documents


def test_bytes_that_are_not_utf_8_are_not_indexed() -> None:
    content = b"\xff\xfe"
    service = _Service(content)

    assert service.index(_hash_of(content)) is IndexOutcome.NOT_TEXT
    assert not service.store.documents


def test_a_document_with_nothing_to_split_is_not_stored() -> None:
    content = b" \n\n "
    service = _Service(content)

    assert service.index(_hash_of(content)) is IndexOutcome.EMPTY
    assert not service.store.documents


def test_a_temporary_failure_raises_and_stores_nothing() -> None:
    service = _Service()
    service.source.failure = TimeoutError("ingestion is asleep")

    with pytest.raises(TimeoutError):
        service.index()

    assert not service.store.documents
