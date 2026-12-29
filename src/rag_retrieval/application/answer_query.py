"""Answer one question from what was retrieved for it."""

from collections.abc import Sequence

from rag_retrieval.domain.entities import Answer, RetrievedChunk
from rag_retrieval.domain.ports import EmbeddingProvider, LLMClient, VectorStore
from rag_retrieval.domain.values import Query

_NOT_COVERED = "The corpus does not cover this question."
# A guess: how much text one question may send to the model.
MAX_PASSAGE_CHARACTERS = 24_000


class AnswerQuery:
    """Answer a question, grounded on the collection it is asked of."""

    def __init__(
        self,
        embeddings: EmbeddingProvider,
        store: VectorStore,
        llm: LLMClient,
        limit: int,
        max_passage_characters: int = MAX_PASSAGE_CHARACTERS,
    ) -> None:
        """Take the ports, how many chunks to search for and how much to send."""
        self._embeddings = embeddings
        self._store = store
        self._llm = llm
        self._limit = limit
        self._max_passage_characters = max_passage_characters

    def execute(self, query: Query) -> Answer:
        """Embed the question, search, and ask the model.

        If there is no passage to send, the model is not asked.
        """
        embedding = self._embeddings.embed_question(query.question)
        passages = self._within_budget(
            self._store.search(query, embedding, self._limit)
        )
        if not passages:
            return Answer(_NOT_COVERED, ())
        text = self._llm.answer(query.question, passages)
        return Answer(text, passages)

    def _within_budget(
        self, found: Sequence[RetrievedChunk]
    ) -> tuple[RetrievedChunk, ...]:
        """Keep, best first, the passages that still fit. None is ever cut."""
        left = self._max_passage_characters
        kept: list[RetrievedChunk] = []
        for passage in found:
            if len(passage.chunk.text) <= left:
                kept.append(passage)
                left -= len(passage.chunk.text)
        return tuple(kept)
