"""`GET /corpus`, with the store in memory. ADR 0014."""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from fakes import InMemoryVectorStore, LengthEmbeddings, RecordingLLM
from fastapi.testclient import TestClient

from rag_retrieval.api.app import create_app
from rag_retrieval.application.answer_query import AnswerQuery
from rag_retrieval.application.describe_corpus import DescribeCorpus
from rag_retrieval.domain.entities import IndexedDocument
from rag_retrieval.domain.errors import AnswerUnavailable, UnavailableReason
from rag_retrieval.domain.values import (
    CollectionId,
    ContentHash,
    DocumentId,
    DocumentMetadata,
)

_COLLECTION = CollectionId(uuid.UUID(int=1))


class _Corpus:
    def __init__(self) -> None:
        self.reads = 0
        self.away = False

    def documents(self, collection_id: CollectionId) -> Sequence[IndexedDocument]:
        self.reads += 1
        if self.away:
            raise AnswerUnavailable(UnavailableReason.TEMPORARILY_UNAVAILABLE)
        metadata = DocumentMetadata("uv", "explanation", "0.14.0")
        document_id = DocumentId(uuid.UUID(int=2))
        content_hash = ContentHash("0" * 64)
        return [IndexedDocument(document_id, collection_id, content_hash, metadata, 7)]


class _Service:
    def __init__(self) -> None:
        self.now = datetime(2027, 1, 1, tzinfo=UTC)
        self.corpus = _Corpus()
        answer_query = AnswerQuery(
            LengthEmbeddings(), InMemoryVectorStore(), RecordingLLM(), 5
        )
        app = create_app(
            answer_query,
            _COLLECTION,
            lambda: self.now,
            api_key="a-key",
            describe_corpus=DescribeCorpus(self.corpus),
        )
        self.client = TestClient(app)


def test_what_is_held_is_told_without_a_key() -> None:
    response = _Service().client.get("/corpus")

    assert response.status_code == 200
    assert response.json() == {
        "documents": 1,
        "passages": 7,
        "libraries": [
            {
                "source_library": "uv",
                "library_version": "0.14.0",
                "documents": 1,
                "passages": 7,
                "doc_types": [{"doc_type": "explanation", "documents": 1}],
            }
        ],
    }


def test_the_store_is_read_once_in_ten_minutes() -> None:
    service = _Service()
    for _ in range(3):
        service.client.get("/corpus")
    assert service.corpus.reads == 1

    service.now += timedelta(minutes=10)
    service.client.get("/corpus")
    assert service.corpus.reads == 2


def test_a_failure_is_told_and_tried_again_after_half_a_minute() -> None:
    service = _Service()
    service.corpus.away = True
    for _ in range(2):
        response = service.client.get("/corpus")
        assert response.status_code == 503
        assert response.json()["code"] == "temporarily_unavailable"
    assert service.corpus.reads == 1

    service.corpus.away = False
    service.now += timedelta(seconds=30)
    assert service.client.get("/corpus").status_code == 200
