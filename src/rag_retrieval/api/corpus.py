"""`GET /corpus`: what questions can be about. It needs no key. ADR 0014.

The answer is kept for a while, so that however often it is asked for, the vector
store is read a few times an hour. A failure is kept too, for less.
"""

import threading
from collections.abc import Callable
from datetime import datetime, timedelta
from http import HTTPStatus

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from rag_retrieval.application.describe_corpus import DescribeCorpus
from rag_retrieval.domain.errors import AnswerUnavailable
from rag_retrieval.domain.values import CollectionId

_KEPT_FOR = timedelta(minutes=10)
_FAILURE_KEPT_FOR = timedelta(seconds=30)


class DocumentType(BaseModel):
    """How many pages there are of one type."""

    doc_type: str
    documents: int


class LibraryContent(BaseModel):
    """What is held of one library."""

    source_library: str
    library_version: str | None
    documents: int
    passages: int
    doc_types: list[DocumentType]


class CorpusResponse(BaseModel):
    """What is held, by library."""

    documents: int
    passages: int
    libraries: list[LibraryContent]


def corpus_router(
    describe: DescribeCorpus,
    collection_id: CollectionId,
    now: Callable[[], datetime],
) -> APIRouter:
    """Build the route over the use case."""
    router = APIRouter()
    lock = threading.Lock()
    kept: tuple[datetime, CorpusResponse | None] | None = None

    @router.get("/corpus", response_model=CorpusResponse)
    def corpus() -> CorpusResponse | JSONResponse:
        nonlocal kept
        with lock:
            if kept is None or now() >= kept[0]:
                content = _read(describe, collection_id)
                duration = _FAILURE_KEPT_FOR if content is None else _KEPT_FOR
                kept = (now() + duration, content)
            content = kept[1]
        if content is None:
            return JSONResponse(
                {
                    "code": "temporarily_unavailable",
                    "detail": "The content could not be read. Try again later.",
                },
                status_code=HTTPStatus.SERVICE_UNAVAILABLE,
            )
        return content

    return router


def _read(
    describe: DescribeCorpus, collection_id: CollectionId
) -> CorpusResponse | None:
    try:
        summaries = describe.execute(collection_id)
    except AnswerUnavailable:
        return None
    return CorpusResponse(
        documents=sum(summary.documents for summary in summaries),
        passages=sum(summary.passages for summary in summaries),
        libraries=[
            LibraryContent(
                source_library=summary.source_library,
                library_version=summary.library_version,
                documents=summary.documents,
                passages=summary.passages,
                doc_types=[
                    DocumentType(doc_type=name, documents=count)
                    for name, count in summary.doc_types
                ],
            )
            for summary in summaries
        ],
    )
