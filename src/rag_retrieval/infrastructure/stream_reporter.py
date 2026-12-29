"""`RedisIndexingReporter`: what became of each document, on `documents.indexing`.

The wire's shape and the stream's name are the contracts package's (its ADR
0012); the bound is retrieval ADR 0013.
"""

import redis
from rag_contracts.events import (
    INDEXED_EVENT_TYPE,
    INDEXING_FAILED_EVENT_TYPE,
    RESULT_STREAM_NAME,
    DocumentIndexed,
    DocumentIndexingFailed,
)

from rag_retrieval.domain.values import DocumentId

# Approximate: Redis keeps at least this many entries.
RESULT_STREAM_MAXLEN = 100_000


class RedisIndexingReporter:
    """One `XADD` per report, with no retry: a failure raises."""

    def __init__(self, client: redis.Redis) -> None:
        """Take the client; its timeouts are the caller's."""
        self._client = client

    def indexed(self, document_id: DocumentId) -> None:
        """Publish `DocumentIndexed`."""
        event = DocumentIndexed(document_id=document_id.value)
        self._publish(INDEXED_EVENT_TYPE, event.model_dump_json())

    def failed(self, document_id: DocumentId, reason: str) -> None:
        """Publish `DocumentIndexingFailed`."""
        event = DocumentIndexingFailed(document_id=document_id.value, reason=reason)
        self._publish(INDEXING_FAILED_EVENT_TYPE, event.model_dump_json())

    def _publish(self, event_type: str, payload: str) -> None:
        self._client.xadd(
            RESULT_STREAM_NAME,
            {"event_type": event_type, "payload": payload},
            maxlen=RESULT_STREAM_MAXLEN,
            approximate=True,
        )
