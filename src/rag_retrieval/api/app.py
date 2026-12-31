"""The query API's routes and the page at `/`. ADR 0014, and 0017 for uploads.

Endpoints are declared `def` (ADR 0003). The log line of a question never holds
the question, the answer or the text of an error, and an upload's never holds
anything of the document, nor its id.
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
from starlette.exceptions import HTTPException

from rag_retrieval.api.allowance import Allowance, allowance_router
from rag_retrieval.api.body_limit import BodyLimit, LargerBody
from rag_retrieval.api.corpus import corpus_router
from rag_retrieval.api.limits import Limits, Refusal
from rag_retrieval.api.page import PAGE, PAGE_HEADERS
from rag_retrieval.api.refusals import (
    KEY_HEADER,
    WRONG_KEY,
    refusal_body,
    refusal_response,
    retry_after,
    unavailable,
)
from rag_retrieval.api.schemas import QueryRequest, QueryResponse, to_response
from rag_retrieval.api.uploads import (
    DEADLINE_SECONDS,
    MAX_BYTES,
    NOT_FOUND,
    Uploads,
    uploads_router,
)
from rag_retrieval.application.answer_query import AnswerQuery
from rag_retrieval.application.describe_corpus import DescribeCorpus
from rag_retrieval.domain.errors import AnswerUnavailable, UnavailableReason
from rag_retrieval.domain.values import CollectionId, DocumentId, Query
from rag_retrieval.observability import collected_fields

_log = logging.getLogger("rag_retrieval.api")

_MAX_BODY_BYTES = 4096


def create_app(
    answer_query: AnswerQuery,
    collection_id: CollectionId,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    *,
    api_key: str | None = None,
    guest_key: str | None = None,
    describe_corpus: DescribeCorpus | None = None,
    uploads: Uploads | None = None,
    probe_allowance: Callable[[], object] | None = None,
) -> FastAPI:
    """Build the API over a use case and the one collection it is asked about.

    With an `api_key`, a question is accepted only with that key, or with the
    `guest_key`, which has a day's limit of its own. With `describe_corpus`, there
    is a `GET /corpus`; with `uploads`, which need an `api_key`, a `POST /uploads`;
    with `probe_allowance`, a `GET /allowance`.
    """
    if uploads is not None and api_key is None:
        msg = "uploads need an access key"
        raise ValueError(msg)

    def is_guest(key: str | None) -> bool:
        return guest_key is not None and _same(key, guest_key)

    def is_accepted(key: str | None) -> bool:
        return api_key is None or is_guest(key) or _same(key, api_key)

    app = FastAPI(title="devtools-rag retrieval")
    app.add_exception_handler(RequestValidationError, _invalid_request)
    app.add_exception_handler(HTTPException, _http_error)
    larger = LargerBody(
        "/uploads",
        MAX_BYTES,
        DEADLINE_SECONDS,
        lambda headers: is_accepted(headers.get(b"x-api-key", b"").decode("latin-1")),
    )
    app.add_middleware(
        BodyLimit,
        max_bytes=_MAX_BODY_BYTES,
        larger=None if uploads is None else larger,
    )
    limits = Limits(now)
    if describe_corpus is not None:
        app.include_router(corpus_router(describe_corpus, collection_id, now))

    allowance = Allowance(now, probe_allowance or (lambda: None))
    if probe_allowance is not None:
        app.include_router(allowance_router(allowance, now))

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/", include_in_schema=False)
    def page() -> HTMLResponse:
        return HTMLResponse(PAGE, headers=PAGE_HEADERS)

    @app.post("/query", response_model=QueryResponse)
    def query(
        body: QueryRequest, key: Annotated[str | None, Security(KEY_HEADER)] = None
    ) -> JSONResponse:
        # Before the limits, so that a wrong key spends none of them.
        if not is_accepted(key):
            return _refused(WRONG_KEY)
        use_case, collection = answer_query, collection_id
        if body.upload_id is not None:
            if uploads is None or not uploads.store.contains(
                DocumentId(body.upload_id)
            ):
                return _refused(NOT_FOUND)
            use_case, collection = uploads.answer, CollectionId(body.upload_id)
        refusal = limits.admit(guest=is_guest(key))
        if refusal is not None:
            return _refused(refusal)
        try:
            return answer(use_case, Query(body.question, collection))
        finally:
            limits.release()

    def answer(use_case: AnswerQuery, query: Query) -> JSONResponse:
        started = time.monotonic()
        headers: dict[str, str] = {}
        sources = 0
        failure: dict[str, object] = {}
        with collected_fields() as fields:
            try:
                answer = use_case.execute(query)
                allowance.record(spent=False)
                response = to_response(answer)
                status, content = HTTPStatus.OK, response.model_dump(mode="json")
                sources = len(response.sources)
            except AnswerUnavailable as error:
                if error.reason is UnavailableReason.ALLOWANCE_SPENT:
                    allowance.record(spent=True)
                refusal = unavailable(error, now())
                status, content = refusal.status, refusal_body(refusal)
                failure = {"code": refusal.code}
                headers = retry_after(refusal)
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

    if uploads is not None:
        app.include_router(uploads_router(uploads, now, is_accepted, is_guest))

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
    return refusal_response(refusal)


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
