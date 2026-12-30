"""The vector store on Qdrant: one collection, hybrid search. ADR 0012."""

import logging
import re
from collections import Counter
from collections.abc import Sequence
from http import HTTPStatus
from ipaddress import ip_address
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid5

from pydantic import ValidationError
from qdrant_client import QdrantClient, models
from qdrant_client.common.client_exceptions import ResourceExhaustedResponse
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

from rag_retrieval.domain.entities import Chunk, IndexedDocument, RetrievedChunk
from rag_retrieval.domain.errors import AnswerUnavailable, UnavailableReason
from rag_retrieval.domain.values import (
    CollectionId,
    ContentHash,
    DocumentId,
    DocumentMetadata,
    Embedding,
    Query,
)

_log = logging.getLogger(__name__)

_VECTOR = "dense"
_SIZE = 1024
_UPSERT_SIZE = 64
_SCROLL_SIZE = 1000
# A guess, per search, before the two lists are merged.
_CANDIDATES = 20
# What can go in a header: printable ASCII, no spaces.
_HEADER_VALUE = re.compile(r"[!-~]+")

_INDEXES: dict[str, models.KeywordIndexParams | models.TextIndexParams] = {
    "collection_id": models.KeywordIndexParams(
        type=models.KeywordIndexType.KEYWORD, is_tenant=True
    ),
    "document_id": models.KeywordIndexParams(type=models.KeywordIndexType.KEYWORD),
    "text": models.TextIndexParams(
        type=models.TextIndexType.TEXT,
        tokenizer=models.TokenizerType.WORD,
        lowercase=True,
        stemmer=models.SnowballParams(
            type=models.Snowball.SNOWBALL, language=models.SnowballLanguage.ENGLISH
        ),
        stopwords=models.Language.ENGLISH,
        scoring=models.TextScoringParams(type=models.TextScoringType.BM25),
    ),
}


class VectorStoreError(Exception):
    """The collection that exists cannot hold these embeddings."""


def index_name(provider: str) -> str:
    """Name the collection of an embedding provider's vectors (ADR 0012)."""
    return f"chunks-{provider}-bge-m3"


def connect_qdrant(url: str, api_key: str | None) -> QdrantClient:
    """Build the client. It makes no request yet.

    An API key is refused over plain HTTP to another machine, and if it could not
    be sent as a header: the HTTP library's error would repeat it.
    """
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        msg = "the Qdrant URL must be an http or https URL"
        raise ValueError(msg)
    if api_key is not None:
        api_key = api_key.strip()
        if not _HEADER_VALUE.fullmatch(api_key):
            msg = "the Qdrant API key has characters no header can carry"
            raise ValueError(msg)
        if parts.scheme == "http" and not _is_this_machine(parts.hostname or ""):
            msg = "an API key is only sent over https, or to this machine"
            raise ValueError(msg)
    # The version check would make a request here and warn in plain text.
    return QdrantClient(url=url, api_key=api_key, check_compatibility=False)


