"""`POST /uploads` and asking about what was uploaded. ADR 0017."""

import asyncio
import logging
import uuid
from collections.abc import Callable, MutableMapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fakes import (
    InMemoryVectorStore,
    KeepingStore,
    LengthEmbeddings,
    ParagraphChunker,
    RecordingLLM,
)
from fastapi.testclient import TestClient
from pdfs import pdf

from rag_retrieval.api.app import create_app
from rag_retrieval.api.body_limit import BodyLimit, LargerBody
from rag_retrieval.api.uploads import MAX_BYTES, Uploads
from rag_retrieval.application.answer_query import AnswerQuery
from rag_retrieval.application.upload_document import UploadDocument
from rag_retrieval.domain.errors import AnswerUnavailable, UnavailableReason
from rag_retrieval.domain.values import CollectionId, Embedding
from rag_retrieval.infrastructure.memory_store import MemoryVectorStore
from rag_retrieval.infrastructure.uploaded_file import UploadedFileReader

_OWNER, _GUEST = "the-owners-key", "the-guests-key"


class _Embeddings(LengthEmbeddings):
    def __init__(self) -> None:
        self.failure: Exception | None = None
        self.during: Callable[[], object] = lambda: None

    def embed_passages(self, texts: Sequence[str]) -> Sequence[Embedding]:
        self.during()
        if self.failure:
            raise self.failure
        return super().embed_passages(texts)


class _Service:
    def __init__(self) -> None:
        self.now = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)
        self.embeddings, self.llm = _Embeddings(), RecordingLLM()
        held = MemoryVectorStore(lambda: self.now, lambda _seconds, _action: None)
        uploads = Uploads(
            UploadDocument(
                UploadedFileReader(), ParagraphChunker(), self.embeddings, held
            ),
            AnswerQuery(self.embeddings, held, self.llm, 5),
            held,
        )
        app = create_app(
            AnswerQuery(self.embeddings, InMemoryVectorStore(), self.llm, 5),
            CollectionId(uuid.UUID(int=1)),
            lambda: self.now,
            api_key=_OWNER,
            guest_key=_GUEST,
            uploads=uploads,
        )
        self.client = TestClient(app)

    def upload(
        self, content: bytes = b"Some text", key: str = _GUEST
    ) -> Any:  # the client's own type
        headers = {"X-API-Key": key, "Content-Type": "application/octet-stream"}
        return self.client.post("/uploads", content=content, headers=headers)

    def ask(self, upload_id: str) -> Any:  # the client's own type
        return self.client.post(
            "/query",
            json={"question": "What?", "upload_id": upload_id},
            headers={"X-API-Key": _GUEST},
        )


@pytest.fixture
def service() -> _Service:
    return _Service()


@pytest.mark.parametrize("content", [b"My own text", pdf("My own text")])
def test_a_document_can_be_asked_about_alone(service: _Service, content: bytes) -> None:
    uploaded = service.upload(content)

    assert uploaded.status_code == 201
    assert uploaded.json()["passages"] == 1
    assert uploaded.json()["deleted_at"] == "2027-01-02T00:00:00Z"
    answer = service.ask(uploaded.json()["upload_id"])
    assert answer.status_code == 200
    assert [s["source_library"] for s in answer.json()["sources"]] == ["your document"]
    [(_, passages)] = service.llm.asked
    assert [passage.chunk.text for passage in passages] == ["My own text"]


def test_the_corpus_is_asked_when_no_document_is_named(service: _Service) -> None:
    service.upload()
    headers = {"X-API-Key": _GUEST}

    answer = service.client.post("/query", json={"question": "Hm?"}, headers=headers)

    assert answer.json()["sources"] == []


def test_a_document_is_gone_after_midnight(service: _Service) -> None:
    upload_id = service.upload().json()["upload_id"]
    service.now += timedelta(hours=12)

    answer = service.ask(upload_id)

    assert (answer.status_code, answer.json()["code"]) == (404, "upload_not_found")


@pytest.mark.parametrize(
    ("content", "status", "code"),
    [
        (b"\xff\xfe\x00", 415, "unsupported_document"),
        (b"%PDF-1.4 damaged", 422, "unreadable_document"),
        (pdf(""), 422, "document_without_text"),
        (b"", 422, "document_without_text"),
        (b"x" * 200_001, 413, "document_too_long"),
        (b"x" * (MAX_BYTES + 1), 413, "request_too_large"),
    ],
)
def test_a_document_that_cannot_be_used_is_refused_and_not_counted(
    service: _Service, content: bytes, status: int, code: str
) -> None:
    for _ in range(6):
        refused = service.upload(content)
        assert (refused.status_code, refused.json()["code"]) == (status, code)

    assert service.upload().status_code == 201


