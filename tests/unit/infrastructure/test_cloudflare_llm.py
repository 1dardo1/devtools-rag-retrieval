"""The LLM adapter, against a local server. No test calls Cloudflare."""

import json
import logging
import socket
import threading
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from rag_retrieval.domain.entities import Chunk, RetrievedChunk
from rag_retrieval.domain.errors import AnswerUnavailable, UnavailableReason
from rag_retrieval.domain.values import DocumentId, DocumentMetadata
from rag_retrieval.infrastructure.cloudflare_llm import CloudflareLLM
from rag_retrieval.observability import collected_fields

_TOKEN = "s3cret-token"  # noqa: S105  # not a real one


def passage(text: str) -> RetrievedChunk:
    chunk = Chunk(DocumentId(uuid.UUID(int=1)), 0, text)
    return RetrievedChunk(chunk, DocumentMetadata("pydantic", "guide"), 1.0)


def completion(content: object, **extra: object) -> bytes:
    message = {"role": "assistant", "content": content}
    return json.dumps({"choices": [{"message": message}], **extra}).encode()


@dataclass(frozen=True)
class Reply:
    status: int = 200
    body: bytes = field(default_factory=lambda: completion("an answer [1]"))
    stalls: bool = False
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Request:
    path: str
    authorization: str | None
    body: Any


@dataclass
class Server:
    url: str
    replies: list[Reply] = field(default_factory=list)
    requests: list[Request] = field(default_factory=list)
    release: threading.Event = field(default_factory=threading.Event)


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    monkeypatch.setenv("no_proxy", "127.0.0.1")

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            script.requests.append(
                Request(self.path, self.headers["Authorization"], body)
            )
            at = min(len(script.requests), len(script.replies)) - 1
            reply = script.replies[at] if script.replies else Reply()
            if reply.stalls:
                script.release.wait(timeout=10)
                return
            self.send_response(reply.status)
            for name, value in reply.headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(reply.body)))
            self.end_headers()
            self.wfile.write(reply.body)

        def log_message(self, *args: object) -> None:
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    script = Server(f"http://127.0.0.1:{httpd.server_port}")
    thread = threading.Thread(target=httpd.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    yield script
    script.release.set()
    httpd.shutdown()
    httpd.server_close()


def llm(
    url: str,
    sleep: Callable[[float], None] = lambda _: None,
    timeout: float = 5.0,
) -> CloudflareLLM:
    return CloudflareLLM("acc/1", _TOKEN, base_url=url, timeout=timeout, sleep=sleep)


def test_the_request_asks_for_a_short_answer_without_thinking(server: Server) -> None:
    assert llm(server.url).answer("How?", [passage("Like so.")]) == "an answer [1]"

    [request] = server.requests
    assert request.path == "/accounts/acc%2F1/ai/v1/chat/completions"
    assert request.authorization == f"Bearer {_TOKEN}"
    messages = request.body.pop("messages")
    assert [m["role"] for m in messages] == ["system", "user"]
    assert request.body == {
        "model": "@cf/google/gemma-4-26b-a4b-it",
        "chat_template_kwargs": {"enable_thinking": False},
        "max_completion_tokens": 800,
        "temperature": 0.2,
        "stream": False,
    }


@pytest.mark.parametrize(
    "failure",
    [
        Reply(500, b"{}"),
        Reply(503, b"<html>"),
        Reply(408, b"{}"),
        Reply(429, b'{"errors": [{"code": 3040}]}'),
        Reply(429, b'{"error": {"code": "3040"}}'),
        Reply(stalls=True),
    ],
)
def test_a_temporary_failure_is_retried_once(server: Server, failure: Reply) -> None:
    server.replies = [failure, Reply()]
    sleeps: list[float] = []

    llm(server.url, sleeps.append, timeout=0.2).answer("q", [passage("p")])

    assert sleeps == [1]


@pytest.mark.parametrize(
    ("reply", "reason", "attempts"),
    [
        (Reply(503, b"{}"), UnavailableReason.TEMPORARILY_UNAVAILABLE, 2),
        (
            Reply(429, b'{"errors": [{"code": 3036}]}'),
            UnavailableReason.ALLOWANCE_SPENT,
            1,
        ),
        (
            Reply(429, b'{"errors": [{"code": 4006}]}'),
            UnavailableReason.ALLOWANCE_SPENT,
            1,
        ),
        (
            Reply(429, b'{"error": {"code": 3036}}'),
            UnavailableReason.ALLOWANCE_SPENT,
            1,
        ),
        (Reply(429, b"slow down"), UnavailableReason.TEMPORARILY_UNAVAILABLE, 1),
        (Reply(429, b'{"errors": 7}'), UnavailableReason.TEMPORARILY_UNAVAILABLE, 1),
        (Reply(429, b"[3036]"), UnavailableReason.TEMPORARILY_UNAVAILABLE, 1),
        (Reply(400, b"{}"), UnavailableReason.PROVIDER_ERROR, 1),
        (Reply(401, b"{}"), UnavailableReason.PROVIDER_ERROR, 1),
        (Reply(307, headers={"Location": "/x"}), UnavailableReason.PROVIDER_ERROR, 1),
    ],
)
def test_a_failure_says_why_there_is_no_answer(
    server: Server, reply: Reply, reason: UnavailableReason, attempts: int
) -> None:
    server.replies = [reply]

    with pytest.raises(AnswerUnavailable) as raised:
        llm(server.url).answer("q", [passage("p")])

    assert raised.value.reason is reason
    assert len(server.requests) == attempts


def test_a_refusal_is_logged_by_its_numbers(
    server: Server, caplog: pytest.LogCaptureFixture
) -> None:
    server.replies = [Reply(429, b'{"errors": [{"code": 4999, "message": "m"}]}')]

    with pytest.raises(AnswerUnavailable):
        llm(server.url).answer("q", [passage("p")])

    [record] = caplog.records
    assert vars(record)["http_status"] == 429
    assert vars(record)["codes"] == ["4999"]


def test_a_refused_connection_is_temporary() -> None:
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        port = unused.getsockname()[1]

    with pytest.raises(AnswerUnavailable) as raised:
        llm(f"http://127.0.0.1:{port}").answer("q", [passage("p")])

    assert raised.value.reason is UnavailableReason.TEMPORARILY_UNAVAILABLE


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b"[]",
        b"{}",
        b'{"choices": []}',
        b'{"choices": [7]}',
        b'{"choices": [{"message": null}]}',
        completion(None),
        completion(""),
        completion("  \n"),
        completion(["a"]),
        completion("x" * 1_000_001),
    ],
)
def test_an_answer_that_is_empty_or_unreadable_is_an_error(
    server: Server, body: bytes
) -> None:
    server.replies = [Reply(body=body)]

    with pytest.raises(AnswerUnavailable) as raised:
        llm(server.url).answer("q", [passage("p")])

    assert raised.value.reason is UnavailableReason.PROVIDER_ERROR


