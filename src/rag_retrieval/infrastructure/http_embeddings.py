"""What both embedding adapters share: batches, retries and checks (ADR 0007).

The standard library's `urllib`, as the content fetch (ADR 0010).
"""

import json
import logging
import math
import time
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence
from email.message import Message
from http import HTTPStatus
from http.client import HTTPException
from typing import IO
from urllib.parse import urlsplit

from rag_retrieval.domain.errors import AnswerUnavailable, UnavailableReason
from rag_retrieval.domain.values import Embedding

DIMENSIONS = 1024
_BATCH_SIZE = 32
# A guess at where a model starts to truncate. Only a warning depends on it.
_LONG_TEXT_CHARACTERS = 20_000
_PASSAGE_RETRY_DELAYS_SECONDS = (1, 2, 4)
# A person is waiting for the answer.
_QUESTION_RETRY_DELAYS_SECONDS = (1,)
TIMEOUT_SECONDS = 90.0
# A question has a person waiting (query proposal, decision 9).
_QUESTION_TIMEOUT_SECONDS = 30.0

_log = logging.getLogger(__name__)


class EmbeddingError(Exception):
    """The texts could not be embedded."""


class _TemporaryError(Exception):
    """A failure worth another attempt."""


class _AllowanceSpentError(EmbeddingError):
    """The provider's allowance is spent: another attempt would be refused too."""


class _QuestionNotEmbeddedError(EmbeddingError, AnswerUnavailable):
    """An `EmbeddingError` a person is waiting on, so it also says why."""

    def __init__(self, error: EmbeddingError) -> None:
        """Keep the message, and call a failure that was retried temporary."""
        if isinstance(error, _AllowanceSpentError):
            reason = UnavailableReason.ALLOWANCE_SPENT
        elif isinstance(error.__cause__, _TemporaryError):
            reason = UnavailableReason.TEMPORARILY_UNAVAILABLE
        else:
            reason = UnavailableReason.PROVIDER_ERROR
        AnswerUnavailable.__init__(self, reason)
        self.args = error.args


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """Follow nothing: `urllib` would send the token on to the other address."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: Message,
        newurl: str,
    ) -> None:
        """Leave the redirect as the error status it is."""


class HttpEmbeddings(ABC):
    """An `EmbeddingProvider` that POSTs JSON; a subclass says what and how."""

    def __init__(
        self,
        url: str,
        headers: Mapping[str, str],
        timeout: float,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Take the endpoint; `timeout` bounds each socket operation.

        A question's request never waits longer than 30 seconds.
        """
        if urlsplit(url).scheme not in ("http", "https"):
            msg = "the embedding URL must be an http or https URL"
            raise ValueError(msg)
        self._url = url
        self._headers = {"Content-Type": "application/json", **headers}
        self._timeout = timeout
        self._sleep = sleep
        self._opener = urllib.request.build_opener(_NoRedirects)

    def embed_passages(self, texts: Sequence[str]) -> Sequence[Embedding]:
        """Return one embedding per text, in the same order.

        A batch that fails raises, and nothing is returned.
        """
        for text in texts:
            if len(text) > _LONG_TEXT_CHARACTERS:
                _log.warning(
                    "text may be truncated by the embedding model",
                    extra={"characters": len(text)},
                )
        embeddings: list[Embedding] = []
        for start in range(0, len(texts), _BATCH_SIZE):
            batch = list(texts[start : start + _BATCH_SIZE])
            embeddings += self._embed(
                batch, _PASSAGE_RETRY_DELAYS_SECONDS, self._timeout
            )
        return embeddings

    def embed_question(self, question: str) -> Embedding:
        """Return the question's embedding; `bge-m3` needs no instruction."""
        try:
            [embedding] = self._embed(
                [question],
                _QUESTION_RETRY_DELAYS_SECONDS,
                min(self._timeout, _QUESTION_TIMEOUT_SECONDS),
            )
        except EmbeddingError as error:
            raise _QuestionNotEmbeddedError(error) from error
        return embedding

    @abstractmethod
    def _request_body(self, texts: list[str]) -> dict[str, object]:
        """Return the JSON to send for these texts."""

    @abstractmethod
    def _vectors(self, answer: dict[str, object]) -> object:
        """Return what the answer holds where the vectors should be."""

    def _is_allowance_spent(
        self,
        refusal: urllib.error.HTTPError,  # noqa: ARG002  # for a subclass
    ) -> bool:
        """Say whether this refusal means no more today. Only a hosted one can."""
        return False

    def _embed(
        self, texts: list[str], delays: Sequence[float], timeout: float
    ) -> list[Embedding]:
        data = json.dumps(self._request_body(texts)).encode()
        for delay in delays:
            try:
                return self._read(self._post(data, timeout), len(texts))
            except _TemporaryError:
                self._sleep(delay)
        try:
            return self._read(self._post(data, timeout), len(texts))
        except _TemporaryError as error:
            msg = "the embedding provider could not be reached or is refusing"
            raise EmbeddingError(msg) from error

    def _post(self, data: bytes, timeout: float) -> bytes:
        """Make one request."""
        request = urllib.request.Request(  # noqa: S310  # the scheme is checked
            self._url, data=data, headers=self._headers, method="POST"
        )
        try:
            try:
                with self._opener.open(request, timeout=timeout) as response:
                    content: bytes = response.read()
            except urllib.error.HTTPError as error:
                with error:
                    raise self._failure(error) from error
        # No connection, a timeout, or a body cut short.
        except (OSError, HTTPException) as error:
            raise _TemporaryError from error
        return content

    def _failure(self, error: urllib.error.HTTPError) -> Exception:
        """Turn an error status into what `_embed` does about it."""
        if self._is_allowance_spent(error):
            msg = "the embedding provider's allowance is spent"
            return _AllowanceSpentError(msg)
        if (
            error.code == HTTPStatus.TOO_MANY_REQUESTS
            or error.code >= HTTPStatus.INTERNAL_SERVER_ERROR
        ):
            return _TemporaryError()
        # Not the body: it may repeat what was sent.
        msg = f"the embedding provider answered {error.code}"
        return EmbeddingError(msg)

    def _read(self, content: bytes, expected: int) -> list[Embedding]:
        """Check there is one vector of `DIMENSIONS` numbers per text."""
        try:
            answer = json.loads(content)
        except ValueError as error:
            msg = "the embedding provider's answer is not JSON"
            raise EmbeddingError(msg) from error
        vectors = self._vectors(answer) if isinstance(answer, dict) else None
        if not isinstance(vectors, list) or len(vectors) != expected:
            msg = "the embedding provider did not return one vector per text"
            raise EmbeddingError(msg)
        if not all(_is_vector(vector) for vector in vectors):
            msg = f"an embedding is not {DIMENSIONS} finite numbers"
            raise EmbeddingError(msg)
        return [Embedding(tuple(map(float, vector))) for vector in vectors]


def _is_vector(vector: object) -> bool:
    return (
        isinstance(vector, list)
        and len(vector) == DIMENSIONS
        and all(type(v) in (int, float) and math.isfinite(v) for v in vector)
    )
