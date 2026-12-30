import base64
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from uuid import uuid4

import corpus
import load_corpus
import pytest

KEY = "test-write-key"


class _Ingestion(BaseHTTPRequestHandler):
    """The two write routes of ingestion, held in memory."""

    server: _Server

    def do_POST(self) -> None:
        length = int(self.headers["Content-Length"])
        body = json.loads(self.rfile.read(length))
        if self.headers.get("X-API-Key") != KEY:
            self._answer(401, {"code": "unauthorized"})
        elif self.server.failures:
            self.server.failures -= 1
            self._answer(503, {})
        elif self.path == "/collections":
            if self.server.collection:
                self._answer(409, {"code": "duplicate_collection_name"})
            else:
                self.server.collection = str(uuid4())
                self._answer(201, {"collection_id": self.server.collection})
        elif body["content"] in [d["content"] for d in self.server.documents]:
            self._answer(409, {"code": "duplicate_document"})
        else:
            self.server.documents.append(body)
            self._answer(202, {"document_id": str(uuid4())})

    def _answer(self, status: int, body: dict[str, str]) -> None:
        self.send_response(status)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def log_message(self, *args: Any) -> None:
        pass


class _Server(ThreadingHTTPServer):
    collection = ""
    failures = 0

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Ingestion)
        self.documents: list[dict[str, Any]] = []


@pytest.fixture
def server() -> Iterator[_Server]:
    with _Server() as running:
        thread = threading.Thread(target=running.serve_forever, daemon=True)
        thread.start()
        yield running
        running.shutdown()


HTML = "<article class='c'><h1>Guide</h1><p>Text.</p></article>"


def _manifest(tmp_path: Path, sha256: str | None = None) -> Path:
    libraries = {
        "free": corpus.Library(
            "1.0",
            "MIT",
            ("article", "c"),
            "https://free.example/LICENSE",
            copyright_notice="Copyright (c) Free Authors",
        ),
        "closed": corpus.Library("2.0", "none", ("article", "c"), reusable=False),
    }
    pages = tuple(
        corpus.Page(f"https://{name}.example/", name, "how_to") for name in libraries
    )
    manifest = corpus.Manifest(libraries, pages)
    documents = corpus.prepare(manifest, lambda url: HTML.replace("Text", url))
    pinned = tuple(
        corpus.Page(p.url, p.library, p.doc_type, sha256=sha256 or d.sha256)
        for p, d in zip(pages, documents, strict=True)
    )
    path = tmp_path / "corpus.json"
    corpus.save(corpus.Manifest(libraries, pinned), path)
    return path


def _run(server: _Server, manifest: Path, *arguments: str, key: str = KEY) -> int:
    environment = {
        "INGESTION_BASE_URL": f"http://127.0.0.1:{server.server_port}",
        "WRITE_API_KEY": key,
    }
    return load_corpus.main(
        ["--manifest", str(manifest), *arguments],
        environment,
        download=lambda url: HTML.replace("Text", url),
        sleep=lambda _seconds: None,
    )


def test_the_reusable_pages_are_uploaded_with_their_metadata(
    server: _Server, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(server, _manifest(tmp_path)) == 0
    [document] = server.documents
    assert base64.b64decode(document["content"]).startswith(b"# Guide")
    assert document["metadata"] == {
        "source_library": "free",
        "doc_type": "how_to",
        "library_version": "1.0",
        "source_url": "https://free.example/",
    }
    output = capsys.readouterr().out
    assert server.collection in output
    assert "https://closed.example/" in output
    assert KEY not in output


def test_unlicensed_pages_are_uploaded_only_when_asked(
    server: _Server, tmp_path: Path
) -> None:
    assert _run(server, _manifest(tmp_path), "--include-unlicensed") == 0
    assert len(server.documents) == 2


def test_running_it_again_adds_nothing(server: _Server, tmp_path: Path) -> None:
    manifest = _manifest(tmp_path)
    _run(server, manifest)
    assert _run(server, manifest, "--collection-id", server.collection) == 0
    assert len(server.documents) == 1


def test_a_taken_name_asks_for_the_collections_id(
    server: _Server, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    server.collection = str(uuid4())
    assert _run(server, _manifest(tmp_path)) == 1
    output = capsys.readouterr().out
    assert "--collection-id" in output
    # The id of a collection whose creation was never answered is lost.
    assert "--collection-name" in output


def test_a_sleeping_service_is_tried_again(server: _Server, tmp_path: Path) -> None:
    server.failures = 2
    assert _run(server, _manifest(tmp_path)) == 0
    assert len(server.documents) == 1


def test_a_refused_key_stops_the_run(
    server: _Server, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(server, _manifest(tmp_path), key="wrong-key") == 1
    output = capsys.readouterr().out
    assert "401" in output
    assert "wrong-key" not in output


def test_a_page_whose_text_changed_is_left_out(server: _Server, tmp_path: Path) -> None:
    manifest = _manifest(tmp_path, sha256="0" * 64)
    assert _run(server, manifest) == 1
    assert server.documents == []
    assert (
        _run(server, manifest, "--accept-changes", "--collection-id", server.collection)
        == 0
    )
    assert len(server.documents) == 1


def test_a_dry_run_uploads_nothing_and_needs_no_key(
    server: _Server, tmp_path: Path
) -> None:
    arguments = ["--manifest", str(_manifest(tmp_path)), "--dry-run"]
    assert (
        load_corpus.main(arguments, {}, download=lambda u: HTML.replace("Text", u)) == 0
    )
    assert server.collection == ""


@pytest.mark.parametrize(
    "environment",
    [
        {},
        {"INGESTION_BASE_URL": "http://public.example", "WRITE_API_KEY": KEY},
        {"INGESTION_BASE_URL": "https://ok.example", "WRITE_API_KEY": "a b"},
    ],
)
def test_bad_settings_are_refused_before_anything_is_read(
    environment: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert load_corpus.main([], environment) == 2
    assert KEY not in capsys.readouterr().out


def test_an_upload_says_where_it_is_from_and_under_what_licence(
    server: _Server, tmp_path: Path
) -> None:
    assert _run(server, _manifest(tmp_path)) == 0
    text = base64.b64decode(server.documents[0]["content"]).decode()
    title, notice, body = text.split("\n\n", 2)
    # Under the title, so that it is no chunk of its own.
    assert title == "# Guide"
    assert notice == (
        "Source: https://free.example/. Copyright (c) Free Authors. Licence: MIT "
        "(https://free.example/LICENSE). Converted to Markdown and modified from "
        "the original."
    )
    assert body == "https://free.example/.\n"


def test_a_page_without_a_title_starts_with_the_notice() -> None:
    library = corpus.Library("1", "MIT", ("article", "c"), copyright_notice="(c) A")
    page = corpus.Page("https://a.example/", "a", "how_to")
    text = load_corpus.with_notice(corpus.Document(page, library, "Text.\n", ""))
    assert text.startswith("Source: https://a.example/. (c) A.")
    assert text.endswith("\n\nText.\n")
