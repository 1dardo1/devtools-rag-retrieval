"""`POST /query`, `GET /corpus`, `GET /health` and the page at `/`. ADR 0014.

Endpoints are declared `def` (ADR 0003). The log line of a question never holds
the question, the answer or the text of an error.
"""

import logging
import secrets
import time
from collections.abc import Callable
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Annotated

from fastapi import FastAPI, Request, Security
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.security import APIKeyHeader
from starlette.exceptions import HTTPException

from rag_retrieval.api.body_limit import BodyLimit
from rag_retrieval.api.corpus import corpus_router
from rag_retrieval.api.limits import Limits, Refusal, seconds_to_midnight
from rag_retrieval.api.page import PAGE, PAGE_HEADERS
from rag_retrieval.api.schemas import QueryRequest, QueryResponse, to_response
from rag_retrieval.application.answer_query import AnswerQuery
from rag_retrieval.application.describe_corpus import DescribeCorpus
from rag_retrieval.domain.errors import AnswerUnavailable, UnavailableReason
from rag_retrieval.domain.values import CollectionId, Query
from rag_retrieval.observability import collected_fields

_log = logging.getLogger("rag_retrieval.api")

_MAX_BODY_BYTES = 4096

_KEY_HEADER = APIKeyHeader(name="X-API-Key", auto_error=False)
_WRONG_KEY = Refusal(
    HTTPStatus.UNAUTHORIZED,
    "invalid_api_key",
    "Send the access key in the X-API-Key header.",
)

_REFUSALS = {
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


def create_app(
    answer_query: AnswerQuery,
    collection_id: CollectionId,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    *,
    api_key: str | None = None,
    guest_key: str | None = None,
    describe_corpus: DescribeCorpus | None = None,
) -> FastAPI:
    """Build the API over a use case and the one collection it is asked about.

    With an `api_key`, a question is accepted only with that key, or with the
    `guest_key`, which has a day's limit of its own. With `describe_corpus`, there
    is a `GET /corpus`.
    """
    app = FastAPI(title="devtools-rag retrieval")
    app.add_exception_handler(RequestValidationError, _invalid_request)
    app.add_exception_handler(HTTPException, _http_error)
    app.add_middleware(BodyLimit, max_bytes=_MAX_BODY_BYTES)
    limits = Limits(now)
    if describe_corpus is not None:
        app.include_router(corpus_router(describe_corpus, collection_id, now))

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/", include_in_schema=False)
    def page() -> HTMLResponse:
        return HTMLResponse(PAGE, headers=PAGE_HEADERS)

    @app.post("/query", response_model=QueryResponse)
    def query(
        body: QueryRequest, key: Annotated[str | None, Security(_KEY_HEADER)] = None
    ) -> JSONResponse:
        # Before the limits, so that a wrong key spends none of them.
        guest = guest_key is not None and _same(key, guest_key)
        if api_key is not None and not guest and not _same(key, api_key):
            return _refused(_WRONG_KEY)
        refusal = limits.admit(guest=guest)
        if refusal is not None:
            return _refused(refusal)
        try:
            return answer(body)
        finally:
            limits.release()

    def answer(body: QueryRequest) -> JSONResponse:
        started = time.monotonic()
        headers: dict[str, str] = {}
        sources = 0
        failure: dict[str, object] = {}
        with collected_fields() as fields:
            try:
                answer = answer_query.execute(Query(body.question, collection_id))
                response = to_response(answer)
                status, content = HTTPStatus.OK, response.model_dump(mode="json")
                sources = len(response.sources)
            except AnswerUnavailable as error:
                status, detail = _REFUSALS[error.reason]
                content = {"code": error.reason.value, "detail": detail}
                failure = {"code": error.reason.value}
                if error.reason is UnavailableReason.ALLOWANCE_SPENT:
                    headers["Retry-After"] = str(seconds_to_midnight(now()))
            except Exception as error:
                # Anything else is a defect; the line still has to be written.
                status = HTTPStatus.INTERNAL_SERVER_ERROR
                content = {"code": "internal_error", "detail": "Something failed."}
                failure = {"error": type(error).__name__}
        _log.info(
            "question",
            extra={
                "status": int(status),
                "duration_seconds": round(time.monotonic() - started, 3),
                "sources": sources,
                **failure,
                **fields,
            },
        )
        return JSONResponse(content, status_code=status, headers=headers)

    return app


def _same(sent: str | None, expected: str) -> bool:
    """Compare in constant time; bytes, because a header may not be ASCII."""
    return sent is not None and secrets.compare_digest(sent.encode(), expected.encode())


def _refused(refusal: Refusal) -> JSONResponse:
    """Log and answer a question that was not accepted."""
    _log.info(
        "question",
        extra={
            "status": int(refusal.status),
            "duration_seconds": 0.0,
            "sources": 0,
            "code": refusal.code,
        },
    )
    headers: dict[str, str] = {}
    if refusal.retry_after is not None:
        headers["Retry-After"] = str(refusal.retry_after)
    return JSONResponse(
        {"code": refusal.code, "detail": refusal.detail},
        status_code=refusal.status,
        headers=headers,
    )


def _invalid_request(
    request: Request,  # noqa: ARG001  # Starlette's handler signature
    exc: Exception,  # noqa: ARG001
) -> JSONResponse:
    """Refuse without repeating what was sent."""
    return JSONResponse(
        {
            "code": "invalid_request",
            "detail": "Send a JSON object with a question of 1 to 500 characters.",
        },
        status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
    )


async def _http_error(request: Request, exc: Exception) -> Response:
    """Treat a body FastAPI could not read as any other invalid request.

    It answers `400` to one, such as bytes that are not UTF-8.
    """
    assert isinstance(exc, HTTPException)  # noqa: S101  # registered for it only
    if exc.status_code == HTTPStatus.BAD_REQUEST:
        return _invalid_request(request, exc)
    return await http_exception_handler(request, exc)
