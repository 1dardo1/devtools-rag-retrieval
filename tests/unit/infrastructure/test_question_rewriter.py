"""The rewriter, over a function in place of the model."""

import pytest

from rag_retrieval.domain.errors import AnswerUnavailable, UnavailableReason
from rag_retrieval.infrastructure.question_rewriter import ModelQuestionRewriter
from rag_retrieval.observability import collected_fields, record_fields

_QUESTION = "fastapi aply dependancy"


def _rewriter(reply: str) -> ModelQuestionRewriter:
    def complete(messages: list[dict[str, str]], max_tokens: int) -> str:
        assert [m["role"] for m in messages] == ["system", "user"]
        assert messages[1]["content"] == _QUESTION
        assert max_tokens == 150
        record_fields(prompt_tokens=200, completion_tokens=9)
        return reply

    return ModelQuestionRewriter(complete)


@pytest.mark.parametrize(
    ("reply", "queries"),
    [
        ("FastAPI apply dependency", ["FastAPI apply dependency"]),
        ("one\n\n  two  \nthree", ["one", "two"]),
        ("1. one\n2) two", ["one", "two"]),
        ("- one\n* two", ["one", "two"]),
        # An option is not a list mark.
        ("--no-dev in uv", ["--no-dev in uv"]),
        ("FastAPI aply dependancy", []),
        (" \n", []),
        ("```\none\n```", ["one"]),
        ("Here are the queries:\n1. one\n2. two", ["one", "two"]),
        ("a" * 501, ["a" * 500]),
    ],
)
def test_it_reads_at_most_two_queries_from_the_reply(
    reply: str, queries: list[str]
) -> None:
    assert _rewriter(reply).rewrite(_QUESTION) == queries


def test_its_tokens_are_counted_apart_from_the_answers() -> None:
    with collected_fields() as fields:
        _rewriter("one\ntwo").rewrite(_QUESTION)

    assert fields == {
        "rewrites": 2,
        "rewrite_prompt_tokens": 200,
        "rewrite_completion_tokens": 9,
    }


def test_a_failure_is_left_in_the_log_line() -> None:
    def complete(messages: list[dict[str, str]], max_tokens: int) -> str:
        raise AnswerUnavailable(UnavailableReason.TEMPORARILY_UNAVAILABLE)

    with collected_fields() as fields, pytest.raises(AnswerUnavailable):
        ModelQuestionRewriter(complete).rewrite(_QUESTION)

    assert fields == {"rewrite_failed": "temporarily_unavailable"}
