"""`python -m rag_retrieval.main`: settings, what it wires, exit status."""

import json
import logging
import runpy
import sys
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
import uvicorn
from fastapi import FastAPI

from rag_retrieval.application.answer_query import AnswerQuery
from rag_retrieval.infrastructure.cloudflare_embeddings import CloudflareEmbeddings
from rag_retrieval.infrastructure.ollama_embeddings import OllamaEmbeddings
from rag_retrieval.infrastructure.question_rewriter import ModelQuestionRewriter
from rag_retrieval.main import main

_COLLECTION = str(uuid.UUID(int=1))


@pytest.fixture(autouse=True)
def environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A configured environment; the command's log handler is removed after."""
    for name, value in {
        "QUERY_COLLECTION_ID": _COLLECTION,
        "EMBEDDING_PROVIDER": "ollama",
        "OLLAMA_URL": "http://127.0.0.1:1",
        "CLOUDFLARE_ACCOUNT_ID": "account",
        "CLOUDFLARE_API_TOKEN": "hunter2",
        "QDRANT_URL": "http://127.0.0.1:1",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("QDRANT_API_KEY", raising=False)
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


class _Server:
    def __init__(self) -> None:
        self.served: list[tuple[FastAPI, dict[str, Any]]] = []

    def __call__(self, app: FastAPI, **options: Any) -> None:
        self.served.append((app, options))


def _said(capsys: pytest.CaptureFixture[str]) -> str:
    out = capsys.readouterr().out
    for line in out.splitlines():
        json.loads(line)
    return out


def test_it_serves_the_api_and_logs_no_client_address() -> None:
    server = _Server()

    assert main(["--host", "0.0.0.0", "--port", "9000"], serve=server) == 0  # noqa: S104

    [(app, options)] = server.served
    assert {"/health", "/query"} <= set(app.openapi()["paths"])
    assert options == {
        "host": "0.0.0.0",  # noqa: S104
        "port": 9000,
        "log_config": None,
        "access_log": False,
        "limit_concurrency": 100,
    }


def test_it_listens_on_this_machine_unless_told_otherwise() -> None:
    server = _Server()

    main([], serve=server)

    [(_, options)] = server.served
    assert (options["host"], options["port"]) == ("127.0.0.1", 8000)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("QUERY_COLLECTION_ID", None),
        ("QUERY_COLLECTION_ID", "not-a-uuid"),
        ("EMBEDDING_PROVIDER", "other"),
        ("OLLAMA_URL", None),
        ("CLOUDFLARE_API_TOKEN", None),
        ("QDRANT_URL", None),
    ],
)
def test_a_missing_or_invalid_setting_is_named_and_stops_it(
    name: str,
    value: str | None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    if value is None:
        monkeypatch.delenv(name)
    else:
        monkeypatch.setenv(name, value)
    server = _Server()

    assert main([], serve=server) == 2

    assert not server.served
    said = _said(capsys)
    assert name in said
    assert "hunter2" not in said


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("OLLAMA_URL", "file:///x"),
        ("QDRANT_URL", "ftp://x"),
        ("CLOUDFLARE_API_TOKEN", "hunter2 spaced"),
        ("QDRANT_API_KEY", "hunter2 spaced"),
    ],
)
def test_an_unusable_setting_stops_it_without_repeating_it(
    name: str,
    value: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv(name, value)
    server = _Server()

    assert main([], serve=server) == 2

    assert not server.served
    assert value not in _said(capsys)


@pytest.mark.parametrize(
    ("provider", "adapter"),
    [("cloudflare", CloudflareEmbeddings), ("ollama", OllamaEmbeddings)],
)
def test_the_chosen_provider_embeds_and_has_its_own_index(
    provider: str, adapter: type, monkeypatch: pytest.MonkeyPatch
) -> None:
    built: list[tuple[object, str]] = []

    def answer_query(
        embeddings: object, store: object, *rest: Any, **named: Any
    ) -> object:
        built.append((embeddings, vars(store)["_collection"]))
        return AnswerQuery(embeddings, store, *rest, **named)  # type: ignore[arg-type]

    monkeypatch.setattr("rag_retrieval.main.AnswerQuery", answer_query)
    monkeypatch.setenv("EMBEDDING_PROVIDER", provider)
    if provider == "cloudflare":
        monkeypatch.delenv("OLLAMA_URL")

    assert main([], serve=_Server()) == 0

    [(embeddings, collection)] = built
    assert type(embeddings) is adapter
    assert collection == f"chunks-{provider}-bge-m3"


@pytest.mark.parametrize(("value", "rewrites"), [("true", 1), ("", 0), ("false", 0)])
def test_only_the_corpus_is_searched_by_rewrites_and_only_if_told(
    value: str, rewrites: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    rewriters: list[object] = []

    def answer_query(
        embeddings: Any, store: Any, llm: Any, limit: int, rewriter: Any = None
    ) -> object:
        rewriters.append(rewriter)
        return AnswerQuery(embeddings, store, llm, limit, rewriter=rewriter)

    monkeypatch.setattr("rag_retrieval.main.AnswerQuery", answer_query)
    monkeypatch.setenv("REWRITE_QUESTIONS", value)
    # With a key, uploads are wired too: a second `AnswerQuery`.
    monkeypatch.setenv("QUERY_API_KEY", "hunter3")

    assert main([], serve=_Server()) == 0

    assert len(rewriters) == 2
    used = [r for r in rewriters if r is not None]
    assert [type(r) for r in used] == [ModelQuestionRewriter] * rewrites


def test_run_as_a_module_it_exits_with_the_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    served: list[str] = []
    monkeypatch.setattr(uvicorn, "run", lambda *_, **__: served.append("yes"))
    monkeypatch.setattr(sys, "argv", ["rag_retrieval.main"])
    monkeypatch.delitem(sys.modules, "rag_retrieval.main")

    with pytest.raises(SystemExit) as exit_status:
        runpy.run_module("rag_retrieval.main", run_name="__main__")

    assert exit_status.value.code == 0
    assert served == ["yes"]


@pytest.mark.parametrize(("key", "warned"), [(None, True), ("secret-value", False)])
def test_it_says_when_anyone_can_ask(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    key: str | None,
    warned: bool,
) -> None:
    if key is None:
        monkeypatch.delenv("QUERY_API_KEY", raising=False)
    else:
        monkeypatch.setenv("QUERY_API_KEY", key)

    main([], serve=_Server())

    said = _said(capsys)
    assert ("QUERY_API_KEY is not set" in said) is warned
    assert "secret-value" not in said