def test_guests_upload_five_a_day_and_everyone_ten(service: _Service) -> None:
    assert [service.upload().status_code for _ in range(6)] == [201] * 5 + [429]
    owner = [service.upload(key=_OWNER).status_code for _ in range(6)]
    assert owner == [201] * 5 + [429]
    assert service.upload().headers["Retry-After"] == str(12 * 3600)

    service.now += timedelta(hours=12)

    assert service.upload().status_code == 201


def test_one_document_is_read_at_a_time(service: _Service) -> None:
    meanwhile: list[Any] = []

    def upload_another() -> None:
        service.embeddings.during = lambda: None
        meanwhile.append(service.upload())

    service.embeddings.during = upload_another

    assert service.upload().status_code == 201
    assert [(r.status_code, r.json()["code"]) for r in meanwhile] == [(503, "busy")]


def test_a_wrong_key_uploads_nothing(service: _Service) -> None:
    refused = service.upload(b"x" * 100_000, key="wrong")

    assert (refused.status_code, refused.json()["code"]) == (401, "invalid_api_key")


@pytest.mark.parametrize(
    ("failure", "status", "code"),
    [
        (
            AnswerUnavailable(UnavailableReason.ALLOWANCE_SPENT),
            503,
            "allowance_spent",
        ),
        (RuntimeError("Some text"), 500, "internal_error"),
    ],
)
def test_a_failure_is_told_and_the_next_upload_let_in(
    service: _Service, failure: Exception, status: int, code: str
) -> None:
    service.embeddings.failure = failure
    refused = service.upload()
    assert (refused.status_code, refused.json()["code"]) == (status, code)

    service.embeddings.failure = None
    assert service.upload().status_code == 201


def test_the_log_holds_nothing_of_the_document_nor_its_id(
    service: _Service, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)

    upload_id = service.upload().json()["upload_id"]
    service.ask(upload_id)

    lines = [str(vars(r)) for r in caplog.records if r.name == "rag_retrieval.api"]
    assert len(lines) == 2
    assert not any(upload_id in line or "Some text" in line for line in lines)


def test_without_uploads_or_a_key_there_is_no_route() -> None:
    answer_query = AnswerQuery(
        LengthEmbeddings(), InMemoryVectorStore(), RecordingLLM(), 5
    )
    collection = CollectionId(uuid.UUID(int=1))
    client = TestClient(create_app(answer_query, collection))

    assert client.post("/uploads", content=b"text").status_code == 404
    body = {"question": "What?", "upload_id": str(uuid.uuid4())}
    assert client.post("/query", json=body).json()["code"] == "upload_not_found"

    held = KeepingStore()
    upload = UploadDocument(
        UploadedFileReader(), ParagraphChunker(), LengthEmbeddings(), held
    )
    with pytest.raises(ValueError, match="access key"):
        create_app(
            answer_query, collection, uploads=Uploads(upload, answer_query, held)
        )


def test_a_document_still_being_read_at_midnight_is_not_kept(
    service: _Service,
) -> None:
    def midnight() -> None:
        service.now += timedelta(hours=12)

    service.embeddings.during = midnight

    refused = service.upload()

    assert (refused.status_code, refused.json()["code"]) == (404, "upload_not_found")


def test_refused_documents_end_the_day_after_fifty(service: _Service) -> None:
    refused = [service.upload(b"").status_code for _ in range(51)]

    assert refused == [422] * 50 + [429]


def test_two_large_bodies_are_held_at_a_time() -> None:
    seen: list[int] = []

    async def body_of_one() -> dict[str, object]:
        return {"type": "http.request", "body": b"x", "more_body": False}

    async def ignore(message: MutableMapping[str, Any]) -> None:
        if message["type"] == "http.response.start":
            seen.append(message["status"])

    async def app(_scope: Any, _receive: Any, _send: Any) -> None:
        depth.append(1)
        await guard(scope, body_of_one, ignore)

    depth: list[int] = []
    larger = LargerBody("/uploads", 10, 1, lambda _headers: True)
    guard = BodyLimit(app, 1, larger=larger)
    scope = {"type": "http", "path": "/uploads", "headers": []}

    asyncio.run(guard(scope, body_of_one, ignore))

    assert (len(depth), seen) == (2, [503])
