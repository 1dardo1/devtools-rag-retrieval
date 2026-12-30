"""Ragas itself, with a judge that calls no model."""

import json
import os

import pytest
from judge import JudgeError, RagasJudge

from rag_retrieval.observability import record_fields


class _Model:
    """Plays the judge: one statement of two is supported."""

    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []

    def __call__(self, messages: list[dict[str, str]], max_tokens: int) -> str:
        record_fields(prompt_tokens=100, completion_tokens=10)
        self.prompts.append(messages[0]["content"])
        return self.replies.pop(0)


_STATEMENTS = json.dumps({"statements": ["one", "two"]})
_VERDICTS = json.dumps(
    {
        "statements": [
            {"statement": "one", "reason": "there", "verdict": 1},
            {"statement": "two", "reason": "absent", "verdict": 0},
        ]
    }
)


def test_ragas_scores_faithfulness_through_our_judge() -> None:
    model = _Model(f"```json\n{_STATEMENTS}\n```", _VERDICTS)
    judge = RagasJudge(model)
    score = judge.faithfulness("q?", "an answer", ["the passage"])
    assert score == 0.5
    assert "the passage" in model.prompts[1]
    assert (judge.prompt_tokens, judge.completion_tokens) == (200, 20)
    assert os.environ["RAGAS_DO_NOT_TRACK"] == "true"


def test_an_answer_with_no_statements_has_no_score() -> None:
    judge = RagasJudge(_Model('{"statements": []}'))
    assert judge.faithfulness("q?", "No idea.", ["p"]) is None


def test_a_judge_that_does_not_answer_in_json_is_asked_twice() -> None:
    assert RagasJudge(_Model("sorry", _STATEMENTS, _VERDICTS)).faithfulness(
        "q", "a", ["p"]
    ) == pytest.approx(0.5)
    with pytest.raises(JudgeError):
        RagasJudge(_Model("sorry", "still sorry")).faithfulness("q", "a", ["p"])
