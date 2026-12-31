"""`GET /allowance`, with the provider in memory. ADR 0014."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from fakes import InMemoryVectorStore, LengthEmbeddings, RecordingLLM
from fastapi.testclient import TestClient

from rag_retrieval.api.app import create_app
from rag_retrieval.application.answer_query import AnswerQuery
from rag_retrieval.domain.errors import AnswerUnavailable, UnavailableReason
from rag_retrieval.domain.values import CollectionId, Embedding

_SPENT = AnswerUnavailable(UnavailableReason.ALLOWANCE_SPENT)
_RENEWS = "2027-01-02T00:00:00Z"


class _Embeddings(LengthEmbeddings):
    def __init__(self) -> None:
        self.calls = 0
        self.failure: Exception | None = None
        self.during: Callable[[], object] = lambda: None

    def embed_question(self, question: str) -> Embedding:
        self.calls += 1
        self.during()
        if self.failure:
            raise self.failure
        return super().embed_question(question)


class _Service:
    def __init__(self) -> None:
        self.now = datetime(2027, 1, 1, 12, tzinfo=UTC)
        self.embeddings = _Embeddings()
        app = create_app(
            AnswerQuery(self.embeddings, InMemoryVectorStore(), RecordingLLM(), 5),
            CollectionId(uuid.UUID(int=1)),
            lambda: self.now,
            probe_allowance=lambda: self.embeddings.embed_question("ping"),
        )
        self.client = TestClient(app)

    def allowance(self) -> object:
        return self.client.get("/allowance").json()

    def ask(self) -> int:
        return self.client.post("/query", json={"question": "How?"}).status_code


def test_a_visitor_learns_that_it_is_spent_before_asking() -> None:
    service = _Service()
    service.embeddings.failure = _SPENT

    assert service.allowance() == {"spent": True, "renews_at": _RENEWS}


def test_the_provider_is_asked_once_in_ten_minutes() -> None:
    service = _Service()
    service.embeddings.failure = _SPENT
    service.allowance()
    service.embeddings.failure = None
    service.now += timedelta(minutes=9)

    assert service.allowance() == {"spent": True, "renews_at": _RENEWS}
    assert service.embeddings.calls == 1

    service.now += timedelta(minutes=1)

    assert service.allowance() == {"spent": False, "renews_at": None}


def test_what_a_question_finds_out_is_known_at_once() -> None:
    service = _Service()
    service.allowance()
    service.embeddings.failure = _SPENT

    assert service.ask() == 503
    assert service.allowance() == {"spent": True, "renews_at": _RENEWS}

    service.embeddings.failure = None

    assert service.ask() == 200
    assert service.allowance() == {"spent": False, "renews_at": None}


@pytest.mark.parametrize(
    "failure",
    [
        AnswerUnavailable(UnavailableReason.TEMPORARILY_UNAVAILABLE),
        RuntimeError("a defect"),
    ],
)
def test_another_failure_is_not_a_spent_allowance(failure: Exception) -> None:
    service = _Service()
    service.embeddings.failure = failure

    assert service.allowance() == {"spent": False, "renews_at": None}


def test_a_question_that_fails_otherwise_says_nothing_of_the_allowance() -> None:
    service = _Service()
    service.embeddings.failure = _SPENT
    service.allowance()
    service.embeddings.failure = AnswerUnavailable(
        UnavailableReason.TEMPORARILY_UNAVAILABLE
    )

    assert service.ask() == 503
    assert service.allowance() == {"spent": True, "renews_at": _RENEWS}


def test_only_one_request_asks_the_provider_at_a_time() -> None:
    service = _Service()
    meanwhile: list[object] = []
    service.embeddings.during = lambda: meanwhile.append(service.allowance())

    service.allowance()

    assert meanwhile == [{"spent": False, "renews_at": None}]
    assert service.embeddings.calls == 1


def test_without_a_probe_there_is_no_route() -> None:
    answer_query = AnswerQuery(
        LengthEmbeddings(), InMemoryVectorStore(), RecordingLLM(), 5
    )
    client = TestClient(create_app(answer_query, CollectionId(uuid.UUID(int=1))))

    assert client.get("/allowance").status_code == 404
