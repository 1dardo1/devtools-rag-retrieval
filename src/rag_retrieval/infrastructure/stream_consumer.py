"""Read `documents.events` with a consumer group and index what it announces.

The inbound adapter: it translates a stream entry into domain types, calls
`IndexDocument` and reports the outcome. When an entry is acknowledged, and when
it is tried again, is retrieval ADR 0010. The report comes before the
acknowledgement (contracts ADR 0011).
"""

import json
import logging
import time
from collections.abc import Callable
from typing import TypedDict

import redis
from rag_contracts.events import EVENT_TYPE, STREAM_NAME, DocumentIngested
from redis.backoff import NoBackoff
from redis.exceptions import RedisError, ResponseError
from redis.retry import Retry

from rag_retrieval.application.index_document import IndexDocument, IndexOutcome
from rag_retrieval.domain.errors import AnswerUnavailable, UnavailableReason
from rag_retrieval.domain.ports import IndexingReporter
from rag_retrieval.domain.values import (
    CollectionId,
    ContentHash,
    DocumentId,
    DocumentMetadata,
)

GROUP_NAME = "retrieval"
# Fixed, not one per run: a pending entry belongs to a consumer's name. So two
# runs must not overlap.
CONSUMER_NAME = "retrieval-consumer"

_BLOCK_MILLISECONDS = 30_000
# Longer than the block, or an idle read would look like a dead connection.
_READ_TIMEOUT_SECONDS = 40.0
_CONNECT_TIMEOUT_SECONDS = 2.0
_FIRST_WAIT_SECONDS = 5
_LONGEST_WAIT_SECONDS = 300
_SCHEMA_VERSION = 1
# An entry is tried this many times in a row, then once a day, and dropped when
# the last attempt fails. Judgement, not measured (ADR 0010).
QUICK_ATTEMPTS = 3
LAST_ATTEMPT = 8
# A little less than a day, so that a run every half hour does not drift.
DAILY_WAIT_MILLISECONDS = 23 * 60 * 60 * 1000
GAVE_UP = "gave_up"
_PENDING_PAGE = 100
_LARGEST_SEQUENCE = 2**64 - 1
# `None` means searchable. The strings are the wire's (contracts ADR 0012), not
# the members' names. A test holds that every outcome is here.
_FAILURE_REASONS: dict[IndexOutcome, str | None] = {
    IndexOutcome.INDEXED: None,
    IndexOutcome.ALREADY_INDEXED: None,
    IndexOutcome.CONTENT_NOT_FOUND: "content_not_found",
    IndexOutcome.HASH_MISMATCH: "hash_mismatch",
    IndexOutcome.NOT_TEXT: "not_text",
    IndexOutcome.EMPTY: "empty_document",
}

_log = logging.getLogger(__name__)

type _Fields = dict[bytes, bytes]
# `XREADGROUP` over one stream: `[[stream, [(entry_id, fields), ...]]]`.
type _Reply = list[tuple[bytes, list[tuple[bytes, _Fields]]]]


class _PendingEntry(TypedDict):
    message_id: bytes
    times_delivered: int
    time_since_delivered: int


type _PendingPage = list[_PendingEntry]


class _UnknownSchemaVersionError(Exception):
    """The entry is from a newer producer; it has to wait for a newer consumer."""


class _AllowanceSpentError(Exception):
    """The day's allowance is spent: every other entry would be refused too."""


def connect(url: str) -> redis.Redis:
    """Build the client, with no retries of its own.

    The URL carries the credential and the TLS choice, so it is never logged.
    """
    return redis.Redis.from_url(
        url,
        socket_connect_timeout=_CONNECT_TIMEOUT_SECONDS,
        socket_timeout=_READ_TIMEOUT_SECONDS,
        retry=Retry(NoBackoff(), 0),
    )


def _just_before(entry_id: str) -> str:
    """Return the largest id below this one: a read returns what comes after."""
    milliseconds, sequence = map(int, entry_id.split("-"))
    if sequence:
        return f"{milliseconds}-{sequence - 1}"
    return f"{milliseconds - 1}-{_LARGEST_SEQUENCE}"


def _just_after(entry_id: str) -> str:
    milliseconds, sequence = map(int, entry_id.split("-"))
    return f"{milliseconds}-{sequence + 1}"


def _is_due(deliveries: int, idle_milliseconds: int) -> bool:
    return deliveries < QUICK_ATTEMPTS or idle_milliseconds >= DAILY_WAIT_MILLISECONDS


