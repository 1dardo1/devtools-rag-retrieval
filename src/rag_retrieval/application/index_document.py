"""Index one document: fetch, check, split, embed and store."""

import hashlib
from enum import Enum, auto

from rag_retrieval.domain.entities import Chunk, IndexedDocument
from rag_retrieval.domain.ports import (
    Chunker,
    DocumentContentSource,
    EmbeddingProvider,
    VectorStore,
)
from rag_retrieval.domain.values import (
    CollectionId,
    ContentHash,
    DocumentId,
    DocumentMetadata,
)


class IndexOutcome(Enum):
    """How an indexing ended, when trying again would not change it.

    A temporary failure is not here: the port raises, and the event is
    delivered again.
    """

    INDEXED = auto()
    ALREADY_INDEXED = auto()
    CONTENT_NOT_FOUND = auto()
    HASH_MISMATCH = auto()
    NOT_TEXT = auto()
    EMPTY = auto()


class IndexDocument:
    """Make a document searchable."""

    def __init__(
        self,
        content_source: DocumentContentSource,
        chunker: Chunker,
        embeddings: EmbeddingProvider,
        store: VectorStore,
    ) -> None:
        """Take the ports the indexing needs."""
        self._content_source = content_source
        self._chunker = chunker
        self._embeddings = embeddings
        self._store = store

    def is_indexed(self, document_id: DocumentId) -> bool:
        """Say whether the document is searchable already."""
        return self._store.contains(document_id)

    def execute(
        self,
        document_id: DocumentId,
        collection_id: CollectionId,
        content_hash: ContentHash,
        metadata: DocumentMetadata,
    ) -> IndexOutcome:
        """Index the document and say how it ended."""
        if self.is_indexed(document_id):
            return IndexOutcome.ALREADY_INDEXED
        content = self._content_source.fetch(document_id)
        if content is None:
            return IndexOutcome.CONTENT_NOT_FOUND
        if hashlib.sha256(content).hexdigest() != content_hash.value:
            return IndexOutcome.HASH_MISMATCH
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            return IndexOutcome.NOT_TEXT
        texts = self._chunker.split(text)
        if not texts:
            return IndexOutcome.EMPTY
        chunks = [Chunk(document_id, at, piece) for at, piece in enumerate(texts)]
        embeddings = self._embeddings.embed_passages(texts)
        document = IndexedDocument(
            document_id, collection_id, content_hash, metadata, len(chunks)
        )
        self._store.store(document, chunks, embeddings)
        return IndexOutcome.INDEXED
