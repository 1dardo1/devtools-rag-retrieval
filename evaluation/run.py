"""Measure the answers: `python evaluation/run.py [--rewrite] [--out report.md]`.

Every question is asked of the indexed corpus through `AnswerQuery`, not the
public API. Retrieval is scored by the pages the passages sent to the model came
from; faithfulness by Ragas, on the answerable questions.

It reads `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, `QDRANT_URL`,
`QDRANT_API_KEY` and `QUERY_COLLECTION_ID`, and spends about a day's free
allowance at most. Exit status: 0 complete, 1 incomplete, 2 bad configuration.
"""

import argparse
import logging
import os
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean, median
from typing import Protocol
from uuid import UUID

from judge import JudgeError, RagasJudge
from pydantic import ValidationError
from questions import QUESTIONS, Question, hit, load, reciprocal_rank

from rag_retrieval.application.answer_query import AnswerQuery
from rag_retrieval.config import CloudflareSettings, QdrantSettings
from rag_retrieval.domain.errors import AnswerUnavailable, UnavailableReason
from rag_retrieval.domain.ports import QuestionRewriter
from rag_retrieval.domain.values import CollectionId, Query
from rag_retrieval.infrastructure.cloudflare_embeddings import CloudflareEmbeddings
from rag_retrieval.infrastructure.cloudflare_llm import CloudflareLLM
from rag_retrieval.infrastructure.qdrant_store import QdrantVectorStore, connect_qdrant
from rag_retrieval.infrastructure.question_rewriter import (
    REWRITE_SECONDS,
    ModelQuestionRewriter,
)
from rag_retrieval.observability import collected_fields

# As the query API: how many passages, and which index.
_PASSAGES = 5
_INDEX = "chunks-cloudflare-bge-m3"
# Neurons per million tokens of `gemma-4`, from Cloudflare's price page,
# read on 2026-12-30. Embeddings are not counted: a question is a few tokens.
_INPUT_NEURONS = 9_091
_OUTPUT_NEURONS = 27_273


class Judge(Protocol):
    """Scores an answer against its passages, and counts what that cost."""

    prompt_tokens: int
    completion_tokens: int

    def faithfulness(
        self, question: str, answer: str, passages: Sequence[str]
    ) -> float | None:
        """Return the score, or `None` if there is nothing to score."""


@dataclass(frozen=True)
class Result:
    """What one question got."""

    question: Question
    answer: str = ""
    retrieved: tuple[str | None, ...] = ()
    seconds: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    faithfulness: float | None = None
    note: str = ""
    # Why the question was searched for only as it was asked, if it failed.
    rewrite_failed: str = ""
    # No answer came back, so there is nothing to score.
    failed: bool = False


class KeepingRewriter:
    """A rewriter that keeps what it returned, to show it in the report."""

    def __init__(self, rewriter: QuestionRewriter) -> None:
        """Take the rewriter that does the work."""
        self._rewriter = rewriter
        self.kept: dict[str, Sequence[str]] = {}

    def rewrite(self, question: str) -> Sequence[str]:
        """Return its queries."""
        self.kept[question] = ()
        self.kept[question] = self._rewriter.rewrite(question)
        return self.kept[question]


def evaluate(
    questions: Sequence[Question],
    answer_query: AnswerQuery,
    judge: Judge,
    collection: CollectionId,
    clock: Callable[[], float] = time.monotonic,
    on_result: Callable[[Sequence[Result]], None] | None = None,
) -> list[Result]:
    """Ask every question, stopping when the day's allowance is spent.

    `on_result` is given what there is after each question.
    """
    results: list[Result] = []
    for question in questions:
        try:
            results.append(_one(question, answer_query, judge, collection, clock))
        except AnswerUnavailable as error:
            if error.reason is UnavailableReason.ALLOWANCE_SPENT:
                break
            note = f"no answer: {error.reason.value}"
            results.append(Result(question, note=note, failed=True))
        if on_result:
            on_result(results)
    return results


def nothing_retrieved(results: Sequence[Result]) -> bool:
    """Say whether no answered question found a single passage."""
    answered = [r for r in results if not r.failed]
    return bool(answered) and not any(r.retrieved for r in answered)


