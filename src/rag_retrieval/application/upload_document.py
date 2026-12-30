"""The use case that makes an uploaded document answerable for a while. ADR 0017."""

import hashlib
from collections.abc import Iterator
from datetime import datetime
from uuid import uuid4

from rag_retrieval.domain.entities import Chunk, IndexedDocument
from rag_retrieval.domain.errors import DocumentRefusal, DocumentRefused
from rag_retrieval.domain.ports import (
    Chunker,
    DocumentReader,
    EmbeddingProvider,
    TemporaryStore,
)
from rag_retrieval.domain.values import (
    CollectionId,
    ContentHash,
    DocumentId,
    DocumentMetadata,
)

# Guesses: what one upload may spend of the day's allowance.
MAX_CHARACTERS = 200_000
MAX_CHUNKS = 400
# A text without line ends is otherwise one chunk. One with a code block is only
# cut past what the embedding model reads, so that the block stays whole.
_LONGEST_PROSE = 4_000
_LONGEST_CODE = 20_000
_METADATA = DocumentMetadata("your document", "upload")


class UploadDocument:
    """Reads, splits, embeds and stores a file, in a collection of its own."""

    def __init__(
        self,
        reader: DocumentReader,
        chunker: Chunker,
        embeddings: EmbeddingProvider,
        store: TemporaryStore,
    ) -> None:
        """Take the ports."""
        self._reader = reader
        self._chunker = chunker
        self._embeddings = embeddings
        self._store = store

    def execute(self, content: bytes, until: datetime) -> IndexedDocument:
        """Hold the document under a random id, or raise `DocumentRefused`.

        Whoever knows the id can ask about it, so it is given to nobody else.
        """
        text = self._reader.read(content, MAX_CHARACTERS)
        if len(text) > MAX_CHARACTERS:
            raise DocumentRefused(DocumentRefusal.TOO_LONG)
        texts = [
            piece for chunk in self._chunker.split(text) for piece in _pieces(chunk)
        ]
        if not texts:
            raise DocumentRefused(DocumentRefusal.NO_TEXT)
        if len(texts) > MAX_CHUNKS:
            raise DocumentRefused(DocumentRefusal.TOO_LONG)
        identity = uuid4()
        document_id = DocumentId(identity)
        document = IndexedDocument(
            document_id,
            CollectionId(identity),
            ContentHash(hashlib.sha256(content).hexdigest()),
            _METADATA,
            len(texts),
        )
        chunks = [Chunk(document_id, at, piece) for at, piece in enumerate(texts)]
        embeddings = self._embeddings.embed_passages(texts)
        self._store.keep(document, chunks, embeddings, until)
        return document


def _pieces(chunk: str) -> Iterator[str]:
    has_code = "```" in chunk or "~~~" in chunk
    longest = _LONGEST_CODE if has_code else _LONGEST_PROSE
    for start in range(0, len(chunk), longest):
        yield chunk[start : start + longest]
