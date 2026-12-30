"""`POST /uploads`: ask about a document of your own, until midnight UTC. ADR 0017.

The body is the file itself, without its name. The log line never holds anything
of the document, nor the id that gives access to it.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Body, Security
from fastapi.responses import JSONResponse

from rag_retrieval.api.limits import Refusal, UploadLimits, next_midnight
from rag_retrieval.api.refusals import (
    KEY_HEADER,
    WRONG_KEY,
    refusal_response,
    unavailable,
)
from rag_retrieval.api.schemas import UploadResponse
from rag_retrieval.application.answer_query import AnswerQuery
from rag_retrieval.application.upload_document import UploadDocument
from rag_retrieval.domain.errors import (
    AnswerUnavailable,
    DocumentRefusal,
    DocumentRefused,
)
from rag_retrieval.domain.ports import TemporaryStore

_log = logging.getLogger("rag_retrieval.api")

MAX_BYTES = 2 * 1024 * 1024
# Two megabytes over a slow phone.
DEADLINE_SECONDS = 60.0


@dataclass(frozen=True, slots=True)
class Uploads:
    """The use cases over the store of uploaded documents, and that store."""

    upload: UploadDocument
    answer: AnswerQuery
    store: TemporaryStore


NOT_FOUND = Refusal(
    HTTPStatus.NOT_FOUND,
    "upload_not_found",
    "That document has been deleted. Upload it again to ask about it.",
)

_REFUSALS = {
    DocumentRefusal.UNSUPPORTED: Refusal(
        HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
        "unsupported_document",
        "Send a PDF, or a text or Markdown file in UTF-8.",
    ),
    DocumentRefusal.UNREADABLE: Refusal(
        HTTPStatus.UNPROCESSABLE_ENTITY,
        "unreadable_document",
        "The PDF could not be read. It may be damaged or have a password.",
    ),
    DocumentRefusal.NO_TEXT: Refusal(
        HTTPStatus.UNPROCESSABLE_ENTITY,
        "document_without_text",
        "The document has no text. A scanned PDF is only pictures of it.",
    ),
    DocumentRefusal.TOO_LONG: Refusal(
        HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
        "document_too_long",
        "The document has too much text: the limit is 200,000 characters.",
    ),
}
_FAILED = Refusal(
    HTTPStatus.INTERNAL_SERVER_ERROR, "internal_error", "Something failed."
)


def uploads_router(
    uploads: Uploads,
    now: Callable[[], datetime],
    is_accepted: Callable[[str | None], bool],
    is_guest: Callable[[str | None], bool],
) -> APIRouter:
    """Build the route. The body limit has already refused what is too big."""
    router = APIRouter()
    limits = UploadLimits(now)

    @router.post("/uploads", response_model=UploadResponse, status_code=201)
    def upload(
        content: Annotated[bytes, Body(media_type="application/octet-stream")] = b"",
        key: Annotated[str | None, Security(KEY_HEADER)] = None,
    ) -> UploadResponse | JSONResponse:
        started = time.monotonic()
        if not is_accepted(key):
            return refused(WRONG_KEY, started)
        guest = is_guest(key)
        refusal = limits.admit(guest=guest)
        if refusal is not None:
            return refused(refusal, started)
        # A document refused for what it is has cost nothing.
        counted = True
        try:
            until = next_midnight(now())
            document = uploads.upload.execute(content, until)
        except DocumentRefused as error:
            counted = False
            return refused(_REFUSALS[error.reason], started)
        except AnswerUnavailable as error:
            return refused(unavailable(error, now()), started)
        except Exception as error:  # a defect; the line still has to be written
            return refused(_FAILED, started, type(error).__name__)
        finally:
            limits.release(guest=guest, counted=counted)
        if not uploads.store.contains(document.document_id):
            # Midnight came while it was being read.
            return refused(NOT_FOUND, started)
        _write(HTTPStatus.CREATED, started, passages=document.chunk_count)
        return UploadResponse(
            upload_id=document.document_id.value,
            passages=document.chunk_count,
            deleted_at=until,
        )

    def refused(
        refusal: Refusal, started: float, error: str | None = None
    ) -> JSONResponse:
        extra = {} if error is None else {"error": error}
        _write(refusal.status, started, code=refusal.code, **extra)
        return refusal_response(refusal)

    return router


def _write(status: HTTPStatus, started: float, **fields: object) -> None:
    duration = round(time.monotonic() - started, 3)
    _log.info(
        "upload", extra={"status": int(status), "duration_seconds": duration, **fields}
    )
