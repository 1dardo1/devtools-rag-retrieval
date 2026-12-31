"""The embedding adapters, against a real HTTP server on this machine."""

import json
import logging
import socket
import threading
import urllib.request
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from rag_retrieval.domain.errors import AnswerUnavailable, UnavailableReason
from rag_retrieval.domain.ports import EmbeddingProvider
from rag_retrieval.infrastructure.cloudflare_embeddings import CloudflareEmbeddings
from rag_retrieval.infrastructure.http_embeddings import EmbeddingError
from rag_retrieval.infrastructure.ollama_embeddings import OllamaEmbeddings

TOKEN = "not-a-real-token"  # noqa: S105
PROVIDERS = ["cloudflare", "ollama"]
SPENT = b'{"errors":[{"message":"m","code":4006}],"success":false,"result":{}}'
SPENT_AS_DOCUMENTED = SPENT.replace(b"4006", b"3036")


def vector(first: float) -> list[float]:
    return [first] + [0.0] * 1023


@dataclass(frozen=True)
class Request:
    path: str
    authorization: str | None
    body: Any


@dataclass(frozen=True)
class Reply:
    status: int = 200
    body: bytes | None = None
    """`None` answers with one vector per text, its first value the text's length."""
    headers: dict[str, str] = field(default_factory=dict)
    stalls: bool = False


@dataclass
class Server:
    url: str
    replies: list[Reply] = field(default_factory=list)
    requests: list[Request] = field(default_factory=list)
    release: threading.Event = field(default_factory=threading.Event)


def _cloudflare(vectors: list[list[float]], success: bool = True) -> bytes:
    """The shape a real call answered with."""
    result: dict[str, object] = {
        "data": vectors,
        "meta": {},
        "pooling": "cls",
        "response": None,
        "shape": [len(vectors), 1024],
    }
    answer = {"result": result, "success": success, "errors": [], "messages": []}
    return json.dumps(answer).encode()


def _answer(path: str, body: Any) -> bytes:
    if path.endswith("/api/embed"):
        vectors = [vector(len(text)) for text in body["input"]]
        return json.dumps({"embeddings": vectors}).encode()
    return _cloudflare([vector(len(text)) for text in body["text"]])


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    # A proxy configured on the machine must not stand between test and server.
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
            content = _answer(self.path, body) if reply.body is None else reply.body
            self.send_response(reply.status)
            for name, value in reply.headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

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


type Make = Callable[..., EmbeddingProvider]


def _make(provider: str, url: str) -> Make:
    def make(
        sleep: Callable[[float], None] = lambda _: None, timeout: float = 5.0
    ) -> EmbeddingProvider:
        if provider == "ollama":
            return OllamaEmbeddings(url, timeout=timeout, sleep=sleep)
        return CloudflareEmbeddings(
            "account", TOKEN, base_url=url, timeout=timeout, sleep=sleep
        )

    return make


@pytest.fixture(params=PROVIDERS)
def make(request: pytest.FixtureRequest, server: Server) -> Make:
    return _make(request.param, server.url)


def _texts(body: Any) -> Sequence[str]:
    texts: Sequence[str] = body.get("text", body.get("input"))
    return texts


def test_passages_come_back_in_order_in_batches_of_32(
    server: Server, make: Make
) -> None:
    texts = ["x" * n for n in range(1, 71)]

    embeddings = make().embed_passages(texts)

    assert [e.values[0] for e in embeddings] == list(range(1, 71))
    assert [len(_texts(r.body)) for r in server.requests] == [32, 32, 6]


def test_no_passages_means_no_request(server: Server, make: Make) -> None:
    assert make().embed_passages([]) == []
    assert server.requests == []


def test_a_question_is_embedded_as_one_text(server: Server, make: Make) -> None:
    assert make().embed_question("abc").values == tuple(vector(3))
    assert [_texts(r.body) for r in server.requests] == [["abc"]]


def test_cloudflare_is_asked_with_the_token_and_truncation(server: Server) -> None:
    _make("cloudflare", server.url)().embed_question("q")

    [request] = server.requests
    assert request.path == "/accounts/account/ai/run/@cf/baai/bge-m3"
    assert request.authorization == f"Bearer {TOKEN}"
    assert request.body == {"text": ["q"], "truncate_inputs": True}


def test_ollama_is_asked_with_truncation_and_no_token(server: Server) -> None:
    _make("ollama", server.url)().embed_question("q")

    [request] = server.requests
    assert request.path == "/api/embed"
    assert request.authorization is None
    assert request.body == {"model": "bge-m3", "input": ["q"], "truncate": True}


