"""Answer one question from what was retrieved for it."""

import logging
from collections.abc import Sequence
from dataclasses import replace
from itertools import zip_longest

from rag_retrieval.domain.entities import Answer, RetrievedChunk
from rag_retrieval.domain.errors import AnswerUnavailable
from rag_retrieval.domain.ports import (
    ChunkSearch,
    EmbeddingProvider,
    LLMClient,
    QuestionRewriter,
)
from rag_retrieval.domain.values import DocumentId, Query

_log = logging.getLogger(__name__)

_NOT_COVERED = "The corpus does not cover this question."
# A guess: how much text one question may send to the model.
MAX_PASSAGE_CHARACTERS = 24_000


class AnswerQuery:
    """Answer a question, grounded on the collection it is asked of."""

    def __init__(
        self,
        embeddings: EmbeddingProvider,
        store: ChunkSearch,
        llm: LLMClient,
        limit: int,
        max_passage_characters: int = MAX_PASSAGE_CHARACTERS,
        rewriter: QuestionRewriter | None = None,
    ) -> None:
        """Take the ports, how many chunks to search for and how much to send.

        Without a rewriter only the question itself is searched for.
        """
        self._embeddings = embeddings
        self._store = store
        self._llm = llm
        self._limit = limit
        self._max_passage_characters = max_passage_characters
        self._rewriter = rewriter

    def execute(self, query: Query) -> Answer:
        """Embed the question, search, and ask the model.

        If there is no passage to send, the model is not asked.
        """
        found = [self._search(query), *self._search_rewritten(query)]
        passages = self._within_budget(_in_turns(found)[: self._limit])
        if not passages:
            return Answer(_NOT_COVERED, ())
        text = self._llm.answer(query.question, passages)
        return Answer(text, passages)

    def _search(self, query: Query) -> Sequence[RetrievedChunk]:
        embedding = self._embeddings.embed_question(query.question)
        return self._store.search(query, embedding, self._limit)

    def _search_rewritten(self, query: Query) -> list[Sequence[RetrievedChunk]]:
        """Search for each rewrite; if something fails, keep what there is."""
        found: list[Sequence[RetrievedChunk]] = []
        if self._rewriter is None:
            return found
        try:
            for question in self._rewriter.rewrite(query.question):
                found.append(self._search(replace(query, question=question)))
        except AnswerUnavailable as error:
            # The question itself was searched for, which is enough to answer.
            _log.warning(
                "a question was not searched for as rewritten",
                extra={"reason": error.reason.value, "searched": len(found)},
            )
        return found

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


def _in_turns(
    found: Sequence[Sequence[RetrievedChunk]],
) -> Sequence[RetrievedChunk]:
    """Take the best of each search, then the second of each, none twice."""
    kept: dict[tuple[DocumentId, int], RetrievedChunk] = {}
    for turn in zip_longest(*found):
        for hit in turn:
            if hit is not None:
                kept.setdefault((hit.chunk.document_id, hit.chunk.position), hit)
    return list(kept.values())
