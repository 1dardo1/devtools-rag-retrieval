"""A store that forgets each document at the instant it was given. ADR 0017.

It lives in the process: a restart forgets everything sooner. Nothing is written
to disk. The search is by meaning alone, over one document at a time.
"""

import math
import threading
from array import array
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial

from rag_retrieval.domain.entities import Chunk, IndexedDocument, RetrievedChunk
from rag_retrieval.domain.values import DocumentId, Embedding, Query


@dataclass(frozen=True, slots=True)
class _Held:
    document: IndexedDocument
    chunks: tuple[tuple[Chunk, array[float]], ...]
    until: datetime


def _on_a_timer(seconds: float, action: Callable[[], None]) -> None:
    timer = threading.Timer(seconds, action)
    # A document waiting to be forgotten does not keep the process alive.
    timer.daemon = True
    timer.start()


class MemoryVectorStore:
    """A `TemporaryStore`. Safe to share between threads."""

    def __init__(
        self,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        schedule: Callable[[float, Callable[[], None]], None] = _on_a_timer,
    ) -> None:
        """Take the clock, and how to run something after some seconds."""
        self._now = now
        self._schedule = schedule
        self._lock = threading.Lock()
        self._held: dict[DocumentId, _Held] = {}
        self._waiting = False

    def contains(self, document_id: DocumentId) -> bool:
        """Say whether the document is still held."""
        return any(held.document.document_id == document_id for held in self._current())

    def keep(
        self,
        document: IndexedDocument,
        chunks: Sequence[Chunk],
        embeddings: Sequence[Embedding],
        until: datetime,
    ) -> None:
        """Hold the document until then; if it has passed, not at all."""
        vectors = [_unit(embedding) for embedding in embeddings]
        held = _Held(document, tuple(zip(chunks, vectors, strict=True)), until)
        with self._lock:
            self._held[document.document_id] = held
        self._forget()

    def search(
        self, query: Query, embedding: Embedding, limit: int
    ) -> Sequence[RetrievedChunk]:
        """Return the chunks of the query's collection closest in meaning."""
        asked = _unit(embedding)
        found = [
            RetrievedChunk(chunk, held.document.metadata, math.sumprod(asked, vector))
            for held in self._current()
            if held.document.collection_id == query.collection_id
            for chunk, vector in held.chunks
        ]
        return sorted(found, key=lambda hit: hit.score, reverse=True)[:limit]

    def _current(self) -> Sequence[_Held]:
        """Forget what is over, in case the timer is late, and return the rest."""
        with self._lock:
            self._drop()
            return list(self._held.values())

    def _drop(self) -> None:
        now = self._now()
        self._held = {key: held for key, held in self._held.items() if held.until > now}

    def _forget(self, *, woken: bool = False) -> None:
        """Forget what is over, and wake up again for what is not.

        A timer can be early by the wall clock, so one alone is not relied on.
        """
        with self._lock:
            self._waiting = self._waiting and not woken
            self._drop()
            if self._held and not self._waiting:
                self._waiting = True
                first = min(held.until for held in self._held.values())
                seconds = (first - self._now()).total_seconds()
                self._schedule(max(seconds, 0.0), partial(self._forget, woken=True))


def _unit(embedding: Embedding) -> array[float]:
    """Return the vector with length 1, in 4 bytes a number."""
    length = math.hypot(*embedding.values) or 1.0
    return array("f", (value / length for value in embedding.values))
