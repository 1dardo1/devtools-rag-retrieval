"""The limits of the public endpoint (ADR 0014), with an injected clock."""

import asyncio
import logging
import threading
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fakes import InMemoryVectorStore, LengthEmbeddings, RecordingLLM
from fastapi.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send

from rag_retrieval.api.app import create_app
from rag_retrieval.api.body_limit import BodyLimit
from rag_retrieval.application.answer_query import AnswerQuery
from rag_retrieval.domain.values import CollectionId, Embedding


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2027, 1, 1, 12, 0, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def pass_seconds(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class _Embeddings(LengthEmbeddings):
    """Runs what a test puts here while a question is being answered."""

    def __init__(self) -> None:
        self.meanwhile: Callable[[], None] = lambda: None

    def embed_question(self, question: str) -> Embedding:
        self.meanwhile()
        return super().embed_question(question)


def _client(clock: _Clock, embeddings: LengthEmbeddings | None = None) -> TestClient:
    answer_query = AnswerQuery(
        embeddings or LengthEmbeddings(), InMemoryVectorStore(), RecordingLLM(), 5
    )
    return TestClient(create_app(answer_query, CollectionId(uuid.UUID(int=1)), clock))


def _ask(client: TestClient, question: str = "q") -> tuple[int, str | None, str]:
    response = client.post("/query", json={"question": question})
    body = response.json()
    return (
        response.status_code,
        response.headers.get("Retry-After"),
        body.get("code", ""),
    )


def test_a_sixth_question_within_a_minute_is_refused_until_one_ages_out(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="rag_retrieval")
    clock = _Clock()
    client = _client(clock)
    for _ in range(5):
        assert _ask(client)[0] == 200
        clock.pass_seconds(10)

    assert _ask(client) == (429, "10", "too_many_questions")
    assert vars(caplog.records[-1])["status"] == 429
    clock.pass_seconds(9.5)
    assert _ask(client) == (429, "1", "too_many_questions")
    clock.pass_seconds(0.5)
    assert _ask(client)[0] == 200


def test_the_hundred_and_first_question_of_a_day_is_refused_until_midnight() -> None:
    clock = _Clock()
    client = _client(clock)
    for _ in range(100):
        clock.pass_seconds(12)
        assert _ask(client)[0] == 200
    clock.pass_seconds(60)

    # 12:00:00 and 1260 seconds later is 12:21:00.
    assert _ask(client) == (429, str(11 * 3600 + 39 * 60), "too_many_questions")
    clock.now = datetime(2027, 1, 2, tzinfo=UTC)
    assert _ask(client)[0] == 200


def test_what_is_not_accepted_does_not_count() -> None:
    client = _client(_Clock())
    for _ in range(10):
        assert _ask(client, "")[0] == 422

    assert [_ask(client)[0] for _ in range(6)] == [200] * 5 + [429]


@pytest.fixture
def held() -> Iterator[tuple[TestClient, threading.Event, _Embeddings]]:
    embeddings = _Embeddings()
    release = threading.Event()
    yield _client(_Clock(), embeddings), release, embeddings
    release.set()


def test_a_third_question_in_progress_is_refused_and_does_not_count(
    held: tuple[TestClient, threading.Event, _Embeddings],
) -> None:
    client, release, embeddings = held
    started = threading.Semaphore(0)

    def wait() -> None:
        started.release()
        release.wait(timeout=10)

    embeddings.meanwhile = wait
    with ThreadPoolExecutor(2) as pool:
        first, second = pool.submit(_ask, client), pool.submit(_ask, client)
        assert started.acquire(timeout=10)
        assert started.acquire(timeout=10)

        assert _ask(client) == (503, None, "busy")

        release.set()
        assert first.result()[0] == second.result()[0] == 200
    # Two of the five have been accepted, so three more are.
    assert [_ask(client)[0] for _ in range(4)] == [200] * 3 + [429]


def test_a_question_that_failed_frees_its_place() -> None:
    embeddings = _Embeddings()
    client = _client(_Clock(), embeddings)

    def fail() -> None:
        raise RuntimeError

    embeddings.meanwhile = fail

    assert [_ask(client)[0] for _ in range(3)] == [500] * 3


def test_a_body_over_4_kb_is_refused_and_one_of_4_kb_is_read() -> None:
    client = _client(_Clock())
    body = b'{"question": "q"}'

    headers = {"Content-Type": "application/json"}

    at = client.post("/query", content=body.ljust(4096), headers=headers)
    over = client.post("/query", content=body.ljust(4097), headers=headers)

    assert at.status_code == 200
    assert over.status_code == 413
    assert over.json()["code"] == "request_too_large"


def _call(
    headers: list[tuple[bytes, bytes]], messages: list[Message], kind: str = "http"
) -> tuple[list[Message], list[Message], int]:
    """Send `messages` through the cap, and return what each side received."""
    received: list[Message] = []
    sent: list[Message] = []
    reads = 0

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            received.append(await receive())
            received.append(await receive())

    async def receive() -> Message:
        nonlocal reads
        reads += 1
        return messages.pop(0)

    async def send(message: Message) -> None:
        sent.append(message)

    scope = {"type": kind, "headers": headers}
    asyncio.run(BodyLimit(app, max_bytes=4)(scope, receive, send))
    return received, sent, reads


def _chunk(body: bytes, *, more: bool) -> Message:
    return {"type": "http.request", "body": body, "more_body": more}


def test_a_declared_length_over_the_cap_is_refused_unread() -> None:
    received, sent, reads = _call([(b"content-length", b"5")], [])

    assert (received, reads, sent[0]["status"]) == ([], 0, 413)


def test_an_undeclared_length_is_cut_off_at_the_cap() -> None:
    chunks = [
        _chunk(b"abc", more=True),
        _chunk(b"de", more=True),
        _chunk(b"f", more=False),
    ]

    received, sent, reads = _call([], chunks)

    assert (received, reads, sent[0]["status"]) == ([], 2, 413)


def test_a_body_within_the_cap_reaches_the_app_whole() -> None:
    disconnect: Message = {"type": "http.disconnect"}
    chunks = [_chunk(b"ab", more=True), _chunk(b"cd", more=False), disconnect]

    received, sent, _ = _call([(b"content-length", b"4")], chunks)

    assert received == [_chunk(b"abcd", more=False), disconnect]
    assert sent == []


def test_a_client_that_leaves_while_sending_is_not_answered() -> None:
    chunks = [_chunk(b"ab", more=True), {"type": "http.disconnect"}]

    received, sent, _ = _call([], chunks)

    assert (received, sent) == ([], [])


def test_a_body_that_does_not_arrive_in_time_is_given_up_on() -> None:
    sent: list[Message] = []
    reached: list[Scope] = []
    first = [_chunk(b"a", more=True)]

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        reached.append(scope)

    async def receive() -> Message:
        if first:
            return first.pop()
        await asyncio.sleep(30)  # The rest never comes.
        raise AssertionError

    async def send(message: Message) -> None:
        sent.append(message)

    guarded = BodyLimit(app, max_bytes=4, deadline_seconds=0.05)
    asyncio.run(guarded({"type": "http", "headers": []}, receive, send))

    assert not reached
    assert sent[0]["status"] == 408
    assert (b"connection", b"close") in sent[0]["headers"]
    assert b'"code":"request_timeout"' in sent[1]["body"]


def test_what_is_not_a_request_passes_through() -> None:
    received, sent, reads = _call([], [], kind="lifespan")

    assert (received, sent, reads) == ([], [], 0)
