"""The stream consumer against a real Redis: retrieval ADR 0010, row by row."""

import hashlib
import json
import logging
import uuid

import pytest
import redis
from fakes import (
    InMemoryContentSource,
    InMemoryVectorStore,
    LengthEmbeddings,
    ParagraphChunker,
    RecordingReporter,
)
from rag_contracts.events import EVENT_TYPE, STREAM_NAME

from rag_retrieval.application.index_document import IndexDocument
from rag_retrieval.domain.values import DocumentId, DocumentMetadata
from rag_retrieval.infrastructure.stream_consumer import (
    CONSUMER_NAME,
    GROUP_NAME,
    StreamConsumer,
    connect,
)

pytestmark = pytest.mark.integration

CONTENT = b"# Title\n\nSome text."


class Stop(BaseException):
    """Ends the long-running mode from inside a test."""


class Service:
    def __init__(self, client: redis.Redis) -> None:
        self.client = client
        self.source = InMemoryContentSource()
        self.store = InMemoryVectorStore()
        self.sleeps: list[float] = []
        self.index = IndexDocument(
            self.source, ParagraphChunker(), LengthEmbeddings(), self.store
        )
        self.reporter = RecordingReporter()
        self.consumer = StreamConsumer(
            client, self.index, self.reporter, sleep=self.sleeps.append
        )

    def publish(self, **changes: object) -> tuple[DocumentId, bytes]:
        document_id = DocumentId(uuid.uuid4())
        self.source.contents[document_id] = CONTENT
        payload = {
            "schema_version": 1,
            "document_id": str(document_id.value),
            "collection_id": str(uuid.uuid4()),
            "content_hash": hashlib.sha256(CONTENT).hexdigest(),
            "occurred_at": "2026-12-29T10:00:00+00:00",
            "metadata": {"source_library": "uv", "doc_type": "guide"},
        } | changes
        return document_id, self.add(EVENT_TYPE, json.dumps(payload))

    def add(self, event_type: str, payload: str) -> bytes:
        fields = {"event_type": event_type, "payload": payload}
        entry_id = self.client.xadd(STREAM_NAME, fields)  # type: ignore[arg-type]
        assert isinstance(entry_id, bytes)
        return entry_id

    def pending(self) -> int:
        summary = self.client.xpending(STREAM_NAME, GROUP_NAME)
        assert isinstance(summary, dict)
        return int(summary["pending"])


@pytest.fixture
def service(client: redis.Redis) -> Service:
    return Service(client)