@pytest.mark.parametrize("failure", [Reply(429), Reply(500), Reply(503)])
def test_a_temporary_failure_of_a_passage_batch_is_retried(
    server: Server, make: Make, failure: Reply
) -> None:
    server.replies = [failure, failure, failure, Reply()]
    sleeps: list[float] = []

    assert len(make(sleeps.append).embed_passages(["a"])) == 1
    assert sleeps == [1, 2, 4]


def test_a_passage_batch_gives_up_after_three_retries(
    server: Server, make: Make
) -> None:
    server.replies = [Reply(429)]
    sleeps: list[float] = []

    with pytest.raises(EmbeddingError):
        make(sleeps.append).embed_passages(["a"])

    assert len(server.requests) == 4
    assert sleeps == [1, 2, 4]


def test_a_passage_batch_that_fails_says_why_to_whoever_waits(
    server: Server, make: Make
) -> None:
    server.replies = [Reply(503)]

    with pytest.raises(AnswerUnavailable) as failed:
        make([].append).embed_passages(["a"])

    assert failed.value.reason is UnavailableReason.TEMPORARILY_UNAVAILABLE


def test_a_question_is_retried_only_once(server: Server, make: Make) -> None:
    server.replies = [Reply(503)]
    sleeps: list[float] = []

    with pytest.raises(EmbeddingError):
        make(sleeps.append).embed_question("q")

    assert len(server.requests) == 2
    assert sleeps == [1]


def test_a_timeout_is_retried(server: Server, make: Make) -> None:
    server.replies = [Reply(stalls=True), Reply()]
    sleeps: list[float] = []

    make(sleeps.append, timeout=0.2).embed_question("q")

    assert sleeps == [1]


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_refused_connection_is_retried(provider: str) -> None:
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        port = unused.getsockname()[1]
    sleeps: list[float] = []

    with pytest.raises(EmbeddingError):
        _make(provider, f"http://127.0.0.1:{port}")(sleeps.append).embed_passages("a")

    assert sleeps == [1, 2, 4]


@pytest.mark.parametrize("status", [400, 401, 403, 404, 408, 413])
def test_any_other_refusal_raises_at_once(
    server: Server, make: Make, status: int
) -> None:
    server.replies = [Reply(status)]
    sleeps: list[float] = []

    with pytest.raises(EmbeddingError, match=str(status)):
        make(sleeps.append).embed_passages(["a"])

    assert len(server.requests) == 1
    assert sleeps == []


def test_a_redirect_is_not_followed_so_the_token_stays(
    server: Server, make: Make
) -> None:
    server.replies = [Reply(307, headers={"Location": "/elsewhere"}), Reply()]

    with pytest.raises(EmbeddingError):
        make().embed_question("q")

    assert len(server.requests) == 1


def _both(vectors: object) -> bytes:
    """An answer either adapter reads the same vectors from."""
    result = {"success": True, "result": {"data": vectors}, "embeddings": vectors}
    return json.dumps(result).encode()


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b"[]",
        b"{}",
        _both(None),
        _both([]),
        _both([vector(1), vector(1)]),
        _both([[1.0] * 1023]),
        _both([["1"] * 1024]),
        _both([[True] * 1024]),
        _both([[float("nan")] * 1024]),
        _both([1.0]),
    ],
)
def test_an_answer_without_one_1024_vector_per_text_raises(
    server: Server, make: Make, body: bytes
) -> None:
    server.replies = [Reply(body=body)]

    with pytest.raises(EmbeddingError):
        make().embed_question("q")

    assert len(server.requests) == 1


def test_a_cloudflare_answer_that_says_it_failed_raises(server: Server) -> None:
    server.replies = [Reply(body=_cloudflare([vector(1)], success=False))]

    with pytest.raises(EmbeddingError):
        _make("cloudflare", server.url)().embed_question("q")


@pytest.mark.parametrize("body", [SPENT, SPENT_AS_DOCUMENTED])
def test_a_spent_allowance_stops_a_question_at_once(
    server: Server, body: bytes
) -> None:
    server.replies = [Reply(429, body)]
    sleeps: list[float] = []

    with pytest.raises(AnswerUnavailable) as raised:
        _make("cloudflare", server.url)(sleeps.append).embed_question("q")

    assert raised.value.reason is UnavailableReason.ALLOWANCE_SPENT
    assert isinstance(raised.value, EmbeddingError)
    assert len(server.requests) == 1
    assert sleeps == []


def test_a_spent_allowance_is_not_retried_for_passages(server: Server) -> None:
    server.replies = [Reply(429, SPENT)]
    sleeps: list[float] = []

    with pytest.raises(EmbeddingError, match="allowance"):
        _make("cloudflare", server.url)(sleeps.append).embed_passages(["a"])

    assert len(server.requests) == 1
    assert sleeps == []


