"""The refusals every route shares, and how one is answered."""

from datetime import datetime
from http import HTTPStatus

from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader

from rag_retrieval.api.limits import Refusal, seconds_to_midnight
from rag_retrieval.domain.errors import AnswerUnavailable, UnavailableReason

KEY_HEADER = APIKeyHeader(name="X-API-Key", auto_error=False)
WRONG_KEY = Refusal(
    HTTPStatus.UNAUTHORIZED,
    "invalid_api_key",
    "Send the access key in the X-API-Key header.",
)

_UNAVAILABLE = {
    UnavailableReason.ALLOWANCE_SPENT: (
        HTTPStatus.SERVICE_UNAVAILABLE,
        "Today's free allowance is spent.",
    ),
    UnavailableReason.TEMPORARILY_UNAVAILABLE: (
        HTTPStatus.SERVICE_UNAVAILABLE,
        "A provider is unreachable or busy. Try again later.",
    ),
    UnavailableReason.PROVIDER_ERROR: (
        HTTPStatus.BAD_GATEWAY,
        "A provider could not do its part of the answer.",
    ),
}


def unavailable(error: AnswerUnavailable, now: datetime) -> Refusal:
    """Say which provider failure it was, and when to try again if known."""
    status, detail = _UNAVAILABLE[error.reason]
    spent = error.reason is UnavailableReason.ALLOWANCE_SPENT
    wait = seconds_to_midnight(now) if spent else None
    return Refusal(status, error.reason.value, detail, wait)


def refusal_body(refusal: Refusal) -> dict[str, object]:
    """Return the JSON of a refusal."""
    return {"code": refusal.code, "detail": refusal.detail}


def retry_after(refusal: Refusal) -> dict[str, str]:
    """Return the `Retry-After` header, if there is something to wait for."""
    if refusal.retry_after is None:
        return {}
    return {"Retry-After": str(refusal.retry_after)}


def refusal_response(refusal: Refusal) -> JSONResponse:
    """Answer with a refusal."""
    return JSONResponse(
        refusal_body(refusal),
        status_code=refusal.status,
        headers=retry_after(refusal),
    )
