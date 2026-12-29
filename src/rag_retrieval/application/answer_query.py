"""Answer one question from what was retrieved for it."""

from rag_retrieval.domain.entities import Answer
from rag_retrieval.domain.ports import EmbeddingProvider, LLMClient, VectorStore
from rag_retrieval.domain.values import Query

_NOT_COVERED = "The corpus does not cover this question."


class AnswerQuery:
    """Answer a question, grounded on the collection it is asked of."""

    def __init__(
        self,
        embeddings: EmbeddingProvider,
        store: VectorStore,
        llm: LLMClient,
        limit: int,
    ) -> None:
        """Take the ports, and how many chunks to ask the search for."""
        self._embeddings = embeddings
        self._store = store
        self._llm = llm
        self._limit = limit

    def execute(self, query: Query) -> Answer:
        """Embed the question, search, and ask the model.

        If the search returns nothing, the model is not asked.
        """
        embedding = self._embeddings.embed_question(query.question)
        passages = tuple(self._store.search(query, embedding, self._limit))
        if not passages:
            return Answer(_NOT_COVERED, ())
        text = self._llm.answer(query.question, passages)
        return Answer(text, passages)
