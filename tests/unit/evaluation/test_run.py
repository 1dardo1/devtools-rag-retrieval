"""The evaluation run, with every port in memory."""

import math
import uuid
from collections.abc import Sequence
from pathlib import Path

import pytest
import run
from fakes import FixedRewriter, InMemoryVectorStore, LengthEmbeddings, RecordingLLM
from judge import JudgeError
from questions import Question

from rag_retrieval.application.answer_query import AnswerQuery
from rag_retrieval.domain.entities import Chunk, IndexedDocument, RetrievedChunk
from rag_retrieval.domain.errors import AnswerUnavailable, UnavailableReason
from rag_retrieval.domain.values import (
    CollectionId,
    ContentHash,
    DocumentId,
    DocumentMetadata,
)
from rag_retrieval.observability import record_fields

_COLLECTION = CollectionId(uuid.UUID(int=1))


def _answer_query(llm: RecordingLLM) -> AnswerQuery:
    store = InMemoryVectorStore()
    document = DocumentId(uuid.UUID(int=2))
    metadata = DocumentMetadata("lib", "how_to", source_url="https://right/")
    store.store(
        IndexedDocument(document, _COLLECTION, ContentHash("0" * 64), metadata, 1),
        [Chunk(document, 0, "a passage")],
        LengthEmbeddings().embed_passages(["a passage"]),
    )
    return AnswerQuery(LengthEmbeddings(), store, llm, 5)


class _Judge:
    prompt_tokens = 0
    completion_tokens = 0

    def __init__(self, result: float | None = 1.0) -> None:
        self.result = result
        self.asked: list[str] = []

    def faithfulness(
        self, question: str, answer: str, passages: Sequence[str]
    ) -> float | None:
        self.asked.append(question)
        if self.result is not None and math.isnan(self.result):
            msg = "no JSON"
            raise JudgeError(msg)
        return self.result


_QUESTIONS = [
    Question(1, "known?", True, ("https://right/",), "yes"),
    Question(2, "elsewhere?", True, ("https://other/",), "no", kind="hard"),
    Question(3, "unknowable?", False, (), "refuse"),
]


def test_each_question_is_asked_and_only_answerable_ones_judged() -> None:
    judge = _Judge()
    ticks = iter(range(100))
    results = run.evaluate(
        _QUESTIONS,
        _answer_query(RecordingLLM()),
        judge,
        _COLLECTION,
        lambda: next(ticks),
    )
    assert [r.retrieved for r in results] == [("https://right/",)] * 3
    assert [r.faithfulness for r in results] == [1.0, 1.0, None]
    assert [r.seconds for r in results] == [1, 1, 1]
    assert judge.asked == ["known?", "elsewhere?"]
    report = run.render(results, _QUESTIONS, judge)
    assert "accepted them on 2026-12-30 without verifying each himself" in report
    assert "hit@5 | 1/2" in report
    assert "hit@5, detail | 1/1" in report
    assert "hit@5, hard | 0/1" in report
    assert "MRR@5 | 0.50" in report
    assert "faithfulness | 1.00 (2 judged)" in report
    assert "the model's answer" in report
    assert "refuse" in report


def test_a_failed_judge_is_reported_and_the_run_goes_on() -> None:
    results = run.evaluate(
        _QUESTIONS[:2],
        _answer_query(RecordingLLM()),
        _Judge(float("nan")),
        _COLLECTION,
    )
    assert [r.note for r in results] == ["the judge gave no usable answer"] * 2


class _Spent(RecordingLLM):
    def answer(self, question: str, passages: Sequence[RetrievedChunk]) -> str:
        raise AnswerUnavailable(UnavailableReason.ALLOWANCE_SPENT)


def test_a_spent_allowance_stops_the_run_and_the_report_says_so() -> None:
    judge = _Judge()
    results = run.evaluate(_QUESTIONS, _answer_query(_Spent()), judge, _COLLECTION)
    assert results == []
    assert "Incomplete: 0 of 3" in run.render(results, _QUESTIONS, judge)