@pytest.mark.parametrize("body", [b"slow down", b'{"errors":[{"code":3040}]}'])
def test_any_other_429_from_cloudflare_is_retried(server: Server, body: bytes) -> None:
    server.replies = [Reply(429, body), Reply()]
    sleeps: list[float] = []

    _make("cloudflare", server.url)(sleeps.append).embed_question("q")

    assert sleeps == [1]


def test_a_very_long_text_is_sent_whole_and_logged_without_it(
    server: Server, make: Make, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)

    make().embed_passages(["y" * 20_000, "z" * 20_001])

    assert _texts(server.requests[0].body)[1] == "z" * 20_001
    [record] = caplog.records
    assert vars(record)["characters"] == 20_001
    assert "zzz" not in record.getMessage()


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        (Reply(429), UnavailableReason.TEMPORARILY_UNAVAILABLE),
        (Reply(503), UnavailableReason.TEMPORARILY_UNAVAILABLE),
        (Reply(401), UnavailableReason.PROVIDER_ERROR),
        (Reply(body=b"not json"), UnavailableReason.PROVIDER_ERROR),
    ],
)
def test_a_question_that_cannot_be_embedded_says_the_answer_is_unavailable(
    server: Server, make: Make, reply: Reply, reason: UnavailableReason
) -> None:
    server.replies = [reply]

    with pytest.raises(AnswerUnavailable) as raised:
        make().embed_question("q")

    assert raised.value.reason is reason
    assert isinstance(raised.value, EmbeddingError)


def test_a_question_waits_30_seconds_and_a_passage_batch_90(
    server: Server, make: Make, monkeypatch: pytest.MonkeyPatch
) -> None:
    waited: list[float] = []
    real_open = urllib.request.OpenerDirector.open

    def recording_open(
        opener: urllib.request.OpenerDirector,
        request: urllib.request.Request,
        data: None = None,
        timeout: float = 0,
    ) -> object:
        waited.append(timeout)
        return real_open(opener, request, data, timeout)

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", recording_open)
    embeddings = _make_with_default_timeouts(server.url)

    embeddings.embed_question("q")
    embeddings.embed_passages(["a"])

    assert waited == [30, 90]


def _make_with_default_timeouts(url: str) -> EmbeddingProvider:
    return OllamaEmbeddings(url)


def test_the_token_is_in_no_error_and_no_log(
    server: Server, caplog: pytest.LogCaptureFixture
) -> None:
    server.replies = [Reply(401, TOKEN.encode())]

    with pytest.raises(EmbeddingError) as raised:
        _make("cloudflare", server.url)().embed_passages(["y" * 20_001])

    assert TOKEN not in str(raised.value)
    assert TOKEN not in caplog.text


@pytest.mark.parametrize(("account", "token"), [("", TOKEN), ("account", "")])
def test_empty_cloudflare_credentials_are_refused(account: str, token: str) -> None:
    with pytest.raises(ValueError, match="Cloudflare"):
        CloudflareEmbeddings(account, token)


def test_blank_space_around_the_credentials_is_dropped(server: Server) -> None:
    provider = CloudflareEmbeddings(" account\n", f" {TOKEN}\r\n", base_url=server.url)

    provider.embed_question("q")

    [request] = server.requests
    assert request.path == "/accounts/account/ai/run/@cf/baai/bge-m3"
    assert request.authorization == f"Bearer {TOKEN}"


@pytest.mark.parametrize(
    "token", ["hunter2\nx", "hunter2\r\nx: y", "hunter 2", "hunter2\u00e9", " \n"]
)
def test_a_token_that_cannot_be_a_header_is_refused_without_repeating_it(
    token: str,
) -> None:
    with pytest.raises(ValueError, match="Cloudflare") as raised:
        CloudflareEmbeddings("account", token)

    assert "hunter" not in str(raised.value)


@pytest.mark.parametrize("url", ["file:///etc", "ollama.example", ""])
def test_a_url_that_is_not_http_is_refused(url: str) -> None:
    with pytest.raises(ValueError, match="http"):
        OllamaEmbeddings(url)


def test_a_refusal_by_cloudflare_is_logged_by_numbers_and_never_by_its_text(
    server: Server, caplog: pytest.LogCaptureFixture
) -> None:
    body = b'{"errors": [{"code": 4999, "message": "hunter2"}, {"code": "hunter2"}]}'
    server.replies = [Reply(429, body)]

    with pytest.raises(AnswerUnavailable):
        _make("cloudflare", server.url)([].append).embed_question("q")

    logged = [vars(one) for one in caplog.records]
    assert [(one["http_status"], one["codes"]) for one in logged] == [
        (429, ["4999"]),
        (429, ["4999"]),
    ]
    assert "hunter2" not in str(logged)
