"""`AnswerQuery` end to end: index, then ask, with every port in memory."""

import hashlib
import uuid

from fakes import (
    InMemoryContentSource,
    InMemoryVectorStore,
    LengthEmbeddings,
    ParagraphChunker,
    RecordingLLM,
)

from rag_retrieval.application.answer_query import AnswerQuery
from rag_retrieval.application.index_document import IndexDocument
from rag_retrieval.domain.entities import Answer, Chunk, RetrievedChunk
from rag_retrieval.domain.values import (
    CollectionId,
    ContentHash,
    DocumentId,
    DocumentMetadata,
    Query,
)

_COLLECTION = CollectionId(uuid.UUID(int=1))
_METADATA = DocumentMetadata(source_library="fastapi", doc_type="guide")


class _Service:
    def __init__(self, limit: int = 5, budget: int = 24_000) -> None:
        self.source = InMemoryContentSource()
        self.store = InMemoryVectorStore()
        self.llm = RecordingLLM()
        embeddings = LengthEmbeddings()
        self._index = IndexDocument(
            self.source, ParagraphChunker(), embeddings, self.store
        )
        self.answer_query = AnswerQuery(embeddings, self.store, self.llm, limit, budget)

    def index(
        self, number: int, text: str, collection_id: CollectionId = _COLLECTION
    ) -> DocumentId:
        document_id = DocumentId(uuid.UUID(int=number))
        content = text.encode()
        self.source.contents[document_id] = content
        content_hash = ContentHash(hashlib.sha256(content).hexdigest())
        self._index.execute(document_id, collection_id, content_hash, _METADATA)
        return document_id


def test_a_question_is_answered_from_the_chunks_retrieved_for_it() -> None:
    service = _Service()
    document_id = service.index(10, "Path operations.")
    retrieved = RetrievedChunk(
        Chunk(document_id, 0, "Path operations."), _METADATA, score=-1.0
    )

    answer = service.answer_query.execute(Query("What is a path?", _COLLECTION))

    assert service.llm.asked == [("What is a path?", answer.grounded_on)]
    assert answer.text == "the model's answer"
    assert answer.grounded_on == (retrieved,)


def test_the_model_is_not_asked_when_nothing_is_retrieved() -> None:
    service = _Service()

    answer = service.answer_query.execute(Query("What is a path?", _COLLECTION))

    assert not service.llm.asked
    assert answer == Answer("The corpus does not cover this question.", ())


def test_no_more_chunks_are_asked_for_than_the_limit() -> None:
    service = _Service(limit=2)
    service.index(10, "one\n\ntwo\n\nthree")

    answer = service.answer_query.execute(Query("What?", _COLLECTION))

    assert len(answer.grounded_on) == 2


def test_only_the_collection_asked_about_grounds_the_answer() -> None:
    service = _Service()
    mine = service.index(10, "mine")
    service.index(11, "theirs", CollectionId(uuid.UUID(int=2)))

    answer = service.answer_query.execute(Query("What?", _COLLECTION))

    assert [hit.chunk.document_id for hit in answer.grounded_on] == [mine]


def test_a_passage_over_what_is_left_of_the_budget_is_left_out_whole() -> None:
    service = _Service(budget=10)
    # Nearest in length to the question first: 5, 7, then 3 characters.
    service.index(10, "aaaaa\n\nbbbbbbb\n\nccc")

    answer = service.answer_query.execute(Query("What?", _COLLECTION))

    assert [hit.chunk.text for hit in answer.grounded_on] == ["aaaaa", "ccc"]
    assert service.llm.asked == [("What?", answer.grounded_on)]


def test_passages_that_fill_the_budget_exactly_all_go() -> None:
    service = _Service(budget=8)
    service.index(10, "aaaaa\n\nccc")

    answer = service.answer_query.execute(Query("What?", _COLLECTION))

    assert len(answer.grounded_on) == 2


def test_the_model_is_not_asked_when_no_passage_fits() -> None:
    service = _Service(budget=2)
    service.index(10, "aaaaa")

    answer = service.answer_query.execute(Query("What?", _COLLECTION))

    assert not service.llm.asked
    assert answer == Answer("The corpus does not cover this question.", ())


def test_the_budget_is_24000_characters_unless_said() -> None:
    service = _Service()
    service.index(10, "a" * 24_000 + "\n\nb")

    answer = AnswerQuery(
        LengthEmbeddings(), service.store, service.llm, limit=5
    ).execute(Query("What?", _COLLECTION))

    assert [len(hit.chunk.text) for hit in answer.grounded_on] == [1]