def measure(
    questions: Sequence[Question],
    answer_query: AnswerQuery,
    judge: Judge,
    collection: CollectionId,
    out: Path,
    rewrites: Mapping[str, Sequence[str]] | None = None,
) -> int:
    """Evaluate, keeping the report on disk up to date, and return the status."""

    def write(results: Sequence[Result]) -> None:
        out.write_text(render(results, questions, judge, rewrites), encoding="utf-8")

    write([])
    results = evaluate(questions, answer_query, judge, collection, on_result=write)
    write(results)
    complete = len(results) == len(questions) and not any(
        r.note or r.rewrite_failed for r in results
    )
    return 0 if complete and not nothing_retrieved(results) else 1


def _one(
    question: Question,
    answer_query: AnswerQuery,
    judge: Judge,
    collection: CollectionId,
    clock: Callable[[], float],
) -> Result:
    started = clock()
    with collected_fields() as fields:
        answer = answer_query.execute(Query(question.question, collection))
    passages = answer.grounded_on
    result = Result(
        question,
        answer.text,
        tuple(p.metadata.source_url for p in passages),
        clock() - started,
        _tokens(fields, "prompt_tokens"),
        _tokens(fields, "completion_tokens"),
        rewrite_failed=str(fields.get("rewrite_failed", "")),
    )
    if not (question.answerable and passages):
        return result
    try:
        score = judge.faithfulness(
            question.question, answer.text, [p.chunk.text for p in passages]
        )
    except JudgeError:
        return replace(result, note="the judge gave no usable answer")
    except AnswerUnavailable as error:
        if error.reason is UnavailableReason.ALLOWANCE_SPENT:
            raise
        return replace(result, note=f"not judged: {error.reason.value}")
    return replace(result, faithfulness=score)


def _tokens(fields: Mapping[str, object], name: str) -> int:
    """Add what the answer took and what rewriting the question took."""
    return sum(int(str(fields.get(key, 0))) for key in (name, f"rewrite_{name}"))


