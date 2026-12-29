"""`POST /query` and `GET /health`, with every port in memory."""

import json
import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import pytest
from fakes import InMemoryVectorStore, LengthEmbeddings, RecordingLLM
from fastapi.testclient import TestClient

from rag_retrieval.api.app import create_app
from rag_retrieval.application.answer_query import AnswerQuery
from rag_retrieval.domain.entities import Chunk, IndexedDocument, RetrievedChunk
from rag_retrieval.domain.errors import AnswerUnavailable, UnavailableReason
from rag_retrieval.domain.values import (
    CollectionId,
    ContentHash,
    DocumentId,
    DocumentMetadata,
    Embedding,
)
from rag_retrieval.observability import record_fields

_COLLECTION = CollectionId(uuid.UUID(int=1))
_DOCUMENT = DocumentId(uuid.UUID(int=10))
_NOW = datetime(2027, 1, 1, 23, 59, 0, tzinfo=UTC)


class _FailingLLM(RecordingLLM):
    def __init__(self) -> None:
        super().__init__()
        self.failure: Exception | None = None

    def answer(self, question: str, passages: Sequence[RetrievedChunk]) -> str:
        record_fields(prompt_tokens=120, completion_tokens=30)
        if self.failure:
            raise self.failure
        return super().answer(question, passages)


class _Service:
    def __init__(self, source_url: str | None = "https://example.org/a") -> None:
        store = InMemoryVectorStore()
        metadata = DocumentMetadata("pydantic", "guide", "2.9", source_url)
        document = IndexedDocument(
            _DOCUMENT, _COLLECTION, ContentHash("0" * 64), metadata, 1
        )
        store.store(document, [Chunk(_DOCUMENT, 0, "Text.")], [Embedding((5.0,))])
        self.llm = _FailingLLM()
        answer_query = AnswerQuery(LengthEmbeddings(), store, self.llm, 5)
        app = create_app(answer_query, _COLLECTION, now=lambda: _NOW)
        self.client = TestClient(app)


def test_a_question_is_answered_with_its_numbered_sources() -> None:
    response = _Service().client.post("/query", json={"question": "How?"})

    assert response.status_code == 200
    assert response.json() == {
        "answer": "the model's answer",
        "sources": [
            {
                "number": 1,
                "document_id": str(_DOCUMENT.value),
                "source_library": "pydantic",
                "library_version": "2.9",
                "doc_type": "guide",
                "source_url": "https://example.org/a",
            }
        ],
    }


@pytest.mark.parametrize(
    ("stored", "shown"),
    [
        ("http://example.org", "http://example.org"),
        ("HTTPS://example.org", "HTTPS://example.org"),
        ("javascript:alert(1)", None),
        ("data:text/html,x", None),
        ("/relative", None),
        ("http://[unclosed", None),
        (None, None),
    ],
)
def test_only_a_web_address_is_returned_as_a_source_url(
    stored: str | None, shown: str | None
) -> None:
    response = _Service(stored).client.post("/query", json={"question": "How?"})

    assert response.json()["sources"][0]["source_url"] == shown


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"question": ""},
        {"question": "x" * 501},
        {"question": 7},
        {"question": "q", "collection_id": str(uuid.UUID(int=2))},
        {"question": "\ud800"},
    ],
)
def test_a_request_that_is_not_one_question_is_refused(body: object) -> None:
    service = _Service()

    response = service.client.post(
        "/query",
        content=json.dumps(body),  # `json=` cannot send the lone surrogate
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_request"
    assert not service.llm.asked


def test_a_body_that_is_not_utf_8_is_refused_like_any_other() -> None:
    service = _Service()

    response = service.client.post(
        "/query",
        content=b'{"question": "\xff"}',
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_request"
    assert not service.llm.asked


def test_other_http_errors_keep_their_shape() -> None:
    response = _Service().client.get("/nowhere")

    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}


def test_a_question_of_500_characters_is_accepted() -> None:
    response = _Service().client.post("/query", json={"question": "x" * 500})

    assert response.status_code == 200


@pytest.mark.parametrize(
    ("reason", "status", "retry_after"),
    [
        (UnavailableReason.ALLOWANCE_SPENT, 503, "60"),
        (UnavailableReason.TEMPORARILY_UNAVAILABLE, 503, None),
        (UnavailableReason.PROVIDER_ERROR, 502, None),
    ],
)
def test_no_answer_says_why(
    reason: UnavailableReason, status: int, retry_after: str | None
) -> None:
    service = _Service()
    service.llm.failure = AnswerUnavailable(reason)

    response = service.client.post("/query", json={"question": "How?"})

    assert response.status_code == status
    assert response.json()["code"] == reason.value
    assert response.headers.get("Retry-After") == retry_after


@pytest.mark.parametrize(
    ("failure", "status", "sources"),
    [
        (None, 200, 1),
        (AnswerUnavailable(UnavailableReason.PROVIDER_ERROR), 502, 0),
        (RuntimeError("secret detail"), 500, 0),
    ],
)
def test_one_line_is_logged_per_question_without_its_text(
    failure: Exception | None,
    status: int,
    sources: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="rag_retrieval")
    service = _Service()
    service.llm.failure = failure

    response = service.client.post("/query", json={"question": "private words"})

    assert response.status_code == status
    [record] = [r for r in caplog.records if r.name == "rag_retrieval.api"]
    logged = vars(record)
    assert logged["status"] == status
    assert logged["sources"] == sources
    assert logged["duration_seconds"] >= 0
    assert logged["prompt_tokens"] == 120
    assert logged["completion_tokens"] == 30
    said = repr(logged)
    assert "private words" not in said
    assert "the model's answer" not in said
    assert "secret detail" not in said + response.text


def test_health_asks_no_provider() -> None:
    service = _Service()

    response = service.client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert not service.llm.asked


def test_no_cors_header_is_sent() -> None:
    response = _Service().client.post(
        "/query", json={"question": "q"}, headers={"Origin": "https://else.example"}
    )

    assert "access-control-allow-origin" not in response.headers
