"""The guest key: the same answers, under a day's limit of its own. ADR 0014."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fakes import InMemoryVectorStore, LengthEmbeddings, RecordingLLM
from fastapi.testclient import TestClient
from pydantic import ValidationError

from rag_retrieval.api.app import create_app
from rag_retrieval.application.answer_query import AnswerQuery
from rag_retrieval.config import QuerySettings
from rag_retrieval.domain.values import CollectionId

_OWNER, _GUEST = "the-owners-key", "the-guests-key"


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def _client(clock: _Clock, guest_key: str | None = _GUEST) -> TestClient:
    answer_query = AnswerQuery(
        LengthEmbeddings(), InMemoryVectorStore(), RecordingLLM(), 5
    )
    app = create_app(
        answer_query,
        CollectionId(uuid.UUID(int=1)),
        clock,
        api_key=_OWNER,
        guest_key=guest_key,
    )
    return TestClient(app)


def _ask(client: TestClient, clock: _Clock, key: str) -> tuple[int, str]:
    clock.now += timedelta(seconds=15)  # under the limit of a minute
    response = client.post(
        "/query", json={"question": "How?"}, headers={"X-API-Key": key}
    )
    return response.status_code, response.json().get("detail", "")


def test_guests_get_twenty_a_day_and_the_owner_is_not_held_to_it() -> None:
    clock = _Clock()
    client = _client(clock)

    assert {_ask(client, clock, _GUEST)[0] for _ in range(20)} == {200}

    assert _ask(client, clock, _GUEST) == (429, "Today's guest limit is reached.")
    assert _ask(client, clock, _OWNER)[0] == 200


def test_the_guests_day_starts_again_at_midnight() -> None:
    clock = _Clock()
    client = _client(clock)
    for _ in range(21):
        _ask(client, clock, _GUEST)

    clock.now += timedelta(days=1)

    assert _ask(client, clock, _GUEST)[0] == 200


def test_the_owners_questions_do_not_use_the_guests() -> None:
    clock = _Clock()
    client = _client(clock)
    for _ in range(30):
        _ask(client, clock, _OWNER)

    assert _ask(client, clock, _GUEST)[0] == 200


def test_without_a_guest_key_it_is_just_a_wrong_key() -> None:
    clock = _Clock()

    assert _ask(_client(clock, guest_key=None), clock, _GUEST)[0] == 401


@pytest.mark.parametrize(
    ("owner", "guest"), [(None, "guest-value"), ("same-value", "same-value")]
)
def test_a_guest_key_needs_an_owner_key_that_differs(
    monkeypatch: pytest.MonkeyPatch, owner: str | None, guest: str
) -> None:
    monkeypatch.setenv("QUERY_COLLECTION_ID", str(uuid.UUID(int=1)))
    monkeypatch.setenv("EMBEDDING_PROVIDER", "cloudflare")
    monkeypatch.setenv("QUERY_GUEST_KEY", guest)
    if owner is None:
        monkeypatch.delenv("QUERY_API_KEY", raising=False)
    else:
        monkeypatch.setenv("QUERY_API_KEY", owner)

    with pytest.raises(ValidationError) as refused:
        QuerySettings()  # type: ignore[call-arg]

    assert refused.value.errors()[0]["loc"] == ("query_guest_key",)


def test_a_blank_guest_key_is_no_guest_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUERY_COLLECTION_ID", str(uuid.UUID(int=1)))
    monkeypatch.setenv("EMBEDDING_PROVIDER", "cloudflare")
    monkeypatch.delenv("QUERY_API_KEY", raising=False)
    monkeypatch.setenv("QUERY_GUEST_KEY", "   ")

    assert QuerySettings().query_guest_key is None  # type: ignore[call-arg]


def test_both_keys_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUERY_COLLECTION_ID", str(uuid.UUID(int=1)))
    monkeypatch.setenv("EMBEDDING_PROVIDER", "cloudflare")
    monkeypatch.setenv("QUERY_API_KEY", _OWNER)
    monkeypatch.setenv("QUERY_GUEST_KEY", _GUEST)

    settings = QuerySettings()  # type: ignore[call-arg]

    assert settings.query_guest_key is not None
    assert settings.query_guest_key.get_secret_value() == _GUEST