def test_an_entry_published_before_the_group_existed_is_indexed_and_acknowledged(
    service: Service, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    document_id, _ = service.publish()

    left_pending = service.consumer.run_once()

    assert not left_pending
    document = service.store.documents[document_id]
    assert document.metadata == DocumentMetadata("uv", "guide")
    assert service.pending() == 0
    assert str(document_id.value) in [
        getattr(record, "document_id", None) for record in caplog.records
    ]


def test_a_permanent_failure_is_acknowledged(service: Service) -> None:
    service.publish(content_hash="0" * 64)

    service.consumer.run_once()

    assert service.store.documents == {}
    assert service.pending() == 0


def test_a_duplicate_is_indexed_once(service: Service) -> None:
    document_id, _ = service.publish()
    service.publish(document_id=str(document_id.value))

    service.consumer.run_once()

    assert service.source.fetched == [document_id]
    assert service.pending() == 0


@pytest.mark.parametrize(
    ("event_type", "payload"),
    [
        ("SomethingElse", "{}"),
        (EVENT_TYPE, "not json"),
        (EVENT_TYPE, "[" * 200_000),
        (EVENT_TYPE, "[]"),
        (EVENT_TYPE, '{"schema_version": 1}'),
    ],
)
def test_an_entry_that_can_never_be_read_is_acknowledged_and_logged(
    service: Service,
    caplog: pytest.LogCaptureFixture,
    event_type: str,
    payload: str,
) -> None:
    entry_id = service.add(event_type, payload)

    service.consumer.run_once()

    assert service.pending() == 0
    assert entry_id.decode() in [
        getattr(record, "entry_id", None) for record in caplog.records
    ]


def test_an_entry_without_the_two_fields_is_acknowledged(service: Service) -> None:
    service.client.xadd(STREAM_NAME, {"something": "else"})

    service.consumer.run_once()

    assert service.pending() == 0


def test_an_unknown_schema_version_stays_pending(service: Service) -> None:
    service.publish(schema_version=2)

    assert service.consumer.run_once()

    assert service.pending() == 1
    assert service.source.fetched == []


def test_a_port_that_raises_leaves_the_entry_pending_until_a_later_run(
    service: Service, caplog: pytest.LogCaptureFixture
) -> None:
    document_id, _ = service.publish()
    service.source.failure = RuntimeError("a secret detail")

    assert service.consumer.run_once()

    assert service.pending() == 1
    assert "a secret detail" not in caplog.text
    assert "RuntimeError" in [
        getattr(record, "error", None) for record in caplog.records
    ]

    service.source.failure = None
    assert not service.consumer.run_once()

    assert document_id in service.store.documents
    assert service.pending() == 0


def test_an_entry_that_keeps_failing_is_tried_once_and_blocks_nothing(
    service: Service,
) -> None:
    failing, _ = service.publish(schema_version=1)
    del service.source.contents[failing]
    fetch = service.source.fetch

    def fetch_or_fail(document_id: DocumentId) -> bytes | None:
        content = fetch(document_id)
        if content is None:
            raise RuntimeError
        return content

    service.source.fetch = fetch_or_fail  # type: ignore[method-assign]
    service.consumer.run_once()
    working, _ = service.publish()

    assert service.consumer.run_once()

    assert service.source.fetched == [failing, failing, working]
    assert working in service.store.documents
    assert service.pending() == 1


def test_a_pending_entry_the_stream_has_trimmed_is_acknowledged_and_logged(
    service: Service, caplog: pytest.LogCaptureFixture
) -> None:
    service.consumer.run_once()
    _, entry_id = service.publish()
    service.client.xreadgroup(GROUP_NAME, CONSUMER_NAME, {STREAM_NAME: ">"})
    service.client.xtrim(STREAM_NAME, maxlen=0, approximate=False)

    service.consumer.run_once()

    assert service.pending() == 0
    assert entry_id.decode() in [
        getattr(record, "entry_id", None) for record in caplog.records
    ]


def test_a_stream_name_that_holds_something_else_is_an_error(service: Service) -> None:
    service.client.set(STREAM_NAME, "not a stream")

    with pytest.raises(redis.ResponseError):
        service.consumer.run_once()


def test_the_long_running_mode_backs_off_and_retries(service: Service) -> None:
    document_id, _ = service.publish()
    service.source.failure = RuntimeError()

    def sleep(seconds: float) -> None:
        service.sleeps.append(seconds)
        if len(service.sleeps) == 8:
            service.source.failure = Stop()

    consumer = StreamConsumer(
        service.client, service.index, service.reporter, sleep=sleep
    )

    with pytest.raises(Stop):
        consumer.run_forever()

    assert service.sleeps == [5, 10, 20, 40, 80, 160, 300, 300]
    assert service.source.fetched == [document_id] * 9


def test_the_wait_starts_again_after_a_clean_cycle(service: Service) -> None:
    service.publish()
    service.source.failure = RuntimeError()

    def sleep(seconds: float) -> None:
        service.sleeps.append(seconds)
        service.source.failure = None

    consumer = StreamConsumer(
        service.client,
        service.index,
        service.reporter,
        sleep=sleep,
        block_milliseconds=10,
    )
    read = service.client.xreadgroup
    idle = 0

    def read_then_fail_after_two_idle_reads(*args: object, **kwargs: object) -> object:
        nonlocal idle
        reply = read(*args, **kwargs)  # type: ignore[arg-type]
        if kwargs.get("block") and not reply:
            idle += 1
            if idle == 2:
                service.source.failure = RuntimeError()
                service.publish()
            if idle == 4:
                raise Stop
        return reply

    service.client.xreadgroup = read_then_fail_after_two_idle_reads  # type: ignore[assignment]

    with pytest.raises(Stop):
        consumer.run_forever()

    assert service.sleeps == [5, 5]


def test_the_long_running_mode_survives_redis_being_unreachable(
    service: Service,
) -> None:
    def sleep(seconds: float) -> None:
        service.sleeps.append(seconds)
        if len(service.sleeps) == 2:
            raise Stop

    with connect("redis://127.0.0.1:1/0") as unreachable:
        consumer = StreamConsumer(
            unreachable, service.index, service.reporter, sleep=sleep
        )

        with pytest.raises(Stop):
            consumer.run_forever()
        with pytest.raises(redis.RedisError):
            consumer.run_once()

    assert service.sleeps == [5, 10]
