"""The access key of `POST /query` and the page served at `/`. ADR 0014."""

import base64
import hashlib
import json
import logging
import re
import uuid
from datetime import UTC, datetime

import pytest
from fakes import InMemoryVectorStore, LengthEmbeddings, RecordingLLM
from fastapi.testclient import TestClient
from pydantic import ValidationError

from rag_retrieval.api.app import create_app
from rag_retrieval.application.answer_query import AnswerQuery
from rag_retrieval.config import QuerySettings
from rag_retrieval.domain.values import CollectionId

_NOW = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)
_KEY = "a-long-random-value"


def _client(api_key: str | None = _KEY) -> TestClient:
    answer_query = AnswerQuery(
        LengthEmbeddings(), InMemoryVectorStore(), RecordingLLM(), 5
    )
    app = create_app(
        answer_query, CollectionId(uuid.UUID(int=1)), lambda: _NOW, api_key=api_key
    )
    return TestClient(app)


def _ask(client: TestClient, key: str | None) -> int:
    headers = {} if key is None else {"X-API-Key": key}
    return client.post("/query", json={"question": "How?"}, headers=headers).status_code


def test_the_right_key_is_answered() -> None:
    assert _ask(_client(), _KEY) == 200


@pytest.mark.parametrize("sent", [None, "", "wrong", _KEY + "x", "ñ"])
def test_any_other_key_is_refused(sent: str | None) -> None:
    headers = {} if sent is None else {b"X-API-Key": sent.encode("latin-1")}

    response = _client().post("/query", json={"question": "How?"}, headers=headers)

    assert response.status_code == 401
    assert response.json() == {
        "code": "invalid_api_key",
        "detail": "Send the access key in the X-API-Key header.",
    }


def test_a_refused_key_does_not_spend_the_limits() -> None:
    client = _client()

    for _ in range(20):
        _ask(client, "wrong")

    assert _ask(client, _KEY) == 200


def test_without_a_configured_key_anyone_is_answered() -> None:
    assert _ask(_client(api_key=None), None) == 200


def test_the_refusal_is_logged_without_what_was_sent(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger="rag_retrieval.api"):
        _ask(_client(), "guessed-value")

    assert [record.__dict__["code"] for record in caplog.records] == ["invalid_api_key"]
    assert "guessed-value" not in json.dumps(
        [str(record.__dict__) for record in caplog.records]
    )


def test_health_and_the_page_need_no_key() -> None:
    client = _client()

    assert client.get("/health").status_code == 200
    assert client.get("/").status_code == 200


def test_the_page_runs_only_its_own_script_and_style() -> None:
    response = _client().get("/")

    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"
    policy = response.headers["content-security-policy"]
    assert "default-src 'none'" in policy
    assert "connect-src 'self'" in policy
    assert "frame-ancestors 'none'" in policy
    assert "unsafe" not in policy
    for tag in ("script", "style"):
        [inline] = re.findall(rf"<{tag}>(.*?)</{tag}>", response.text, re.S)
        digest = base64.b64encode(hashlib.sha256(inline.encode()).digest()).decode()
        assert f"{tag}-src 'sha256-{digest}'" in policy


def test_the_page_never_reads_an_answer_as_html() -> None:
    page = _client().get("/").text

    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert sink not in page


def test_the_page_is_not_part_of_the_api_description() -> None:
    schema = _client().get("/openapi.json").json()

    assert "/" not in schema["paths"]
    assert schema["components"]["securitySchemes"]["APIKeyHeader"]["name"] == (
        "X-API-Key"
    )


@pytest.mark.parametrize(
    ("given", "read"), [("  padded  ", "padded"), ("   ", None), ("", None)]
)
def test_the_key_is_read_trimmed_and_blank_is_unset(
    monkeypatch: pytest.MonkeyPatch, given: str, read: str | None
) -> None:
    monkeypatch.setenv("QUERY_COLLECTION_ID", str(uuid.UUID(int=1)))
    monkeypatch.setenv("EMBEDDING_PROVIDER", "cloudflare")
    monkeypatch.setenv("QUERY_API_KEY", given)

    key = QuerySettings().query_api_key  # type: ignore[call-arg]

    assert (None if key is None else key.get_secret_value()) == read


def test_a_key_that_cannot_travel_in_a_header_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QUERY_COLLECTION_ID", str(uuid.UUID(int=1)))
    monkeypatch.setenv("EMBEDDING_PROVIDER", "cloudflare")
    monkeypatch.setenv("QUERY_API_KEY", "clavé")

    with pytest.raises(ValidationError):
        QuerySettings()  # type: ignore[call-arg]
