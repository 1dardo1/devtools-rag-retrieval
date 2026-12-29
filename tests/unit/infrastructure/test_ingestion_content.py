"""The content fetch, against a real HTTP server on this machine."""

import socket
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import UUID

import pytest

from rag_retrieval.domain.ports import DocumentContentSource
from rag_retrieval.domain.values import DocumentId
from rag_retrieval.infrastructure.ingestion_content import (
    ContentFetchError,
    HttpDocumentContentSource,
)

DOCUMENT = DocumentId(UUID("5f0c9a52-6f0e-4a8e-9d55-1a6f0a3c2b11"))


@dataclass(frozen=True)
class Reply:
    status: int = 200
    body: bytes = b""
    headers: dict[str, str] = field(default_factory=dict)
    declared_length: int | None = None
    stalls: bool = False


@dataclass
class Server:
    """Answers with the scripted replies in order, repeating the last."""

    url: str
    replies: list[Reply] = field(default_factory=list)
    paths: list[str] = field(default_factory=list)
    release: threading.Event = field(default_factory=threading.Event)


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    # A proxy configured on the machine must not stand between test and server.
    monkeypatch.setenv("no_proxy", "127.0.0.1")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            script.paths.append(self.path)
            reply = script.replies[min(len(script.paths), len(script.replies)) - 1]
            if reply.stalls:
                script.release.wait(timeout=10)
                return
            self.send_response(reply.status)
            for name, value in reply.headers.items():
                self.send_header(name, value)
            length = reply.declared_length
            self.send_header(
                "Content-Length", str(len(reply.body) if length is None else length)
            )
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


def test_the_bytes_come_back_exactly_as_served(server: Server) -> None:
    server.replies = [Reply(body=b"# Title\n\x00\xff")]
    source: DocumentContentSource = HttpDocumentContentSource(server.url)

    assert source.fetch(DOCUMENT) == b"# Title\n\x00\xff"


@pytest.mark.parametrize("suffix", ["", "/"])
def test_the_url_is_built_from_the_base_url_and_the_id(
    server: Server, suffix: str
) -> None:
    server.replies = [Reply()]

    HttpDocumentContentSource(server.url + "/api" + suffix).fetch(DOCUMENT)

    assert server.paths == [f"/api/documents/{DOCUMENT.value}/content"]


def test_a_document_ingestion_does_not_have_is_none(server: Server) -> None:
    server.replies = [Reply(404, b'{"code": "document_not_found", "detail": "x"}')]

    assert HttpDocumentContentSource(server.url).fetch(DOCUMENT) is None
    assert len(server.paths) == 1


@pytest.mark.parametrize(
    "reply",
    [
        Reply(404, b'{"detail": "Not Found"}'),
        Reply(404, b'{"code": "collection_not_found"}'),
        Reply(404, b"<html>Not Found</html>"),
        Reply(404, b"[]"),
        Reply(404, b"\xff"),
        Reply(403, b'{"code": "document_not_found"}'),
        Reply(422),
        Reply(204),
    ],
)
def test_any_other_answer_raises_at_once(server: Server, reply: Reply) -> None:
    server.replies = [reply]
    sleeps: list[float] = []
    source = HttpDocumentContentSource(server.url, sleep=sleeps.append)

    with pytest.raises(ContentFetchError):
        source.fetch(DOCUMENT)

    assert len(server.paths) == 1
    assert sleeps == []


@pytest.mark.parametrize("status", [301, 302, 307])
def test_a_redirect_is_not_followed(server: Server, status: int) -> None:
    server.replies = [Reply(status, headers={"Location": "/elsewhere"}), Reply()]

    with pytest.raises(ContentFetchError):
        HttpDocumentContentSource(server.url).fetch(DOCUMENT)

    assert len(server.paths) == 1


@pytest.mark.parametrize(
    "failure",
    [
        Reply(500),
        Reply(503),
        Reply(body=b"# T", declared_length=100),
        Reply(stalls=True),
    ],
    ids=["500", "503", "cut off", "too slow"],
)
def test_a_temporary_failure_is_retried_until_it_succeeds(
    server: Server, failure: Reply
) -> None:
    server.replies = [failure, Reply(body=b"ok")]
    sleeps: list[float] = []
    source = HttpDocumentContentSource(server.url, timeout=0.2, sleep=sleeps.append)

    assert source.fetch(DOCUMENT) == b"ok"
    assert sleeps == [1]


def test_after_three_retries_the_failure_is_raised(server: Server) -> None:
    server.replies = [Reply(502)]
    sleeps: list[float] = []
    source = HttpDocumentContentSource(server.url, sleep=sleeps.append)

    with pytest.raises(ContentFetchError):
        source.fetch(DOCUMENT)

    assert len(server.paths) == 4
    assert sleeps == [1, 2, 4]


def test_a_refused_connection_is_retried_and_then_raised() -> None:
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        port = unused.getsockname()[1]
    sleeps: list[float] = []
    source = HttpDocumentContentSource(f"http://127.0.0.1:{port}", sleep=sleeps.append)

    with pytest.raises(ContentFetchError):
        source.fetch(DOCUMENT)

    assert sleeps == [1, 2, 4]


@pytest.mark.parametrize("base_url", ["file:///etc", "ingestion.example", ""])
def test_a_base_url_that_is_not_http_is_refused(base_url: str) -> None:
    with pytest.raises(ValueError, match="http"):
        HttpDocumentContentSource(base_url)
