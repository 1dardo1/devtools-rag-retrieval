"""What is held, summarised by library."""

import uuid
from collections.abc import Sequence

from rag_retrieval.application.describe_corpus import DescribeCorpus, LibrarySummary
from rag_retrieval.domain.entities import IndexedDocument
from rag_retrieval.domain.values import (
    CollectionId,
    ContentHash,
    DocumentId,
    DocumentMetadata,
)

_COLLECTION = CollectionId(uuid.UUID(int=1))


def _document(library: str, version: str | None, kind: str, n: int) -> IndexedDocument:
    metadata = DocumentMetadata(library, kind, version)
    return IndexedDocument(
        DocumentId(uuid.uuid4()), _COLLECTION, ContentHash("0" * 64), metadata, n
    )


class _Corpus:
    def __init__(self, *documents: IndexedDocument) -> None:
        self.held = documents
        self.asked: list[CollectionId] = []

    def documents(self, collection_id: CollectionId) -> Sequence[IndexedDocument]:
        self.asked.append(collection_id)
        return self.held


def test_it_counts_by_library_and_version_the_commonest_type_first() -> None:
    corpus = _Corpus(
        _document("uv", None, "explanation", 4),
        _document("fastapi", "1.0", "tutorial", 10),
        _document("fastapi", "1.0", "how_to", 5),
        _document("fastapi", "1.0", "tutorial", 1),
        _document("fastapi", "2.0", "tutorial", 2),
    )

    assert DescribeCorpus(corpus).execute(_COLLECTION) == [
        LibrarySummary("fastapi", "1.0", 3, 16, (("tutorial", 2), ("how_to", 1))),
        LibrarySummary("fastapi", "2.0", 1, 2, (("tutorial", 1),)),
        LibrarySummary("uv", None, 1, 4, (("explanation", 1),)),
    ]
    assert corpus.asked == [_COLLECTION]


def test_an_empty_collection_has_no_libraries() -> None:
    assert DescribeCorpus(_Corpus()).execute(_COLLECTION) == []
