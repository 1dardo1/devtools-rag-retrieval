"""`python -m rag_retrieval.consumer`: settings, what it wires, exit status."""

import hashlib
import json
import logging
import runpy
import sys
import threading
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import cast
from uuid import uuid4

import pytest
import redis
from fakes import InMemoryVectorStore, LengthEmbeddings, RecordingReporter
from qdrant_client import QdrantClient
from rag_contracts.events import (
    EVENT_TYPE,
    INDEXED_EVENT_TYPE,
    RESULT_STREAM_NAME,
    STREAM_NAME,
    DocumentIngested,
)

from rag_retrieval.consumer import main
from rag_retrieval.domain.values import DocumentId, Embedding
from rag_retrieval.infrastructure.qdrant_store import QdrantVectorStore

_CONTENT = b"# Retries\n\nThe client retries three times.\n"


@pytest.fixture(autouse=True)
def environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A configured environment; the command's log handler is removed after."""
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.setenv("INGESTION_BASE_URL", "http://127.0.0.1:1")
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


@pytest.fixture
def providers(monkeypatch: pytest.MonkeyPatch) -> None:
    """What the command needs to build its own adapters."""
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "account")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "hunter2")
    monkeypatch.setenv("QDRANT_URL", "http://127.0.0.1:1")
    monkeypatch.delenv("QDRANT_API_KEY", raising=False)


