"""Hand-written, in-memory implementations of the ports."""

from collections.abc import Sequence
from datetime import datetime

from rag_retrieval.domain.entities import Chunk, IndexedDocument, RetrievedChunk
from rag_retrieval.domain.values import DocumentId, Embedding, Query


class InMemoryContentSource:
    def __init__(self) -> None:
        self.contents: dict[DocumentId, bytes] = {}
        self.fetched: list[DocumentId] = []
        self.failure: BaseException | None = None

    def fetch(self, document_id: DocumentId) -> bytes | None:
        self.fetched.append(document_id)
        if self.failure:
            raise self.failure
        return self.contents.get(document_id)


class ParagraphChunker:
    """One chunk per paragraph. It knows nothing about code blocks."""

    def split(self, text: str) -> Sequence[str]:
        return [part.strip() for part in text.split("\n\n") if part.strip()]


class LengthEmbeddings:
    """A text's embedding is its length, so a test can tell which is whose."""

    def embed_passages(self, texts: Sequence[str]) -> Sequence[Embedding]:
        return [self.embed_question(text) for text in texts]

    def embed_question(self, question: str) -> Embedding:
        return Embedding((float(len(question)),))


class InMemoryVectorStore:
    def __init__(self) -> None:
        self.documents: dict[DocumentId, IndexedDocument] = {}
        self.entries: dict[DocumentId, list[tuple[Chunk, Embedding]]] = {}

    def contains(self, document_id: DocumentId) -> bool:
        return document_id in self.documents

    def store(
        self,
        document: IndexedDocument,
        chunks: Sequence[Chunk],
        embeddings: Sequence[Embedding],
    ) -> None:
        self.entries[document.document_id] = list(zip(chunks, embeddings, strict=True))
        self.documents[document.document_id] = document

    def search(
        self, query: Query, embedding: Embedding, limit: int
    ) -> Sequence[RetrievedChunk]:
        """Nearest first, by how close the two lengths are."""
        asked = embedding.values[0]
        found = [
            RetrievedChunk(chunk, document.metadata, -abs(held.values[0] - asked))
            for document_id, document in self.documents.items()
            if document.collection_id == query.collection_id
            for chunk, held in self.entries[document_id]
        ]
        return sorted(found, key=lambda hit: hit.score, reverse=True)[:limit]


class KeepingStore(InMemoryVectorStore):
    """A `TemporaryStore` that never forgets, and says until when it would."""

    def __init__(self) -> None:
        super().__init__()
        self.until: datetime | None = None

    def keep(
        self,
        document: IndexedDocument,
        chunks: Sequence[Chunk],
        embeddings: Sequence[Embedding],
        until: datetime,
    ) -> None:
        self.until = until
        self.store(document, chunks, embeddings)


class RecordingLLM:
    """Answers with a fixed text and keeps what it was asked."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, tuple[RetrievedChunk, ...]]] = []

    def answer(self, question: str, passages: Sequence[RetrievedChunk]) -> str:
        self.asked.append((question, tuple(passages)))
        return "the model's answer"


class FixedRewriter:
    """Returns the same queries whatever it is asked."""

    def __init__(self, *queries: str) -> None:
        self._queries = queries

    def rewrite(self, question: str) -> Sequence[str]:
        return self._queries


class RecordingReporter:
    """Keeps what was reported: `None` for indexed, else the reason."""

    def __init__(self) -> None:
        self.reports: list[tuple[DocumentId, str | None]] = []

    def indexed(self, document_id: DocumentId) -> None:
        self.reports.append((document_id, None))

    def failed(self, document_id: DocumentId, reason: str) -> None:
        self.reports.append((document_id, reason))