def _read_event(fields: _Fields) -> DocumentIngested:
    """Return the event, or raise `ValueError` or `KeyError` if it never will be."""
    if fields[b"event_type"] != EVENT_TYPE.encode():
        msg = "unknown event type"
        raise ValueError(msg)
    payload = fields[b"payload"]
    body = json.loads(payload)
    if isinstance(body, dict):
        version = body.get("schema_version", _SCHEMA_VERSION)
        if version != _SCHEMA_VERSION:
            raise _UnknownSchemaVersionError
    return DocumentIngested.model_validate_json(payload)


class StreamConsumer:
    """One consumer of the group `retrieval`, one entry at a time."""

    def __init__(
        self,
        client: redis.Redis,
        index: IndexDocument,
        reporter: IndexingReporter,
        sleep: Callable[[float], None] = time.sleep,
        block_milliseconds: int = _BLOCK_MILLISECONDS,
    ) -> None:
        """Take the client, the use case each event goes to, and who is told."""
        self._client = client
        self._index = index
        self._reporter = reporter
        self._sleep = sleep
        self._block_milliseconds = block_milliseconds
        self._waiting = False

    def run_once(self, *, retry_waiting: bool = False) -> bool:
        """Try the pending entries that are due, then the new ones, and return.

        Each is tried once. With `retry_waiting`, those waiting for their next day
        are due too. `True` means at least one entry failed. A Redis failure raises.
        """
        return self._cycle(pending=True, block=None, retry_waiting=retry_waiting)

    def run_forever(self) -> None:
        """Consume until the process is stopped, waiting longer after failures."""
        pending = True
        wait = _FIRST_WAIT_SECONDS
        while True:
            try:
                failed = self._cycle(pending, self._block_milliseconds)
            except RedisError as error:
                _log.error("redis failed", extra={"error": type(error).__name__})
                failed = True
            if failed:
                self._sleep(wait)
                wait = min(wait * 2, _LONGEST_WAIT_SECONDS)
            else:
                wait = _FIRST_WAIT_SECONDS
            pending = failed or self._waiting

    def _cycle(
        self, pending: bool, block: int | None, *, retry_waiting: bool = False
    ) -> bool:
        """Handle what there is to handle; say if anything failed.

        Reads of new entries block only while nothing has failed, so that a
        failed cycle ends once the stream is drained.
        """
        failed = False
        try:
            if pending:
                self._ensure_group()
                failed = self._retry_pending(retry_waiting)
            while entry := self._read(">", None if failed else block):
                failed |= not self._handle(*entry, attempt=1)
        except _AllowanceSpentError:
            _log.error("the day's allowance is spent, stopping")
            return True
        return failed

    def _retry_pending(self, retry_waiting: bool) -> bool:
        """Try each pending entry that is due; say if any failed."""
        failed = False
        self._waiting = False
        for entry_id, deliveries, idle in self._pending():
            if not (retry_waiting or _is_due(deliveries, idle)):
                self._waiting = True
                continue
            if deliveries >= QUICK_ATTEMPTS and self._put_off(entry_id):
                failed = True
                continue
            entry = self._read(_just_before(entry_id), None)
            if entry is not None and entry[0] == entry_id:
                failed |= not self._handle(*entry, attempt=deliveries + 1)
        return failed

    def _put_off(self, entry_id: str) -> bool:
        """Leave the entry for tomorrow, uncounted, if trying it would be no use.

        For what is not the document's fault: a newer producer, or an index that does
        not answer. `XRANGE` looks without counting a delivery, and `XCLAIM` with
        `JUSTID` starts the wait again. Upstash refuses to set the count itself.
        """
        found: list[tuple[bytes, _Fields]] = self._client.xrange(  # type: ignore[assignment]
            STREAM_NAME, min=entry_id, max=entry_id
        )
        if not found:
            return False
        [(_, fields)] = found
        try:
            event = _read_event(fields)
            self._index.is_indexed(DocumentId(event.document_id))
        except KeyError, ValueError, RecursionError:
            return False
        except Exception as error:
            _log.error(
                "entry put off, not counted",
                extra={"entry_id": entry_id, "error": type(error).__name__},
            )
            self._client.xclaim(
                STREAM_NAME, GROUP_NAME, CONSUMER_NAME, 0, [entry_id], justid=True
            )
            return True
        return False

    def _pending(self) -> list[tuple[str, int, int]]:
        """List the pending entries: id, times delivered, milliseconds since.

        Redis keeps the count. A read of a pending entry adds one to it.
        """
        found: list[tuple[str, int, int]] = []
        first = "-"
        while True:
            page: _PendingPage = self._client.xpending_range(  # type: ignore[assignment]
                STREAM_NAME, GROUP_NAME, first, "+", _PENDING_PAGE, CONSUMER_NAME
            )
            if not page:
                return found
            found += [
                (
                    entry["message_id"].decode(),
                    entry["times_delivered"],
                    entry["time_since_delivered"],
                )
                for entry in page
            ]
            first = _just_after(found[-1][0])

    def _ensure_group(self) -> None:
        """Create the group and the stream, from the first entry."""
        try:
            self._client.xgroup_create(STREAM_NAME, GROUP_NAME, id="0", mkstream=True)
        except ResponseError as error:
            if not str(error).startswith("BUSYGROUP"):
                raise

    def _read(self, after: str, block: int | None) -> tuple[str, _Fields] | None:
        """Read one entry: a pending one after `after`, or a new one for `>`."""
        reply: _Reply = self._client.xreadgroup(  # type: ignore[assignment]
            GROUP_NAME, CONSUMER_NAME, {STREAM_NAME: after}, count=1, block=block
        )
        for _, entries in reply or []:
            for entry_id, fields in entries:
                return entry_id.decode(), fields
        return None

    def _handle(self, entry_id: str, fields: _Fields, attempt: int) -> bool:
        """Deal with one entry; `False` means it failed.

        It is then pending, unless this was its last attempt.
        """
        context: dict[str, object] = {"entry_id": entry_id, "attempt": attempt}
        if not fields:
            _log.error("pending entry lost, the stream trimmed it", extra=context)
            self._acknowledge(entry_id)
            return True
        try:
            event = _read_event(fields)
        except _UnknownSchemaVersionError:
            _log.error("unknown schema_version, entry left pending", extra=context)
            return False
        except KeyError, ValueError, RecursionError:
            _log.error("unreadable entry discarded", extra=context)
            self._acknowledge(entry_id)
            return True
        context["document_id"] = str(event.document_id)
        document_id = DocumentId(event.document_id)
        # A run that was killed halfway, by its size or its time, reaches no `except`.
        if attempt > LAST_ATTEMPT:
            return self._give_up(entry_id, document_id, context)
        try:
            outcome = self._index.execute(
                document_id,
                CollectionId(event.collection_id),
                ContentHash(event.content_hash),
                DocumentMetadata(
                    source_library=event.metadata.source_library,
                    doc_type=event.metadata.doc_type,
                    library_version=event.metadata.library_version,
                    source_url=event.metadata.source_url,
                ),
            )
        # Whatever a port raises, the entry is delivered again. Only the class is
        # logged: an exception's text can carry a URL or a credential.
        except Exception as error:
            context["error"] = type(error).__name__
            _log.error("indexing failed", extra=context)
            if attempt >= LAST_ATTEMPT:
                self._give_up(entry_id, document_id, context)
            if (
                isinstance(error, AnswerUnavailable)
                and error.reason is UnavailableReason.ALLOWANCE_SPENT
            ):
                raise _AllowanceSpentError from None
            return False
        context["outcome"] = outcome.name.lower()
        try:
            self._report(document_id, outcome)
        except Exception as error:
            context["error"] = type(error).__name__
            _log.error("reporting failed, entry left pending", extra=context)
            return False
        self._acknowledge(entry_id)
        _log.info("entry handled", extra=context)
        return True

    def _give_up(
        self,
        entry_id: str,
        document_id: DocumentId,
        context: dict[str, object],
    ) -> bool:
        """Report the document as failed and drop its entry; pending if that fails.

        `True` means that it turned out to be indexed, and is now reported so.

        An earlier attempt may have indexed it without managing to say so, and
        ingestion keeps the first report it gets. So the index is asked first.
        """
        try:
            indexed = self._index.is_indexed(document_id)
        except Exception as error:
            context["error"] = type(error).__name__
            _log.error("the index does not answer, entry left pending", extra=context)
            return False
        try:
            if indexed:
                self._reporter.indexed(document_id)
            else:
                self._reporter.failed(document_id, GAVE_UP)
        except Exception as error:
            context["error"] = type(error).__name__
            _log.error("reporting failed, entry left pending", extra=context)
            return False
        self._acknowledge(entry_id)
        if indexed:
            _log.info("already indexed, reported late", extra=context)
        else:
            _log.error("gave up on the document", extra=context)
        return indexed

    def _report(self, document_id: DocumentId, outcome: IndexOutcome) -> None:
        reason = _FAILURE_REASONS[outcome]
        if reason is None:
            self._reporter.indexed(document_id)
        else:
            self._reporter.failed(document_id, reason)

    def _acknowledge(self, entry_id: str) -> None:
        self._client.xack(STREAM_NAME, GROUP_NAME, entry_id)
