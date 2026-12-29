"""`gemma-4-26b-a4b-it` on Cloudflare Workers AI (ADR 0006).

**Unverified: no real call has been made.** The route, the request's body, where
the answer and the token counts are, and where an error's internal code is are
assumptions, all in `_request_body`, `_text`, `_record_usage` and
`_internal_codes`. Check them with the call in the pull request before relying on
this adapter.
"""

import json
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from email.message import Message
from http import HTTPStatus
from http.client import HTTPException
from typing import IO
from urllib.parse import quote, urlsplit

from rag_retrieval.domain.entities import RetrievedChunk
from rag_retrieval.domain.errors import AnswerUnavailable, UnavailableReason
from rag_retrieval.infrastructure.prompt import chat_messages
from rag_retrieval.observability import record_fields

_API_URL = "https://api.cloudflare.com/client/v4"
_MODEL = "@cf/google/gemma-4-26b-a4b-it"
_TIMEOUT_SECONDS = 30.0
_RETRY_DELAY_SECONDS = 1
# Far above an answer of 800 tokens. No more than this is read.
_MAX_ANSWER_BYTES = 1_000_000
_ALLOWANCE_SPENT = "3036"
_NO_CAPACITY = "3040"
# What can go in a header: printable ASCII, no spaces.
_HEADER_VALUE = re.compile(r"[!-~]+")


class _TemporaryError(Exception):
    """A failure worth another attempt."""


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


class CloudflareLLM:
    """An `LLMClient` over Workers AI's OpenAI-compatible route."""

    def __init__(
        self,
        account_id: str,
        api_token: str,
        base_url: str = _API_URL,
        timeout: float = _TIMEOUT_SECONDS,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Take the account and its token, which is only ever sent as a header.

        The token is checked here: the HTTP library's error for a header it
        cannot send repeats the value.
        """
        account_id, api_token = account_id.strip(), api_token.strip()
        if not account_id or not _HEADER_VALUE.fullmatch(api_token):
            msg = "the Cloudflare account id or API token is missing or unusable"
            raise ValueError(msg)
        if urlsplit(base_url).scheme not in ("http", "https"):
            msg = "the Cloudflare URL must be an http or https URL"
            raise ValueError(msg)
        account = quote(account_id, safe="")
        self._url = f"{base_url}/accounts/{account}/ai/v1/chat/completions"
        self._headers = {
            "Authorization": f"Bearer {api_token}",
            "Content-Type": "application/json",
        }
        self._timeout = timeout
        self._sleep = sleep
        self._opener = urllib.request.build_opener(_NoRedirects)

    def answer(self, question: str, passages: Sequence[RetrievedChunk]) -> str:
        """Answer the question, grounded on the passages.

        A temporary failure is retried once. Raises `AnswerUnavailable`.
        """
        data = json.dumps(_request_body(question, passages)).encode()
        try:
            content = self._post(data)
        except _TemporaryError:
            self._sleep(_RETRY_DELAY_SECONDS)
            try:
                content = self._post(data)
            except _TemporaryError as error:
                reason = UnavailableReason.TEMPORARILY_UNAVAILABLE
                raise AnswerUnavailable(reason) from error
        return _read(content)

    def _post(self, data: bytes) -> bytes:
        """Make one request."""
        request = urllib.request.Request(  # noqa: S310  # the scheme is checked
            self._url, data=data, headers=self._headers, method="POST"
        )
        try:
            try:
                with self._opener.open(request, timeout=self._timeout) as response:
                    content: bytes = response.read(_MAX_ANSWER_BYTES + 1)
            except urllib.error.HTTPError as error:
                with error:
                    raise _failure(error.code, error.read(_MAX_ANSWER_BYTES)) from error
        # No connection, a timeout, or a body cut short.
        except (OSError, HTTPException) as error:
            raise _TemporaryError from error
        return content


def _request_body(
    question: str, passages: Sequence[RetrievedChunk]
) -> dict[str, object]:
    return {
        "model": _MODEL,
        "messages": chat_messages(question, passages),
        # The model thinks unless told not to, and thinking is billed as output.
        "chat_template_kwargs": {"enable_thinking": False},
        "max_completion_tokens": 800,
        "temperature": 0.2,
        "stream": False,
    }


def _failure(status: int, body: bytes) -> Exception:
    """Turn an error status into what `answer` does about it.

    The body is only searched for a code, never repeated.
    """
    if status == HTTPStatus.TOO_MANY_REQUESTS:
        codes = _internal_codes(body)
        if _ALLOWANCE_SPENT in codes:
            return AnswerUnavailable(UnavailableReason.ALLOWANCE_SPENT)
        if _NO_CAPACITY in codes:
            return _TemporaryError()
        return AnswerUnavailable(UnavailableReason.TEMPORARILY_UNAVAILABLE)
    if status == HTTPStatus.REQUEST_TIMEOUT or status >= (
        HTTPStatus.INTERNAL_SERVER_ERROR
    ):
        return _TemporaryError()
    return AnswerUnavailable(UnavailableReason.PROVIDER_ERROR)


def _internal_codes(body: bytes) -> set[str]:
    """Read Cloudflare's codes from `errors[].code` or `error.code`."""
    try:
        answer = json.loads(body)
    except ValueError:
        return set()
    if not isinstance(answer, dict):
        return set()
    errors = answer.get("errors")
    found = errors if isinstance(errors, list) else []
    return {
        str(error.get("code"))
        for error in [*found, answer.get("error")]
        if isinstance(error, dict)
    }


def _read(content: bytes) -> str:
    """Return the answer's text, and record the tokens it cost."""
    answer: object = None
    if len(content) <= _MAX_ANSWER_BYTES:
        try:
            answer = json.loads(content)
        except ValueError:
            answer = None
    text = _text(answer)
    if not isinstance(text, str) or not text.strip():
        raise AnswerUnavailable(UnavailableReason.PROVIDER_ERROR)
    _record_usage(answer)
    return text


def _text(answer: object) -> object:
    """Return `choices[0].message.content`, or `None` if it is not there."""
    choices = answer.get("choices") if isinstance(answer, dict) else None
    first = choices[0] if isinstance(choices, list) and choices else None
    message = first.get("message") if isinstance(first, dict) else None
    return message.get("content") if isinstance(message, dict) else None


def _record_usage(answer: object) -> None:
    usage = answer.get("usage") if isinstance(answer, dict) else None
    if isinstance(usage, dict):
        for name in ("prompt_tokens", "completion_tokens"):
            if type(usage.get(name)) is int:
                record_fields(**{name: usage[name]})
