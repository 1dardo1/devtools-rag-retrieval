"""What `POST /query` takes and returns."""

from datetime import datetime
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from rag_retrieval.domain.entities import Answer


class QueryRequest(BaseModel):
    """A question. The server chooses the collection (ADR 0014)."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=500)
    # Of a document from `POST /uploads`, to ask about it alone.
    upload_id: UUID | None = None


class Source(BaseModel):
    """A passage the answer was grounded on, described by stored metadata."""

    number: int
    document_id: UUID
    source_library: str
    library_version: str | None
    doc_type: str
    source_url: str | None


class UploadResponse(BaseModel):
    """What to send to ask about the document, and until when."""

    upload_id: UUID
    passages: int
    deleted_at: datetime


class QueryResponse(BaseModel):
    """The answer, as plain text, and what it cites."""

    answer: str
    sources: list[Source]


def to_response(answer: Answer) -> QueryResponse:
    """Return the answer, its sources numbered as the model saw them."""
    return QueryResponse(
        answer=answer.text,
        sources=[
            Source(
                number=number,
                document_id=hit.chunk.document_id.value,
                source_library=hit.metadata.source_library,
                library_version=hit.metadata.library_version,
                doc_type=hit.metadata.doc_type,
                source_url=_web_address(hit.metadata.source_url),
            )
            for number, hit in enumerate(answer.grounded_on, start=1)
        ],
    )


def _web_address(url: str | None) -> str | None:
    """Keep a URL only if it is `http` or `https`: an uploader wrote it."""
    if url is None:
        return None
    try:
        scheme = urlsplit(url).scheme
    except ValueError:
        return None
    return url if scheme in ("http", "https") else None
