"""The evaluation set, and how retrieval is scored against it.

`questions.json` holds the questions. An AI agent wrote their expected answers
and checked them against the documentation and the running tools. Carlos accepted
them on 2026-12-30 without verifying each himself.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

QUESTIONS = Path(__file__).with_name("questions.json")


@dataclass(frozen=True)
class Question:
    """A question, the pages that answer it and the answer expected."""

    id: int
    question: str
    answerable: bool
    sources: tuple[str, ...]
    expected: str


def load(path: Path) -> list[Question]:
    """Read a set of questions."""
    items = json.loads(path.read_text(encoding="utf-8"))
    return [Question(**{**item, "sources": tuple(item["sources"])}) for item in items]


def reciprocal_rank(question: Question, retrieved: Sequence[str | None]) -> float:
    """Return 1 over the place of the first right page, or 0.

    `retrieved` is each passage's address, best first. Places are counted in
    pages: further passages of one page take no place of their own.
    """
    pages = list(dict.fromkeys(retrieved))
    for place, page in enumerate(pages, start=1):
        if page in question.sources:
            return 1 / place
    return 0.0


def hit(question: Question, retrieved: Sequence[str | None]) -> bool:
    """Say whether a right page is among those retrieved."""
    return reciprocal_rank(question, retrieved) > 0
