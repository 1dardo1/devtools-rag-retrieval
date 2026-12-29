"""What the consumer reports on `documents.indexing`, against a real Redis."""

import logging
import uuid
from collections.abc import Callable
from typing import cast

import pytest
import redis
from fakes import RecordingReporter
from rag_contracts.events import (
    INDEXED_EVENT_TYPE,
    INDEXING_FAILED_EVENT_TYPE,
    RESULT_STREAM_NAME,
    DocumentIndexed,
    DocumentIndexingFailed,
)
from test_stream_consumer import CONTENT, Service

from rag_retrieval.application.index_document import IndexOutcome
from rag_retrieval.domain.values import DocumentId
from rag_retrieval.infrastructure import stream_consumer, stream_reporter
from rag_retrieval.infrastructure.stream_consumer import StreamConsumer
from rag_retrieval.infrastructure.stream_reporter import RedisIndexingReporter

pytestmark = pytest.mark.integration

type Entries = list[tuple[bytes, dict[bytes, bytes]]]


@pytest.fixture
def service(client: redis.Redis) -> Service:
    service = Service(client)
    service.consumer = StreamConsumer(
        client, service.index, RedisIndexingReporter(client)
    )
    return service


def _reports(client: redis.Redis) -> list[tuple[str, str]]:
    entries = cast("Entries", client.xrange(RESULT_STREAM_NAME))
    assert all(set(fields) == {b"event_type", b"payload"} for _, fields in entries)
    return [
        (fields[b"event_type"].decode(), fields[b"payload"].decode())
        for _, fields in entries
    ]


def test_an_indexed_document_is_reported(service: Service) -> None:
    document_id, _ = service.publish()

    service.consumer.run_once()

    [(event_type, payload)] = _reports(service.client)
    assert event_type == INDEXED_EVENT_TYPE
    assert DocumentIndexed.model_validate_json(payload) == DocumentIndexed(
        document_id=document_id.value
    )
    assert service.pending() == 0


def test_a_document_already_indexed_is_reported_again(service: Service) -> None:
    document_id, _ = service.publish()
    service.publish(document_id=str(document_id.value))

    service.consumer.run_once()

    first, second = _reports(service.client)
    assert first == second


def _missing(service: Service, document_id: DocumentId) -> None:
    del service.source.contents[document_id]


def _changed(service: Service, document_id: DocumentId) -> None:
    service.source.contents[document_id] = CONTENT + b"!"


def _replaced(content: bytes) -> Callable[[Service, DocumentId], None]:
    def replace(service: Service, document_id: DocumentId) -> None:
        service.source.contents[document_id] = content

    return replace


@pytest.mark.parametrize(
    ("break_it", "content_hash", "reason"),
    [
        (_missing, None, "content_not_found"),
        (_changed, None, "hash_mismatch"),
        (
            _replaced(b"\xff"),
            "a8100ae6aa1940d0b663bb31cd466142ebbdbd5187131b92d93818987832eb89",
            "not_text",
        ),
        (
            _replaced(b""),
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            "empty_document",
        ),
    ],
)
def test_a_permanent_failure_is_reported_with_its_reason(
    service: Service,
    break_it: Callable[[Service, DocumentId], None],
    content_hash: str | None,
    reason: str,
) -> None:
    changes = {"content_hash": content_hash} if content_hash else {}
    document_id, _ = service.publish(**changes)
    break_it(service, document_id)

    service.consumer.run_once()

    [(event_type, payload)] = _reports(service.client)
    assert event_type == INDEXING_FAILED_EVENT_TYPE
    assert DocumentIndexingFailed.model_validate_json(payload) == (
        DocumentIndexingFailed(document_id=document_id.value, reason=reason)
    )
    assert service.pending() == 0


def test_the_entry_is_still_pending_while_it_is_reported(service: Service) -> None:
    pending_at_report: list[int] = []

    class Watching(RecordingReporter):
        def indexed(self, document_id: DocumentId) -> None:
            pending_at_report.append(service.pending())

    service.publish()

    StreamConsumer(service.client, service.index, Watching()).run_once()

    assert pending_at_report == [1]
    assert service.pending() == 0


def test_a_report_redis_refuses_is_sent_by_a_later_run_without_fetching_again(
    service: Service, caplog: pytest.LogCaptureFixture
) -> None:
    document_id, _ = service.publish()
    working, _ = service.publish()
    service.client.set(RESULT_STREAM_NAME, "not a stream")

    assert service.consumer.run_once()

    assert service.pending() == 2
    assert working in service.store.documents
    assert "ResponseError" in [
        getattr(record, "error", None) for record in caplog.records
    ]

    service.client.delete(RESULT_STREAM_NAME)
    assert not service.consumer.run_once()

    assert service.source.fetched == [document_id, working]
    assert [kind for kind, _ in _reports(service.client)] == [INDEXED_EVENT_TYPE] * 2
    assert service.pending() == 0


def test_a_temporary_failure_and_an_unreadable_entry_report_nothing(
    service: Service, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    service.publish()
    service.publish(schema_version=2)
    service.add("SomethingElse", "{}")
    service.source.failure = RuntimeError()

    service.consumer.run_once()

    assert _reports(service.client) == []


def test_every_outcome_says_what_is_reported() -> None:
    assert set(stream_consumer._FAILURE_REASONS) == set(IndexOutcome)


def test_the_result_stream_is_bounded(
    client: redis.Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert stream_reporter.RESULT_STREAM_MAXLEN == 100_000
    monkeypatch.setattr(stream_reporter, "RESULT_STREAM_MAXLEN", 100)
    reporter = RedisIndexingReporter(client)

    for _ in range(300):
        reporter.indexed(DocumentId(uuid.uuid4()))

    # Approximate: Redis drops whole nodes, so somewhat more than 100 stay.
    assert client.xlen(RESULT_STREAM_NAME) <= 200
