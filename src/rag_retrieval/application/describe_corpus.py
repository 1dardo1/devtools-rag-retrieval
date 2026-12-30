"""The use case that says what questions can be about."""

from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from rag_retrieval.domain.entities import IndexedDocument
from rag_retrieval.domain.ports import IndexedCorpus
from rag_retrieval.domain.values import CollectionId


@dataclass(frozen=True, slots=True)
class LibrarySummary:
    """What is held of one library, in one version."""

    source_library: str
    library_version: str | None
    documents: int
    passages: int
    # How many documents there are of each type, the commonest first.
    doc_types: tuple[tuple[str, int], ...]


class DescribeCorpus:
    """Summarises a collection by library."""

    def __init__(self, corpus: IndexedCorpus) -> None:
        """Take the port."""
        self._corpus = corpus

    def execute(self, collection_id: CollectionId) -> Sequence[LibrarySummary]:
        """Return one summary per library and version, by name."""
        held: dict[tuple[str, str], list[IndexedDocument]] = defaultdict(list)
        for document in self._corpus.documents(collection_id):
            metadata = document.metadata
            held[metadata.source_library, metadata.library_version or ""].append(
                document
            )
        return [
            LibrarySummary(
                library,
                version or None,
                len(documents),
                sum(document.chunk_count for document in documents),
                _by_type(documents),
            )
            for (library, version), documents in sorted(held.items())
        ]


def _by_type(documents: Sequence[IndexedDocument]) -> tuple[tuple[str, int], ...]:
    counts = Counter(document.metadata.doc_type for document in documents)
    return tuple(sorted(counts.items(), key=lambda item: (-item[1], item[0])))
