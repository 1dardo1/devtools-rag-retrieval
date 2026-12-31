"""`bge-m3` on Cloudflare Workers AI (ADR 0007).

A real call (GitHub Actions run 52719611147, 2026-12-30) confirmed the request,
`{"text": [...], "truncate_inputs": true}`, and the answer: the vectors of 1,024
numbers in `result.data`, beside `success`. It sent two short texts. **Not
observed:** a batch of 32, the truncation of a long text, and the refusal of a
spent allowance (429, code 3036), which comes from Cloudflare's errors page.
"""

import re
import time
import urllib.error
from collections.abc import Callable
from http import HTTPStatus
from urllib.parse import quote

from rag_retrieval.infrastructure.cloudflare_errors import (
    ALLOWANCE_SPENT,
    internal_codes,
    log_refusal,
    log_unreachable,
)
from rag_retrieval.infrastructure.http_embeddings import (
    TIMEOUT_SECONDS,
    HttpEmbeddings,
)

_MODEL = "@cf/baai/bge-m3"
_API_URL = "https://api.cloudflare.com/client/v4"
# No more than this of an error's body is read, to find its code.
_MAX_ERROR_BYTES = 1_000_000
# What can go in a header: printable ASCII, no spaces.
_HEADER_VALUE = re.compile(r"[!-~]+")


class CloudflareEmbeddings(HttpEmbeddings):
    """An `EmbeddingProvider` over Workers AI's REST API."""

    def __init__(
        self,
        account_id: str,
        api_token: str,
        base_url: str = _API_URL,
        timeout: float = TIMEOUT_SECONDS,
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
        account = quote(account_id, safe="")
        url = f"{base_url}/accounts/{account}/ai/run/{_MODEL}"
        headers = {"Authorization": f"Bearer {api_token}"}
        super().__init__(url, headers, timeout, sleep)

    def _request_body(self, texts: list[str]) -> dict[str, object]:
        return {"text": texts, "truncate_inputs": True}

    def _vectors(self, answer: dict[str, object]) -> object:
        result = answer.get("result")
        if answer.get("success") is not True or not isinstance(result, dict):
            return None
        return result.get("data")

    def _is_allowance_spent(self, refusal: urllib.error.HTTPError) -> bool:
        # The body is only searched for the code, never repeated.
        codes = internal_codes(refusal.read(_MAX_ERROR_BYTES))
        log_refusal(_MODEL, refusal.code, codes)
        return refusal.code == HTTPStatus.TOO_MANY_REQUESTS and ALLOWANCE_SPENT in codes

    def _unreachable(self, error: Exception) -> None:
        log_unreachable(_MODEL, error)
