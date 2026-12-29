"""What a search that fails becomes, against a local server that fails it."""

import threading
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from rag_retrieval.domain.errors import AnswerUnavailable, UnavailableReason
from rag_retrieval.domain.values import CollectionId, Embedding, Query
from rag_retrieval.infrastructure.qdrant_store import QdrantVectorStore, connect_qdrant


@dataclass
class Server:
    url: str
    status: int = 500
    body: bytes = b"{}"
    retry_after: str | None = None


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    monkeypatch.setenv("no_proxy", "127.0.0.1")

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(script.status)
            if script.retry_after:
                self.send_header("Retry-After", script.retry_after)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(script.body)))
            self.end_headers()
            self.wfile.write(script.body)

        def log_message(self, *args: object) -> None:
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    script = Server(f"http://127.0.0.1:{httpd.server_port}")
    thread = threading.Thread(target=httpd.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    yield script
    httpd.shutdown()
    httpd.server_close()


def _search(url: str) -> None:
    store = QdrantVectorStore(connect_qdrant(url, None), "chunks")
    store.search(Query("q", CollectionId(uuid.UUID(int=1))), Embedding((1.0,)), 5)


@pytest.mark.parametrize(
    ("status", "retry_after", "body", "reason"),
    [
        (500, None, b"{}", UnavailableReason.TEMPORARILY_UNAVAILABLE),
        (503, None, b"{}", UnavailableReason.TEMPORARILY_UNAVAILABLE),
        (429, None, b"{}", UnavailableReason.TEMPORARILY_UNAVAILABLE),
        (429, "3", b"{}", UnavailableReason.TEMPORARILY_UNAVAILABLE),
        (401, None, b"{}", UnavailableReason.PROVIDER_ERROR),
        (404, None, b"{}", UnavailableReason.PROVIDER_ERROR),
        (200, None, b'{"result": 1}', UnavailableReason.PROVIDER_ERROR),
    ],
)
def test_a_search_that_fails_says_the_answer_is_unavailable(
    server: Server,
    status: int,
    retry_after: str | None,
    body: bytes,
    reason: UnavailableReason,
) -> None:
    server.status, server.retry_after, server.body = status, retry_after, body

    with pytest.raises(AnswerUnavailable) as raised:
        _search(server.url)

    assert raised.value.reason is reason


def test_a_cluster_that_cannot_be_reached_is_temporary() -> None:
    with pytest.raises(AnswerUnavailable) as raised:
        _search("http://127.0.0.1:1")

    assert raised.value.reason is UnavailableReason.TEMPORARILY_UNAVAILABLE
