"""`POST /query` and `GET /health`. ADR 0014.

Endpoints are declared `def` (ADR 0003). The log line of a question never holds
the question, the answer or the text of an error.
"""

import logging
import math
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException

from rag_retrieval.api.schemas import QueryRequest, QueryResponse, to_response
from rag_retrieval.application.answer_query import AnswerQuery
from rag_retrieval.domain.errors import AnswerUnavailable, UnavailableReason
from rag_retrieval.domain.values import CollectionId, Query
from rag_retrieval.observability import collected_fields

_log = logging.getLogger("rag_retrieval.api")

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
) -> FastAPI:
    """Build the API over a use case and the one collection it is asked about."""
    app = FastAPI(title="devtools-rag retrieval")
    app.add_exception_handler(RequestValidationError, _invalid_request)
    app.add_exception_handler(HTTPException, _http_error)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/query", response_model=QueryResponse)
    def query(body: QueryRequest) -> JSONResponse:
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
                    headers["Retry-After"] = str(_seconds_to_midnight(now()))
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


def _seconds_to_midnight(now: datetime) -> int:
    """Count the seconds to 00:00 UTC, when the free allowance renews."""
    today = now.astimezone(UTC)
    midnight = today.replace(hour=0, minute=0, second=0, microsecond=0)
    return math.ceil((midnight + timedelta(days=1) - today).total_seconds())
