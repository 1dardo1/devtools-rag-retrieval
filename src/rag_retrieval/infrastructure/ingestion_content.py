"""Fetch a document's bytes from ingestion over HTTP (contracts ADR 0010).

The standard library's `urllib`, and the failure handling retrieval ADR 0010
records.
"""

import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from email.message import Message
from http import HTTPStatus
from http.client import HTTPException
from typing import IO
from urllib.parse import urlsplit

from rag_retrieval.domain.values import DocumentId

# A cold start of the free instance can take close to a minute.
_TIMEOUT_SECONDS = 90.0
_RETRY_DELAYS_SECONDS = (1, 2, 4)


class ContentFetchError(Exception):
    """The content could not be fetched; the event has to be delivered again."""


class _TemporaryError(Exception):
    """A failure worth another attempt within the same fetch."""


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """Leave a redirect as the error status it is."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: Message,
        newurl: str,
    ) -> None:
        """Follow nothing: the URL comes from configuration and the id only."""


class HttpDocumentContentSource:
    """A `DocumentContentSource` over ingestion's content route."""

    def __init__(
        self,
        base_url: str,
        timeout: float = _TIMEOUT_SECONDS,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Take where ingestion is; `timeout` bounds each socket operation."""
        if urlsplit(base_url).scheme not in ("http", "https"):
            msg = "the ingestion base URL must be an http or https URL"
            raise ValueError(msg)
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._sleep = sleep
        self._opener = urllib.request.build_opener(_NoRedirects)

    def fetch(self, document_id: DocumentId) -> bytes | None:
        """Return the bytes, or `None` if ingestion has no such document.

        A temporary failure is retried after 1, 2 and 4 seconds. That failure,
        once the retries are spent, and any unexpected answer raise
        `ContentFetchError`.
        """
        url = f"{self._base_url}/documents/{document_id.value}/content"
        for delay in _RETRY_DELAYS_SECONDS:
            try:
                return self._get(url)
            except _TemporaryError:
                self._sleep(delay)
        try:
            return self._get(url)
        except _TemporaryError as error:
            msg = "ingestion's content could not be fetched"
            raise ContentFetchError(msg) from error

    def _get(self, url: str) -> bytes | None:
        """Make one request."""
        try:
            try:
                with self._opener.open(url, timeout=self._timeout) as response:
                    status: int = response.status
                    content: bytes = response.read()
            except urllib.error.HTTPError as error:
                with error:
                    if error.code >= HTTPStatus.INTERNAL_SERVER_ERROR:
                        raise _TemporaryError from error
                    if error.code == HTTPStatus.NOT_FOUND and _says_no_document(
                        error.read()
                    ):
                        return None
                    msg = f"ingestion answered {error.code} to a content request"
                    raise ContentFetchError(msg) from error
        # No connection, a timeout, or a body cut short.
        except (OSError, HTTPException) as error:
            raise _TemporaryError from error
        if status != HTTPStatus.OK:
            msg = f"ingestion answered {status} to a content request"
            raise ContentFetchError(msg)
        return content


def _says_no_document(body: bytes) -> bool:
    """Say whether a `404` is ingestion's own "there is no such document".

    Any other `404`, such as the one for a route that is not deployed, is not.
    """
    try:
        answer = json.loads(body)
    except ValueError:
        return False
    return isinstance(answer, dict) and answer.get("code") == "document_not_found"
