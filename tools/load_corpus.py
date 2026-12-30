"""Load the corpus into ingestion: `python tools/load_corpus.py`.

A program run by hand, no part of the retrieval service. It reads the pages of
`corpus.json` and submits them through ingestion's write API, taking
`INGESTION_BASE_URL` and `WRITE_API_KEY` from the environment.

Running it again adds nothing: ingestion refuses content a collection already
holds, and a page whose text is no longer the pinned one is left out unless
`--accept-changes` is given, which adds it beside the old one.

Exit status: 0 every page wanted is there, 1 something is not, 2 bad
configuration.
"""

import argparse
import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from http.client import HTTPException
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

import corpus

# A sleeping free service takes about a minute to answer.
_TIMEOUT_SECONDS = 90
_RETRY_DELAYS = (5, 15, 30)
# What can go in a header: printable ASCII, no spaces.
_HEADER_VALUE = re.compile(r"[!-~]+")


def _say(line: str) -> None:
    sys.stdout.write(f"{line}\n")


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """Follow nothing: `urllib` would send the key on to the other address."""

    def redirect_request(self, *args: object, **kwargs: object) -> None:
        """Leave the redirect as the error status it is."""


class _Ingestion:
    """Ingestion's two write routes."""

    def __init__(self, url: str, key: str, sleep: Callable[[float], None]) -> None:
        parts = urlsplit(url)
        host = parts.hostname or ""
        local = host == "localhost" or _is_loopback(host)
        if parts.scheme != "https" and not (parts.scheme == "http" and local):
            msg = "INGESTION_BASE_URL must be https, or http to this machine"
            raise ValueError(msg)
        if not _HEADER_VALUE.fullmatch(key):
            msg = "WRITE_API_KEY is missing or cannot be sent as a header"
            raise ValueError(msg)
        self._url = url.rstrip("/")
        self._headers = {"Content-Type": "application/json", "X-API-Key": key}
        self._sleep = sleep
        self._opener = urllib.request.build_opener(_NoRedirects)

    def post(self, path: str, body: object) -> tuple[int, dict[str, object]]:
        """Return the status and the answer, trying a server's failure again.

        Status 0 is no answer at all.
        """
        request = urllib.request.Request(  # noqa: S310  # the scheme is checked
            self._url + path, json.dumps(body).encode(), self._headers
        )
        status, answer = self._once(request)
        for delay in _RETRY_DELAYS:
            if 0 < status < 500:
                break
            self._sleep(delay)
            status, answer = self._once(request)
        return status, answer

    def _once(self, request: urllib.request.Request) -> tuple[int, dict[str, object]]:
        try:
            try:
                with self._opener.open(request, timeout=_TIMEOUT_SECONDS) as response:
                    return response.status, _json(response.read())
            except urllib.error.HTTPError as error:
                with error:
                    return error.code, _json(error.read())
        except OSError, HTTPException:
            return 0, {}


def _is_loopback(host: str) -> bool:
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def _json(content: bytes) -> dict[str, object]:
    try:
        answer = json.loads(content)
    except ValueError:
        return {}
    return answer if isinstance(answer, dict) else {}


def main(
    argv: Sequence[str] | None = None,
    environment: Mapping[str, str] = os.environ,
    download: Callable[[str], str] = corpus.fetch,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Load the corpus and return the process's exit status."""
    arguments = _arguments(argv)
    ingestion = None
    if not (arguments.dry_run or arguments.pin):
        try:
            ingestion = _Ingestion(
                environment.get("INGESTION_BASE_URL", ""),
                environment.get("WRITE_API_KEY", "").strip(),
                sleep,
            )
        except ValueError as error:
            _say(str(error))
            return 2
    manifest = corpus.load(arguments.manifest)
    try:
        documents = corpus.prepare(manifest, download)
    except corpus.CorpusError as error:
        _say(str(error))
        return 1
    if arguments.pin:
        pages = tuple(replace(d.page, sha256=d.sha256) for d in documents)
        corpus.save(replace(manifest, pages=pages), arguments.manifest)
        _say(f"pinned {len(pages)} pages")
        return 0

    wanted: list[corpus.Document] = []
    complete = True
    for document in documents:
        if not (document.library.reusable or arguments.include_unlicensed):
            _say(f"left out, no licence to serve it: {document.page.url}")
        elif document.changed and not arguments.accept_changes:
            _say(f"left out, its text changed: {document.page.url}")
            complete = False
        else:
            wanted.append(document)
    if ingestion is None:
        _say(f"dry run: {len(wanted)} of {len(documents)} pages would be uploaded")
    elif not _upload(ingestion, wanted, arguments):
        complete = False
    return 0 if complete else 1


def _arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python tools/load_corpus.py")
    parser.add_argument("--manifest", type=Path, default=corpus.MANIFEST)
    parser.add_argument("--collection-id", type=UUID, help="load into this one")
    parser.add_argument("--collection-name", default="devtools-docs")
    parser.add_argument("--include-unlicensed", action="store_true")
    parser.add_argument("--accept-changes", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="upload nothing")
    parser.add_argument("--pin", action="store_true", help="rewrite the hashes")
    return parser.parse_args(argv)


def _upload(
    ingestion: _Ingestion,
    documents: Sequence[corpus.Document],
    arguments: argparse.Namespace,
) -> bool:
    collection = arguments.collection_id
    if collection is None:
        status, answer = ingestion.post(
            "/collections", {"name": arguments.collection_name}
        )
        if status == 409:
            _say(
                "that name is taken: pass its id with --collection-id. If the id "
                "was never printed, load into another --collection-name"
            )
            return False
        if status != 201:
            _say(f"could not create the collection: status {status}")
            return False
        collection = UUID(str(answer.get("collection_id")))
    _say(f"collection id (QUERY_COLLECTION_ID): {collection}")

    added = present = 0
    for document in documents:
        status, answer = ingestion.post(
            f"/collections/{collection}/documents", _body(document)
        )
        if status == 202:
            added += 1
        elif status == 409 and answer.get("code") == "duplicate_document":
            present += 1
        else:
            # A refused key or a lost collection would fail every page alike.
            _say(f"stopped at {document.page.url}: status {status}")
            return False
    _say(f"uploaded {added}, already there {present}")
    return True


def with_notice(document: corpus.Document) -> str:
    """Return the text with its source and licence, under its title if it has one.

    Added after the text was hashed, so the pins are of the page alone.
    """
    library = document.library
    link = f" ({library.licence_url})" if library.licence_url else ""
    notice = (
        f"Source: {document.page.url}. {library.copyright_notice}. "
        f"Licence: {library.licence}{link}. "
        "Converted to Markdown and modified from the original."
    )
    title, _, rest = document.text.partition("\n\n")
    if title.startswith("# "):
        return f"{title}\n\n{notice}\n\n{rest}"
    return f"{notice}\n\n{document.text}"


def _body(document: corpus.Document) -> dict[str, object]:
    return {
        "content": base64.b64encode(with_notice(document).encode()).decode("ascii"),
        "metadata": {
            "source_library": document.page.library,
            "doc_type": document.page.doc_type,
            "library_version": document.library.version,
            "source_url": document.page.url,
        },
    }


if __name__ == "__main__":
    sys.exit(main())
