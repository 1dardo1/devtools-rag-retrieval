"""What the use cases need from outside, in the domain's own words."""

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from rag_retrieval.domain.entities import Chunk, IndexedDocument, RetrievedChunk
from rag_retrieval.domain.values import CollectionId, DocumentId, Embedding, Query


class DocumentContentSource(Protocol):
    """Where a document's bytes come from."""

    def fetch(self, document_id: DocumentId) -> bytes | None:
        """Return the bytes, or `None` if there is no such document.

        A temporary failure raises instead.
        """


class DocumentReader(Protocol):
    """Finds the text in a file someone uploaded."""

    def read(self, content: bytes, enough: int) -> str:
        """Return the text, or raise `DocumentRefused`.

        It may stop once it has more than `enough` characters.
        """


class Chunker(Protocol):
    """Cuts a document into pieces."""

    def split(self, text: str) -> Sequence[str]:
        """Return the pieces in order, none for blank text.

        A fenced code block is never split.
        """


class EmbeddingProvider(Protocol):
    """Turns text into vectors."""

    def embed_passages(self, texts: Sequence[str]) -> Sequence[Embedding]:
        """Return one embedding per text, in the same order."""

    def embed_question(self, question: str) -> Embedding:
        """Return a question's embedding; a model may treat it unlike a passage."""


class ChunkSearch(Protocol):
    """Finds the chunks closest to a question."""

    def search(
        self, query: Query, embedding: Embedding, limit: int
    ) -> Sequence[RetrievedChunk]:
        """Return chunks of the query's collection only, best first."""


class VectorStore(ChunkSearch, Protocol):
    """Holds the indexed chunks and searches them."""

    def contains(self, document_id: DocumentId) -> bool:
        """Say whether the document is indexed, with every chunk written."""

    def store(
        self,
        document: IndexedDocument,
        chunks: Sequence[Chunk],
        embeddings: Sequence[Embedding],
    ) -> None:
        """Write the document, replacing every chunk already held for it."""


class TemporaryStore(ChunkSearch, Protocol):
    """Holds documents until an instant, and then nothing of them."""

    def contains(self, document_id: DocumentId) -> bool:
        """Say whether the document is still held."""

    def keep(
        self,
        document: IndexedDocument,
        chunks: Sequence[Chunk],
        embeddings: Sequence[Embedding],
        until: datetime,
    ) -> None:
        """Hold the document until then; if it has passed, not at all."""


class IndexedCorpus(Protocol):
    """Says what is held, without searching it."""

    def documents(self, collection_id: CollectionId) -> Sequence[IndexedDocument]:
        """Return each document of the collection that has a chunk held.

        Its `chunk_count` is of the chunks held.
        """


class IndexingReporter(Protocol):
    """Tells whoever owns a document what became of its indexing.

    Only what trying again would not change is reported. Either method raises if
    the report was not accepted, and may be called again for the same document.
    """

    def indexed(self, document_id: DocumentId) -> None:
        """Report that the document is searchable."""

    def failed(self, document_id: DocumentId, reason: str) -> None:
        """Report that the document cannot be indexed, and why."""


class QuestionRewriter(Protocol):
    """Puts a question in the words to search for."""

    def rewrite(self, question: str) -> Sequence[str]:
        """Return queries to search for besides the question, perhaps none.

        Raises `AnswerUnavailable` if it cannot.
        """


class LLMClient(Protocol):
    """A language model that answers from passages."""

    def answer(self, question: str, passages: Sequence[RetrievedChunk]) -> str:
        """Answer the question, grounded on the passages."""
