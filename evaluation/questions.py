"""The evaluation set, and how retrieval is scored against it.

`questions.json` holds the questions. An AI agent wrote their expected answers
and checked them against the documentation and, for 1 to 32, the running tools.
Carlos accepted those on 2026-12-30 without verifying each himself; 33 to 50, the
harder ones, came later and no person has verified them.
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
    # What makes it hard; the first 32 are only "detail".
    kind: str = "detail"
    # When the answer needs a second page, any of these is that page.
    also: tuple[str, ...] = ()


def load(path: Path) -> list[Question]:
    """Read a set of questions."""
    items = json.loads(path.read_text(encoding="utf-8"))
    return [
        Question(
            **{
                **item,
                "sources": tuple(item["sources"]),
                "also": tuple(item.get("also", ())),
            }
        )
        for item in items
    ]


def reciprocal_rank(question: Question, retrieved: Sequence[str | None]) -> float:
    """Return 1 over the place of the first right page, or 0.

    `retrieved` is each passage's address, best first. Places are counted in
    pages: further passages of one page take no place of their own.
    """
    pages = list(dict.fromkeys(retrieved))
    for place, page in enumerate(pages, start=1):
        if page in question.sources or page in question.also:
            return 1 / place
    return 0.0


def hit(question: Question, retrieved: Sequence[str | None]) -> bool:
    """Say whether every page the answer needs is among those retrieved."""
    needed = [question.sources, question.also] if question.also else [question.sources]
    return all(any(page in retrieved for page in pages) for pages in needed)
