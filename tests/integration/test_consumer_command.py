"""`python -m rag_retrieval.consumer`: settings, what it wires, exit status."""

import json
import logging
import runpy
import sys
from collections.abc import Iterator

import pytest
import redis
from fakes import InMemoryVectorStore, LengthEmbeddings, RecordingReporter
from rag_contracts.events import EVENT_TYPE, STREAM_NAME

from rag_retrieval.consumer import main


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


def test_once_fails_without_saying_why_when_redis_cannot_be_reached(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("REDIS_URL", "redis://:hunter2@127.0.0.1:1/0")

    assert main(["--once"], _ports()) == 1

    [line] = _lines(capsys)
    assert line["context"] == {"error": "ConnectionError"}
    assert "hunter2" not in json.dumps(line)


def test_without_model_adapters_the_command_refuses_to_consume(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["consumer", "--once"])
    monkeypatch.delitem(sys.modules, "rag_retrieval.consumer")

    with pytest.raises(SystemExit) as stopped:
        runpy.run_module("rag_retrieval.consumer", run_name="__main__")

    assert stopped.value.code == 2
    [line] = _lines(capsys)
    assert "no embedding provider or vector store" in str(line["message"])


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