@pytest.mark.parametrize("status", [401, 500])
def test_the_token_appears_in_no_error_and_no_log(
    server: Server, status: int, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    server.replies = [Reply(status, _TOKEN.encode())]

    with pytest.raises(AnswerUnavailable) as raised:
        llm(server.url).answer("q", [passage("p")])

    chain: BaseException | None = raised.value
    while chain is not None:
        assert _TOKEN not in str(chain) + repr(chain)
        chain = chain.__cause__ or chain.__context__
    assert _TOKEN not in caplog.text


@pytest.mark.parametrize(
    ("account", "token"),
    [("", "t"), ("a", ""), ("a", "two words"), ("a", "t\nInjected: 1")],
)
def test_an_unusable_account_or_token_is_refused_without_repeating_it(
    account: str, token: str
) -> None:
    with pytest.raises(ValueError, match="missing or unusable") as raised:
        CloudflareLLM(account, token)

    assert "Injected" not in str(raised.value)


def test_a_url_that_is_not_http_is_refused() -> None:
    with pytest.raises(ValueError, match="http"):
        CloudflareLLM("a", "t", base_url="file:///etc")


def test_the_token_counts_are_recorded_when_the_provider_gives_them(
    server: Server,
) -> None:
    usage = {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150}
    server.replies = [
        Reply(body=completion("a", usage=usage)),
        Reply(body=completion("a", usage={"prompt_tokens": "many"})),
        Reply(body=completion("a", usage=usage)),
    ]

    with collected_fields() as first:
        llm(server.url).answer("q", [passage("p")])
    with collected_fields() as second:
        llm(server.url).answer("q", [passage("p")])

    # With no line being gathered there is nowhere to record, and no failure.
    assert llm(server.url).answer("q", [passage("p")]) == "a"
    assert first == {"prompt_tokens": 120, "completion_tokens": 30}
    assert second == {}


def test_other_messages_can_be_completed_with_a_longer_answer(server: Server) -> None:
    llm = CloudflareLLM("acc", _TOKEN, server.url)
    messages = [{"role": "user", "content": "judge this"}]
    assert llm.complete(messages, 2000) == "an answer [1]"
    [request] = server.requests
    assert request.body["messages"] == messages
    assert request.body["max_completion_tokens"] == 2000


def test_without_retries_a_temporary_failure_is_asked_once(server: Server) -> None:
    server.replies = [Reply(status=500), Reply()]
    llm = CloudflareLLM("account", _TOKEN, server.url, retries=False)

    with pytest.raises(AnswerUnavailable) as caught:
        llm.complete([{"role": "user", "content": "hi"}], 5)

    assert caught.value.reason is UnavailableReason.TEMPORARILY_UNAVAILABLE
    assert len(server.requests) == 1