def _is_this_machine(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def _matching(key: str, value: UUID) -> models.Filter:
    condition = models.FieldCondition(
        key=key, match=models.MatchValue(value=str(value))
    )
    return models.Filter(must=[condition])


class QdrantVectorStore:
    """A `VectorStore` and an `IndexedCorpus` in one Qdrant collection.

    There is one point per chunk.
    """

    def __init__(self, client: QdrantClient, collection: str) -> None:
        """Take the client and the collection's name."""
        self._client = client
        self._collection = collection

    def ensure_collection(self) -> None:
        """Create the collection and whichever index is missing.

        It always reads from the cluster, which is what keeps a free one in use.
        """
        if not self._client.collection_exists(self._collection):
            params = models.VectorParams(size=_SIZE, distance=models.Distance.COSINE)
            self._client.create_collection(
                self._collection, vectors_config={_VECTOR: params}
            )
        info = self._client.get_collection(self._collection)
        vectors = info.config.params.vectors
        held = vectors.get(_VECTOR) if isinstance(vectors, dict) else None
        if held is None or held.size != _SIZE:
            msg = f"the collection has no vector of {_SIZE} values"
            raise VectorStoreError(msg)
        for field, schema in _INDEXES.items():
            if field not in info.payload_schema:
                self._client.create_payload_index(
                    self._collection, field, field_schema=schema, wait=True
                )

    def contains(self, document_id: DocumentId) -> bool:
        """Say whether as many points are held as the document has chunks."""
        of_document = _matching("document_id", document_id.value)
        points, _ = self._client.scroll(
            self._collection,
            scroll_filter=of_document,
            limit=1,
            with_payload=["chunk_count"],
        )
        if not points or points[0].payload is None:
            return False
        held = self._client.count(
            self._collection, count_filter=of_document, exact=True
        )
        return bool(held.count == points[0].payload["chunk_count"])

    def store(
        self,
        document: IndexedDocument,
        chunks: Sequence[Chunk],
        embeddings: Sequence[Embedding],
    ) -> None:
        """Delete the document's points, then write the new ones."""
        points = [
            _point(document, chunk, embedding)
            for chunk, embedding in zip(chunks, embeddings, strict=True)
        ]
        of_document = _matching("document_id", document.document_id.value)
        self._client.delete(
            self._collection,
            models.FilterSelector(filter=of_document),
            wait=True,
        )
        for start in range(0, len(points), _UPSERT_SIZE):
            self._client.upsert(
                self._collection, points[start : start + _UPSERT_SIZE], wait=True
            )

    def search(
        self, query: Query, embedding: Embedding, limit: int
    ) -> Sequence[RetrievedChunk]:
        """Search by meaning and by words, and merge the two by rank.

        An index the consumer has not created yet holds nothing.
        """
        of_collection = _matching("collection_id", query.collection_id.value)
        by_meaning = models.Prefetch(
            query=list(embedding.values),
            using=_VECTOR,
            filter=of_collection,
            limit=_CANDIDATES,
        )
        by_words = models.Prefetch(
            query=models.TextQuery(text=query.question),
            using="text",
            filter=of_collection,
            limit=_CANDIDATES,
            # How rare a word is, is counted within the collection alone.
            params=models.SearchParams(
                idf=models.IdfCorpusParams(corpus=of_collection)
            ),
        )
        try:
            response = self._client.query_points(
                self._collection,
                prefetch=[by_meaning, by_words],
                query=models.FusionQuery(fusion=models.Fusion.RRF),
                limit=limit,
                with_payload=True,
            )
        except (
            ResourceExhaustedResponse,
            ResponseHandlingException,
            UnexpectedResponse,
        ) as error:
            if self._is_missing(error):
                _log.warning("the vector index does not exist yet")
                return []
            raise AnswerUnavailable(_reason(error)) from error
        return [_hit(point) for point in response.points]

    def documents(self, collection_id: CollectionId) -> Sequence[IndexedDocument]:
        """Read the metadata of every point, and count each document's.

        The count is of the points held, which a write cut short leaves lower
        than the number the document has.
        """
        held: dict[str, IndexedDocument] = {}
        counts: Counter[str] = Counter()
        offset = None
        while True:
            try:
                points, offset = self._client.scroll(
                    self._collection,
                    scroll_filter=_matching("collection_id", collection_id.value),
                    limit=_SCROLL_SIZE,
                    offset=offset,
                    with_payload=models.PayloadSelectorExclude(exclude=["text"]),
                )
            except (
                ResourceExhaustedResponse,
                ResponseHandlingException,
                UnexpectedResponse,
            ) as error:
                if self._is_missing(error):
                    return []
                raise AnswerUnavailable(_reason(error)) from error
            for point in points:
                payload = point.payload or {}
                key = payload["document_id"]
                counts[key] += 1
                held[key] = IndexedDocument(
                    DocumentId(UUID(key)),
                    collection_id,
                    ContentHash(payload["content_hash"]),
                    _metadata(payload),
                    counts[key],
                )
            if offset is None:
                return list(held.values())

    def _is_missing(self, error: Exception) -> bool:
        """Say whether a search failed because there is no collection.

        A `404` alone could be a wrong URL, so the server is asked.
        """
        if not isinstance(error, UnexpectedResponse):
            return False
        if error.status_code != HTTPStatus.NOT_FOUND:
            return False
        try:
            return not self._client.collection_exists(self._collection)
        except ResponseHandlingException, UnexpectedResponse:
            return False


def _reason(error: Exception) -> UnavailableReason:
    """Call a cluster that is away or busy temporary, anything else an error."""
    temporary = isinstance(error, ResourceExhaustedResponse)
    if isinstance(error, ResponseHandlingException):
        # It also wraps an answer the client could not read.
        temporary = not isinstance(error.source, ValidationError)
    if isinstance(error, UnexpectedResponse):
        status = error.status_code or 0
        temporary = (
            status == HTTPStatus.TOO_MANY_REQUESTS
            or status >= HTTPStatus.INTERNAL_SERVER_ERROR
        )
    if temporary:
        return UnavailableReason.TEMPORARILY_UNAVAILABLE
    return UnavailableReason.PROVIDER_ERROR


def _point(
    document: IndexedDocument, chunk: Chunk, embedding: Embedding
) -> models.PointStruct:
    metadata = document.metadata
    return models.PointStruct(
        # The same chunk of the same document always has the same id.
        id=str(uuid5(document.document_id.value, str(chunk.position))),
        vector={_VECTOR: list(embedding.values)},
        payload={
            "document_id": str(document.document_id.value),
            "collection_id": str(document.collection_id.value),
            "position": chunk.position,
            "text": chunk.text,
            "source_library": metadata.source_library,
            "doc_type": metadata.doc_type,
            "library_version": metadata.library_version,
            "source_url": metadata.source_url,
            "content_hash": document.content_hash.value,
            "chunk_count": document.chunk_count,
        },
    )


def _hit(point: models.ScoredPoint) -> RetrievedChunk:
    payload = point.payload or {}
    document_id = DocumentId(UUID(payload["document_id"]))
    chunk = Chunk(document_id, payload["position"], payload["text"])
    return RetrievedChunk(chunk, _metadata(payload), point.score)


def _metadata(payload: dict[str, Any]) -> DocumentMetadata:
    return DocumentMetadata(
        source_library=payload["source_library"],
        doc_type=payload["doc_type"],
        library_version=payload["library_version"],
        source_url=payload["source_url"],
    )