def test_without_its_settings_the_command_does_not_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN", "QDRANT_URL"):
        monkeypatch.delenv(name, raising=False)
    assert run.main(["--collection-id", str(uuid.uuid4())]) == 2


class _DownForOne(RecordingLLM):
    def answer(self, question: str, passages: Sequence[RetrievedChunk]) -> str:
        if question == "elsewhere?":
            raise AnswerUnavailable(UnavailableReason.TEMPORARILY_UNAVAILABLE)
        return super().answer(question, passages)


def test_a_question_that_failed_does_not_count_as_a_miss() -> None:
    judge = _Judge()
    results = run.evaluate(_QUESTIONS, _answer_query(_DownForOne()), judge, _COLLECTION)
    report = run.render(results, _QUESTIONS, judge)
    assert "| hit@5 | 1/1 |" in report
    assert "| MRR@5 | 1.00 |" in report
    assert "| answerable questions that failed, not scored | 1 |" in report


def test_an_empty_index_is_said_loudly_and_fails(tmp_path: Path) -> None:
    empty = AnswerQuery(LengthEmbeddings(), InMemoryVectorStore(), RecordingLLM(), 5)
    out = tmp_path / "report.md"
    assert run.measure(_QUESTIONS, empty, _Judge(), _COLLECTION, out) == 1
    assert "NOTHING WAS RETRIEVED" in out.read_text()


def test_a_complete_run_succeeds(tmp_path: Path) -> None:
    out = tmp_path / "report.md"
    query = _answer_query(RecordingLLM())
    assert run.measure(_QUESTIONS, query, _Judge(), _COLLECTION, out) == 0
    assert "NOTHING WAS RETRIEVED" not in out.read_text()


class _Crashes(RecordingLLM):
    def answer(self, question: str, passages: Sequence[RetrievedChunk]) -> str:
        if question == "elsewhere?":
            msg = "unexpected"
            raise RuntimeError(msg)
        return super().answer(question, passages)


def test_what_was_measured_is_on_disk_when_the_run_dies(tmp_path: Path) -> None:
    out = tmp_path / "report.md"
    query = _answer_query(_Crashes())
    with pytest.raises(RuntimeError):
        run.measure(_QUESTIONS, query, _Judge(), _COLLECTION, out)
    report = out.read_text()
    assert "Incomplete: 1 of 3" in report
    assert "the model's answer" in report


def test_the_report_says_what_else_was_searched_for() -> None:
    judge = _Judge()
    rewriter = run.KeepingRewriter(FixedRewriter("a better question"))
    store = InMemoryVectorStore()
    query = AnswerQuery(LengthEmbeddings(), store, RecordingLLM(), 5, rewriter=rewriter)
    results = run.evaluate(_QUESTIONS[:1], query, judge, _COLLECTION)

    report = run.render(results, _QUESTIONS[:1], judge, rewriter.kept)

    assert "| questions rewritten first | yes |" in report
    assert "Also searched for: a better question" in report
    without = run.render(results, _QUESTIONS[:1], judge)
    assert "| questions rewritten first | no |" in without


class _Spends(RecordingLLM):
    def answer(self, question: str, passages: Sequence[RetrievedChunk]) -> str:
        record_fields(prompt_tokens=100, rewrite_prompt_tokens=7)
        return super().answer(question, passages)


def test_the_tokens_of_the_rewrite_are_added_to_the_answers() -> None:
    [result] = run.evaluate(
        _QUESTIONS[:1], _answer_query(_Spends()), _Judge(), _COLLECTION
    )
    assert result.prompt_tokens == 107


class _CannotRewrite(RecordingLLM):
    def answer(self, question: str, passages: Sequence[RetrievedChunk]) -> str:
        record_fields(rewrite_failed="temporarily_unavailable")
        return super().answer(question, passages)


def test_a_failed_rewrite_is_counted_and_fails_the_run(tmp_path: Path) -> None:
    out = tmp_path / "report.md"
    query = _answer_query(_CannotRewrite())
    assert run.measure(_QUESTIONS, query, _Judge(), _COLLECTION, out, {}) == 1
    assert "| rewrites that failed, so nothing was added | 3 |" in out.read_text()