class _Content(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Length", str(len(_CONTENT)))
        self.end_headers()
        self.wfile.write(_CONTENT)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def ingestion() -> Iterator[str]:
    """A local stand-in for ingestion's content route."""
    with ThreadingHTTPServer(("127.0.0.1", 0), _Content) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{server.server_port}"
        server.shutdown()


class _FixedEmbeddings:
    def embed_passages(self, texts: Sequence[str]) -> Sequence[Embedding]:
        return [self.embed_question(text) for text in texts]

    def embed_question(self, question: str) -> Embedding:
        return Embedding((1.0,) * 1024)


def _lines(capsys: pytest.CaptureFixture[str]) -> list[dict[str, object]]:
    return [json.loads(line) for line in capsys.readouterr().out.splitlines()]


def _ports() -> tuple[LengthEmbeddings, InMemoryVectorStore, RecordingReporter]:
    return LengthEmbeddings(), InMemoryVectorStore(), RecordingReporter()


@pytest.mark.integration
def test_once_drains_the_stream_and_succeeds(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    client: redis.Redis,
    redis_url: str,
) -> None:
    monkeypatch.setenv("REDIS_URL", redis_url)
    client.xadd(STREAM_NAME, {"event_type": "SomethingElse", "payload": "{}"})

    assert main(["--once"], _ports()) == 0

    assert [line["message"] for line in _lines(capsys)] == [
        "unreadable entry discarded"
    ]


@pytest.mark.integration
def test_once_fails_when_it_leaves_an_entry_pending(
    monkeypatch: pytest.MonkeyPatch, client: redis.Redis, redis_url: str
) -> None:
    monkeypatch.setenv("REDIS_URL", redis_url)
    fields = {"event_type": EVENT_TYPE, "payload": '{"schema_version": 2}'}
    client.xadd(STREAM_NAME, fields)  # type: ignore[arg-type]

    assert main(["--once"], _ports()) == 1


@pytest.mark.integration
def test_retry_waiting_reaches_the_consumer(
    monkeypatch: pytest.MonkeyPatch, client: redis.Redis, redis_url: str
) -> None:
    monkeypatch.setenv("REDIS_URL", redis_url)
    asked: list[bool] = []
    monkeypatch.setattr(
        "rag_retrieval.infrastructure.stream_consumer.StreamConsumer.run_once",
        lambda _, *, retry_waiting: asked.append(retry_waiting),
    )

    assert main(["--once"], _ports()) == 0
    assert main(["--once", "--retry-waiting"], _ports()) == 0

    assert asked == [False, True]


def test_retry_waiting_needs_once() -> None:
    with pytest.raises(SystemExit) as stopped:
        main(["--retry-waiting"], _ports())

    assert stopped.value.code == 2


def test_once_fails_without_saying_why_when_redis_cannot_be_reached(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("REDIS_URL", "redis://:hunter2@127.0.0.1:1/0")

    assert main(["--once"], _ports()) == 1

    [line] = _lines(capsys)
    assert line["context"] == {"error": "ConnectionError"}
    assert "hunter2" not in json.dumps(line)


@pytest.mark.parametrize(
    "name", ["CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN", "QDRANT_URL"]
)
def test_run_as_a_command_a_missing_provider_setting_stops_it(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    providers: None,
    name: str,
) -> None:
    monkeypatch.delenv(name)
    monkeypatch.setattr(sys, "argv", ["consumer", "--once"])
    monkeypatch.delitem(sys.modules, "rag_retrieval.consumer")

    with pytest.raises(SystemExit) as stopped:
        runpy.run_module("rag_retrieval.consumer", run_name="__main__")

    assert stopped.value.code == 2
    [line] = _lines(capsys)
    assert line["context"] == {"settings": [name]}


@pytest.mark.parametrize(
    ("name", "value"),
    [("CLOUDFLARE_API_TOKEN", "hunter2 spaced"), ("QDRANT_URL", "ftp://hunter2")],
)
def test_an_unusable_provider_setting_is_refused_without_repeating_it(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    providers: None,
    name: str,
    value: str,
) -> None:
    monkeypatch.setenv(name, value)

    assert main(["--once"]) == 2

    assert "hunter2" not in capsys.readouterr().out


def test_an_unreachable_vector_store_fails_the_run_without_saying_where(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    providers: None,
) -> None:
    monkeypatch.setenv("QDRANT_URL", "http://hunter2@127.0.0.1:1")

    assert main(["--once"]) == 1

    [line] = [one for one in _lines(capsys) if one["level"] == "ERROR"]
    assert line["context"] == {"error": "ResponseHandlingException"}
    assert "hunter2" not in json.dumps(line)


@pytest.mark.integration
def test_the_command_wires_the_real_adapters_and_indexes_a_document(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    providers: None,
    client: redis.Redis,
    redis_url: str,
    qdrant_url: str,
    ingestion: str,
) -> None:
    """Everything real but the model, which would cost allowance to call."""
    monkeypatch.setenv("REDIS_URL", redis_url)
    monkeypatch.setenv("QDRANT_URL", qdrant_url)
    monkeypatch.setenv("INGESTION_BASE_URL", ingestion)
    built: list[tuple[str, str]] = []

    def embeddings(account: str, token: str) -> _FixedEmbeddings:
        built.append((account, token))
        return _FixedEmbeddings()

    monkeypatch.setattr("rag_retrieval.consumer.CloudflareEmbeddings", embeddings)
    event = DocumentIngested.model_validate(
        {
            "document_id": uuid4(),
            "collection_id": uuid4(),
            "content_hash": hashlib.sha256(_CONTENT).hexdigest(),
            "metadata": {"source_library": "fastapi", "doc_type": "guide"},
            "occurred_at": datetime.now(UTC),
        }
    )
    fields = {"event_type": EVENT_TYPE, "payload": event.model_dump_json()}
    client.xadd(STREAM_NAME, fields)  # type: ignore[arg-type]

    assert main(["--once"]) == 0

    assert built == [("account", "hunter2")]
    qdrant = QdrantClient(url=qdrant_url)
    store = QdrantVectorStore(qdrant, "chunks-cloudflare-bge-m3")
    assert store.contains(DocumentId(event.document_id))
    qdrant.delete_collection("chunks-cloudflare-bge-m3")
    qdrant.close()
    reports = cast(
        "list[tuple[bytes, dict[bytes, bytes]]]", client.xrange(RESULT_STREAM_NAME)
    )
    [(_, report)] = reports
    assert report[b"event_type"] == INDEXED_EVENT_TYPE.encode()
    out = capsys.readouterr().out
    assert qdrant_url not in out
    assert "hunter2" not in out


@pytest.mark.parametrize("name", ["REDIS_URL", "INGESTION_BASE_URL"])
def test_a_missing_setting_is_named(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    monkeypatch.delenv(name)

    assert main(["--once"], _ports()) == 2

    [line] = _lines(capsys)
    assert line["context"] == {"settings": [name]}


@pytest.mark.parametrize(
    ("name", "value"),
    [("REDIS_URL", "hunter2"), ("INGESTION_BASE_URL", "file:///hunter2")],
)
def test_a_setting_that_is_not_a_url_is_refused_without_repeating_it(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    name: str,
    value: str,
) -> None:
    monkeypatch.setenv(name, value)

    assert main(["--once"], _ports()) == 2

    assert "hunter2" not in capsys.readouterr().out


def test_without_once_the_command_keeps_consuming(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ran: list[bool] = []
    monkeypatch.setattr(
        "rag_retrieval.infrastructure.stream_consumer.StreamConsumer.run_forever",
        lambda _: ran.append(True),
    )

    assert main([], _ports()) == 0
    assert ran == [True]


def test_every_empty_or_missing_setting_is_named_at_once(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    providers: None,
) -> None:
    """A workflow passes a secret that does not exist as an empty value."""
    for name in ("REDIS_URL", "CLOUDFLARE_API_TOKEN", "QDRANT_URL"):
        monkeypatch.setenv(name, "")
    monkeypatch.delenv("INGESTION_BASE_URL")

    assert main(["--once"]) == 2

    [line] = _lines(capsys)
    assert line["context"] == {
        "settings": [
            "REDIS_URL",
            "INGESTION_BASE_URL",
            "CLOUDFLARE_API_TOKEN",
            "QDRANT_URL",
        ]
    }
