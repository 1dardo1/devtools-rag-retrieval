"""The store of uploaded documents, which forgets at midnight UTC."""

import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from rag_retrieval.domain.entities import Chunk, IndexedDocument
from rag_retrieval.domain.ports import TemporaryStore
from rag_retrieval.domain.values import (
    CollectionId,
    ContentHash,
    DocumentId,
    DocumentMetadata,
    Embedding,
    Query,
)
from rag_retrieval.infrastructure.memory_store import MemoryVectorStore


class _Time:
    def __init__(self) -> None:
        self.now = datetime(2027, 1, 1, 23, 0, tzinfo=UTC)
        self.scheduled: list[tuple[float, Callable[[], None]]] = []

    def __call__(self) -> datetime:
        return self.now

    def schedule(self, seconds: float, action: Callable[[], None]) -> None:
        self.scheduled.append((seconds, action))


_MIDNIGHT = datetime(2027, 1, 2, tzinfo=UTC)


def _put(
    store: TemporaryStore,
    until: datetime = _MIDNIGHT,
    **texts: tuple[float, float],
) -> uuid.UUID:
    identity = uuid.uuid4()
    document = IndexedDocument(
        DocumentId(identity),
        CollectionId(identity),
        ContentHash("0" * 64),
        DocumentMetadata("your document", "upload"),
        len(texts),
    )
    chunks = [
        Chunk(document.document_id, at, text.replace("_", " "))
        for at, text in enumerate(texts)
    ]
    embeddings = [Embedding(vector) for vector in texts.values()]
    store.keep(document, chunks, embeddings, until)
    return identity


def _count(store: MemoryVectorStore) -> int:
    """Look inside: asking the store would make it forget."""
    return len(store._held)


def _found(store: TemporaryStore, identity: uuid.UUID, limit: int = 5) -> list[str]:
    query = Query("?", CollectionId(identity))
    hits = store.search(query, Embedding((1.0, 0.0)), limit)
    return [hit.chunk.text for hit in hits]


def test_only_the_document_asked_about_is_searched_the_closest_first() -> None:
    store = MemoryVectorStore(_Time(), _Time().schedule)
    # Closeness is of direction: a longer vector is not a closer one.
    mine = _put(store, far=(0.0, 9.0), near=(0.5, 0.0), between=(5.0, 5.0))
    _put(store, of_someone_else=(1.0, 0.0))

    assert _found(store, mine) == ["near", "between", "far"]
    assert _found(store, mine, limit=1) == ["near"]
    assert _found(store, uuid.uuid4()) == []


def test_a_vector_of_zeros_is_close_to_nothing() -> None:
    store = MemoryVectorStore(_Time(), _Time().schedule)

    assert _found(store, _put(store, zeros=(0.0, 0.0), near=(1.0, 0.0))) == [
        "near",
        "zeros",
    ]


def test_a_document_is_forgotten_at_midnight_without_being_asked_for() -> None:
    clock = _Time()
    store = MemoryVectorStore(clock, clock.schedule)
    old = _put(store, text=(1.0, 0.0))
    [(seconds, forget)] = clock.scheduled
    assert seconds == 3600
    assert store.contains(DocumentId(old))

    clock.now += timedelta(hours=1)
    new = _put(store, clock.now + timedelta(days=1), text=(1.0, 0.0))
    forget()

    assert _count(store) == 1
    assert store.contains(DocumentId(new))


def test_a_late_timer_does_not_keep_a_document() -> None:
    clock = _Time()
    store = MemoryVectorStore(clock, clock.schedule)
    old = _put(store, text=(1.0, 0.0))

    clock.now += timedelta(hours=1)

    assert not store.contains(DocumentId(old))
    assert _found(store, old) == []


def test_the_timer_is_real_unless_told_otherwise() -> None:
    almost = datetime(2027, 1, 1, 23, 59, 59, 990_000, tzinfo=UTC)
    started = time.monotonic()
    store = MemoryVectorStore(
        lambda: almost + timedelta(seconds=time.monotonic() - started)
    )
    _put(store, text=(1.0, 0.0))

    deadline = time.monotonic() + 5
    while _count(store) and time.monotonic() < deadline:
        time.sleep(0.01)

    assert _count(store) == 0


def test_a_timer_that_is_early_is_set_again() -> None:
    clock = _Time()
    store = MemoryVectorStore(clock, clock.schedule)
    _put(store, text=(1.0, 0.0))
    _put(store, text=(1.0, 0.0))
    [(_, forget)] = clock.scheduled

    clock.now = _MIDNIGHT - timedelta(seconds=2)
    forget()
    [_, (seconds, forget)] = clock.scheduled
    assert (seconds, _count(store)) == (2, 2)

    clock.now = _MIDNIGHT
    forget()
    assert (len(clock.scheduled), _count(store)) == (2, 0)


def test_a_document_whose_time_has_passed_is_never_held() -> None:
    clock = _Time()
    store = MemoryVectorStore(clock, clock.schedule)

    _put(store, clock.now, text=(1.0, 0.0))

    assert (len(clock.scheduled), _count(store)) == (0, 0)
