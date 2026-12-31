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
from rag_contracts.events import EVENT_TYPE, STREAM_NAME, DocumentIngested

from rag_retrieval.application.index_document import IndexDocument
from rag_retrieval.domain.errors import AnswerUnavailable, UnavailableReason
from rag_retrieval.domain.values import DocumentId, DocumentMetadata
from rag_retrieval.infrastructure import stream_consumer
from rag_retrieval.infrastructure.stream_consumer import (
    CONSUMER_NAME,
    DAILY_WAIT_MILLISECONDS,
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

    def delivered(self, entry_id: bytes, times: int, *, a_day_ago: bool) -> None:
        """Make Redis believe that the entry was delivered so many times."""
        self.client.xclaim(
            STREAM_NAME,
            GROUP_NAME,
            CONSUMER_NAME,
            0,
            [entry_id],
            idle=DAILY_WAIT_MILLISECONDS if a_day_ago else 0,
            retrycount=times,
            justid=True,
        )

    def fail_once(self) -> tuple[DocumentId, bytes]:
        """Leave one entry pending after its first attempt."""
        document_id, entry_id = self.publish()
        self.source.failure = RuntimeError()
        assert self.consumer.run_once()
        return document_id, entry_id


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


def test_after_three_attempts_an_entry_waits_and_fails_no_run(
    service: Service,
) -> None:
    document_id, _ = service.fail_once()

    assert [service.consumer.run_once() for _ in range(4)] == [True, True, False, False]

    assert service.source.fetched == [document_id] * 3
    assert service.pending() == 1


def test_a_waiting_entry_is_tried_again_after_a_day_and_can_succeed(
    service: Service,
) -> None:
    document_id, entry_id = service.fail_once()
    service.delivered(entry_id, 3, a_day_ago=True)
    service.source.failure = None

    assert not service.consumer.run_once()

    assert document_id in service.store.documents
    assert service.pending() == 0


def test_a_person_can_have_the_waiting_entries_tried_now(service: Service) -> None:
    document_id, entry_id = service.fail_once()
    service.delivered(entry_id, 5, a_day_ago=False)
    service.source.failure = None

    assert not service.consumer.run_once(retry_waiting=True)

    assert document_id in service.store.documents


def test_a_waiting_entry_holds_back_no_other(service: Service) -> None:
    waiting, entry_id = service.fail_once()
    due, _ = service.fail_once()
    service.delivered(entry_id, 3, a_day_ago=False)
    service.source.failure = None

    assert not service.consumer.run_once()

    assert due in service.store.documents
    assert waiting not in service.store.documents


def test_the_eighth_failure_is_reported_and_the_entry_dropped(
    service: Service, caplog: pytest.LogCaptureFixture
) -> None:
    document_id, entry_id = service.fail_once()
    service.delivered(entry_id, 6, a_day_ago=True)

    assert service.consumer.run_once()
    assert service.pending() == 1
    assert service.reporter.reports == []

    service.delivered(entry_id, 7, a_day_ago=True)
    assert service.consumer.run_once()

    assert service.pending() == 0
    assert service.reporter.reports == [(document_id, "gave_up")]
    assert "gave up on the document" in caplog.messages
    assert not service.consumer.run_once()


def test_an_entry_whose_last_attempt_was_killed_is_dropped_untried(
    service: Service,
) -> None:
    document_id, entry_id = service.fail_once()
    service.delivered(entry_id, 8, a_day_ago=True)

    assert service.consumer.run_once()

    assert service.source.fetched == [document_id]
    assert service.reporter.reports == [(document_id, "gave_up")]
    assert service.pending() == 0


def test_giving_up_is_not_done_until_it_is_reported(
    service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, entry_id = service.fail_once()
    service.delivered(entry_id, 7, a_day_ago=True)

    def fail(*_: object) -> None:
        raise RuntimeError

    monkeypatch.setattr(service.reporter, "failed", fail)

    assert service.consumer.run_once()

    assert service.pending() == 1


def test_an_unknown_schema_version_is_never_given_up_on(service: Service) -> None:
    _, entry_id = service.publish(schema_version=2)
    service.consumer.run_once()
    service.delivered(entry_id, 20, a_day_ago=True)

    assert service.consumer.run_once()

    assert service.pending() == 1
    assert service.reporter.reports == []


def test_an_old_entry_is_tried_when_its_schema_version_becomes_known(
    service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    document_id, entry_id = service.publish(schema_version=2)
    for _ in range(12):
        assert service.consumer.run_once(retry_waiting=True)

    # The newer consumer: it can read the entry now.
    read = stream_consumer._read_event

    def read_both(fields: dict[bytes, bytes]) -> DocumentIngested:
        body = json.loads(fields[b"payload"]) | {"schema_version": 1}
        return read(fields | {b"payload": json.dumps(body).encode()})

    monkeypatch.setattr(stream_consumer, "_read_event", read_both)
    service.delivered(entry_id, 3, a_day_ago=True)

    assert not service.consumer.run_once()
    assert document_id in service.store.documents


def test_an_indexed_document_is_never_reported_as_given_up(
    service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    document_id, _ = service.publish()
    with monkeypatch.context() as broken:

        def fail(*_: object) -> None:
            raise RuntimeError

        broken.setattr(service.reporter, "indexed", fail)
        for _ in range(12):
            assert service.consumer.run_once(retry_waiting=True)

    assert not service.consumer.run_once(retry_waiting=True)

    assert service.reporter.reports == [(document_id, None)]
    assert service.pending() == 0


@pytest.mark.parametrize("attempts", [7, 8])
def test_a_document_indexed_without_a_report_is_reported_as_indexed(
    service: Service, monkeypatch: pytest.MonkeyPatch, attempts: int
) -> None:
    """The last attempt stored it and then failed, or was killed."""
    document_id, entry_id = service.fail_once()
    service.source.failure = None
    service.delivered(entry_id, attempts, a_day_ago=True)
    store = service.store.store

    def store_and_fail(*args: object) -> None:
        store(*args)  # type: ignore[arg-type]
        raise RuntimeError

    if attempts == 7:
        monkeypatch.setattr(service.store, "store", store_and_fail)
    else:
        service.store.documents[document_id] = None  # type: ignore[assignment]

    assert service.consumer.run_once() == (attempts == 7)

    assert service.reporter.reports == [(document_id, None)]
    assert service.pending() == 0


def test_no_document_is_given_up_on_while_the_index_does_not_answer(
    service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    document_id, entry_id = service.fail_once()
    service.source.failure = None
    service.delivered(entry_id, 7, a_day_ago=True)
    with monkeypatch.context() as broken:

        def fail(_: DocumentId) -> bool:
            raise RuntimeError

        broken.setattr(service.store, "contains", fail)
        assert service.consumer.run_once()
        # It waits for its next day.
        assert not service.consumer.run_once()

        for _ in range(12):
            assert service.consumer.run_once(retry_waiting=True)

    assert service.reporter.reports == []
    assert not service.consumer.run_once(retry_waiting=True)
    assert document_id in service.store.documents


def test_the_index_failing_during_the_last_attempt_drops_nothing(
    service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, entry_id = service.fail_once()
    service.delivered(entry_id, 7, a_day_ago=True)
    answers = [False, False]

    def answer_twice(_: DocumentId) -> bool:
        return answers.pop()

    monkeypatch.setattr(service.store, "contains", answer_twice)

    assert service.consumer.run_once()

    assert service.reporter.reports == []
    assert service.pending() == 1


@pytest.mark.parametrize("trimmed", [True, False])
def test_a_waiting_entry_that_can_never_be_read_is_acknowledged(
    service: Service, trimmed: bool
) -> None:
    entry_id = service.add(EVENT_TYPE, '{"schema_version": 2}')
    service.consumer.run_once()
    service.delivered(entry_id, 3, a_day_ago=True)
    if trimmed:
        service.client.xtrim(STREAM_NAME, maxlen=0, approximate=False)
        assert not service.consumer.run_once()
    else:
        with pytest.MonkeyPatch.context() as newer:
            newer.setattr(stream_consumer, "_SCHEMA_VERSION", 2)
            assert not service.consumer.run_once()

    assert service.pending() == 0


def test_the_consumer_sends_no_command_that_upstash_refuses(
    service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Upstash: `IDLE,TIME,RETRYCOUNT,FORCE,LASTID options are not implemented`."""
    _, entry_id = service.publish(schema_version=2)
    service.consumer.run_once()
    service.delivered(entry_id, 3, a_day_ago=True)
    sent: list[tuple[object, ...]] = []
    execute = service.client.execute_command

    def record(*args: object, **options: object) -> object:
        sent.append(args)
        return execute(*args, **options)  # type: ignore[no-untyped-call]

    monkeypatch.setattr(service.client, "execute_command", record)

    assert service.consumer.run_once()

    [claim] = [args for args in sent if args[0] == "XCLAIM"]
    assert not {"IDLE", "TIME", "RETRYCOUNT", "FORCE", "LASTID"} & set(map(str, claim))


def test_an_entry_that_is_gone_when_it_is_read_is_skipped(
    service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service.consumer, "_pending", lambda: [("1-0", 1, 0)])

    assert not service.consumer.run_once()

    assert service.source.fetched == []


def test_a_spent_allowance_stops_the_run(service: Service) -> None:
    first, _ = service.publish()
    service.publish()
    service.source.failure = AnswerUnavailable(UnavailableReason.ALLOWANCE_SPENT)

    assert service.consumer.run_once()

    assert service.source.fetched == [first]


def test_more_pending_entries_than_a_page_are_all_tried(service: Service) -> None:
    service.source.failure = RuntimeError()
    published = [service.publish()[0] for _ in range(101)]
    service.consumer.run_once()
    service.source.failure = None

    assert not service.consumer.run_once()

    assert set(published) == set(service.store.documents)


def test_the_long_running_mode_backs_off_and_retries(
    service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every cycle fails, whatever the reason: the waits grow up to a limit."""

    def fail(*_: object, **__: object) -> None:
        raise redis.ConnectionError

    monkeypatch.setattr(service.client, "xreadgroup", fail)

    def sleep(seconds: float) -> None:
        service.sleeps.append(seconds)
        if len(service.sleeps) == 8:
            raise Stop

    consumer = StreamConsumer(
        service.client, service.index, service.reporter, sleep=sleep
    )

    with pytest.raises(Stop):
        consumer.run_forever()

    assert service.sleeps == [5, 10, 20, 40, 80, 160, 300, 300]


def test_the_long_running_mode_comes_back_to_an_entry_that_waits(
    service: Service,
) -> None:
    document_id, entry_id = service.publish()
    service.source.failure = RuntimeError()
    consumer = StreamConsumer(
        service.client,
        service.index,
        service.reporter,
        sleep=service.sleeps.append,
        block_milliseconds=10,
    )
    read = service.client.xreadgroup
    idle = 0

    def read_and_let_a_day_pass(*args: object, **kwargs: object) -> object:
        nonlocal idle
        reply = read(*args, **kwargs)  # type: ignore[arg-type]
        if kwargs.get("block") and not reply:
            idle += 1
            if idle == 2:
                service.source.failure = None
                service.delivered(entry_id, 3, a_day_ago=True)
            if idle == 4:
                raise Stop
        return reply

    service.client.xreadgroup = read_and_let_a_day_pass  # type: ignore[assignment]

    with pytest.raises(Stop):
        consumer.run_forever()

    assert service.sleeps == [5, 10, 20]
    assert service.source.fetched == [document_id] * 4
    assert document_id in service.store.documents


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