def render(
    results: Sequence[Result],
    questions: Sequence[Question],
    judge: Judge,
    rewrites: Mapping[str, Sequence[str]] | None = None,
) -> str:
    """Write the report, in Markdown. `rewrites` is `None` if there were none."""
    answerable = [r for r in results if r.question.answerable]
    scored = [r for r in answerable if not r.failed]
    ranks = [reciprocal_rank(r.question, r.retrieved) for r in scored]
    scores = [r.faithfulness for r in answerable if r.faithfulness is not None]
    seconds = [r.seconds for r in results if r.answer]
    asked = [sum(r.prompt_tokens for r in results)]
    asked.append(sum(r.completion_tokens for r in results))
    judged = [judge.prompt_tokens, judge.completion_tokens]
    neurons = (
        (asked[0] + judged[0]) * _INPUT_NEURONS
        + (asked[1] + judged[1]) * _OUTPUT_NEURONS
    ) / 1_000_000
    lines = [
        "# Evaluation report",
        "",
        f"Run on {datetime.now(tz=UTC):%Y-%m-%d %H:%M} UTC. **The expected answers "
        "were checked against the documentation by an AI agent. For questions 1 to "
        "32, Carlos accepted them on 2026-12-30 without verifying each himself; no "
        "person has verified the rest.**",
        "",
    ]
    if nothing_retrieved(results):
        lines += [
            "> **NOTHING WAS RETRIEVED for any question.** The index is empty or "
            "the collection id is wrong: the figures below measure nothing.",
            "",
        ]
    if len(results) < len(questions):
        lines += [
            f"**Incomplete: {len(results)} of {len(questions)} questions.** The "
            "daily allowance was spent, or the run failed.",
            "",
        ]
    found = sum(hit(r.question, r.retrieved) for r in scored)
    faithful = f"{mean(scores):.2f} ({len(scores)} judged)" if scores else "none judged"
    latency = f"{median(seconds):.1f} / {max(seconds):.1f}" if seconds else "none"
    lines += [
        "| Measure | Value |",
        "| --- | --- |",
        f"| questions rewritten first | {'no' if rewrites is None else 'yes'} |",
        "| rewrites that failed, so nothing was added "
        f"| {sum(bool(r.rewrite_failed) for r in results)} |",
        f"| hit@5 | {found}/{len(ranks)} |",
        *_by_kind(scored),
        "| answerable questions that failed, not scored "
        f"| {len(answerable) - len(scored)} |",
        f"| MRR@5 | {mean(ranks):.2f} |" if ranks else "| MRR@5 | none |",
        f"| faithfulness | {faithful} |",
        f"| seconds to answer, median / worst | {latency} |",
        f"| tokens to answer, in / out | {asked[0]} / {asked[1]} |",
        f"| tokens to judge, in / out | {judged[0]} / {judged[1]} |",
        f"| neurons, estimated (free: 10,000 a day) | {neurons:.0f} |",
        "| cost in money | 0 |",
        "",
        "Read with care:",
        "",
        "- The corpus is small and was chosen from the pages the questions came "
        "from, which flatters retrieval.",
        "- The judge is the model that wrote the answers.",
        "- hit@5 and MRR look at the passages sent to the model, counted by page. A "
        "question that needs two pages is a hit only with both; its rank is that of "
        "the first.",
        "- Qdrant's pages are left out of the corpus and no question rests on them.",
        "",
        "## Answerable questions",
        "",
        "| # | kind | page found | reciprocal rank | faithfulness | seconds | note |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for result in answerable:
        score = "-" if result.faithfulness is None else f"{result.faithfulness:.2f}"
        found_it = "yes" if hit(result.question, result.retrieved) else "no"
        rank = f"{reciprocal_rank(result.question, result.retrieved):.2f}"
        if result.failed:
            found_it = rank = "-"
        lines.append(
            f"| {result.question.id} | {result.question.kind} | {found_it} "
            f"| {rank} | {score} "
            f"| {result.seconds:.1f} | {result.note} |"
        )
    lines += ["", "## Questions without an answer, to mark by hand", ""]
    for result in results:
        if not result.question.answerable:
            lines += _quoted(result, rewrites)
    lines += ["## Every other answer", ""]
    for result in answerable:
        lines += _quoted(result, rewrites)
    return "\n".join(lines).rstrip() + "\n"


def _by_kind(scored: Sequence[Result]) -> list[str]:
    """Count the hits of each kind of question, so an easy kind hides no other."""
    lines = []
    for kind in dict.fromkeys(r.question.kind for r in scored):
        hits = [hit(r.question, r.retrieved) for r in scored if r.question.kind == kind]
        lines.append(f"| hit@5, {kind} | {sum(hits)}/{len(hits)} |")
    return lines


def _quoted(result: Result, rewrites: Mapping[str, Sequence[str]] | None) -> list[str]:
    """Show one answer as quoted text, so that its Markdown stays inside."""
    text = result.answer or result.note
    also = (rewrites or {}).get(result.question.question, ())
    return [
        f"### {result.question.id}. {result.question.question}",
        "",
        f"Expected: {' '.join(result.question.expected.split())}",
        "",
        *[f"> Also searched for: {query}\n" for query in also],
        *[f"> {line}" for line in text.splitlines()],
        "",
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Run the evaluation and return the process's exit status."""
    parser = argparse.ArgumentParser(prog="python evaluation/run.py")
    parser.add_argument(
        "--collection-id", default=os.environ.get("QUERY_COLLECTION_ID", "")
    )
    parser.add_argument("--questions", type=Path, default=QUESTIONS)
    parser.add_argument(
        "--rewrite", action="store_true", help="rewrite questions before searching"
    )
    parser.add_argument("--out", type=Path, default=Path("evaluation-report.md"))
    arguments = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)
    try:
        collection = CollectionId(UUID(arguments.collection_id))
        cloudflare = CloudflareSettings()  # type: ignore[call-arg]
        account = cloudflare.cloudflare_account_id
        token = cloudflare.cloudflare_api_token.get_secret_value()
        qdrant = QdrantSettings()  # type: ignore[call-arg]
        key = qdrant.qdrant_api_key
        client = connect_qdrant(
            qdrant.qdrant_url, None if key is None else key.get_secret_value()
        )
        embeddings = CloudflareEmbeddings(account, token)
        llm = CloudflareLLM(account, token)
        # The judge writes far more than an answer, so it waits longer.
        judge = RagasJudge(CloudflareLLM(account, token, timeout=90).complete)
        quick = CloudflareLLM(account, token, timeout=REWRITE_SECONDS, retries=False)
    # A settings error's text repeats the values: only say that one is wrong.
    except ValidationError, ValueError:
        sys.stderr.write("a setting is missing or unusable\n")
        return 2
    store = QdrantVectorStore(client, _INDEX)
    rewriter = None
    if arguments.rewrite:
        rewriter = KeepingRewriter(ModelQuestionRewriter(quick.complete))
    answer_query = AnswerQuery(embeddings, store, llm, _PASSAGES, rewriter=rewriter)
    questions = load(arguments.questions)
    kept = None if rewriter is None else rewriter.kept
    status = measure(questions, answer_query, judge, collection, arguments.out, kept)
    sys.stdout.write(arguments.out.read_text(encoding="utf-8"))
    return status


if __name__ == "__main__":
    sys.exit(main())
