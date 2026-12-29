"""The Phase 8 domain types and the rules they refuse to break."""

import uuid

import pytest

from rag_retrieval.domain.entities import (
    Answer,
    Chunk,
    IndexedDocument,
    RetrievedChunk,
)
from rag_retrieval.domain.values import (
    CollectionId,
    ContentHash,
    DocumentId,
    DocumentMetadata,
    Embedding,
    Query,
)

_DOCUMENT = DocumentId(uuid.UUID(int=1))
_COLLECTION = CollectionId(uuid.UUID(int=2))
_METADATA = DocumentMetadata(source_library="fastapi", doc_type="guide")


def test_a_content_hash_is_64_lowercase_hex_digits() -> None:
    assert ContentHash("0123456789abcdef" * 4).value.startswith("0123")


@pytest.mark.parametrize(
    "text", ["a" * 63, "a" * 65, "A" * 64, "g" * 64, "a" * 64 + "\n"]
)
def test_anything_else_is_not_a_content_hash(text: str) -> None:
    with pytest.raises(ValueError, match="64 lowercase hex"):
        ContentHash(text)


def test_an_embedding_keeps_its_values() -> None:
    assert Embedding((0.1, 0.2)).values == (0.1, 0.2)


def test_an_embedding_is_never_empty() -> None:
    with pytest.raises(ValueError, match="at least one"):
        Embedding(())


def test_the_version_and_url_of_a_document_are_optional() -> None:
    assert (_METADATA.library_version, _METADATA.source_url) == (None, None)


def test_a_chunk_position_counts_from_zero() -> None:
    assert Chunk(_DOCUMENT, position=0, text="first").position == 0
    with pytest.raises(ValueError, match="from 0"):
        Chunk(_DOCUMENT, position=-1, text="before the first")


def test_an_answer_carries_the_chunks_it_was_grounded_on() -> None:
    retrieved = RetrievedChunk(Chunk(_DOCUMENT, 0, "text"), _METADATA, score=0.5)

    assert Answer("because", (retrieved,)).grounded_on == (retrieved,)


def test_a_query_names_its_question_and_its_one_collection() -> None:
    query = Query("how?", _COLLECTION)

    assert (query.question, query.collection_id) == ("how?", _COLLECTION)


def test_an_indexed_document_records_how_many_chunks_it_has() -> None:
    digest = ContentHash("a" * 64)
    document = IndexedDocument(_DOCUMENT, _COLLECTION, digest, _METADATA, chunk_count=3)

    assert document.chunk_count == 3
