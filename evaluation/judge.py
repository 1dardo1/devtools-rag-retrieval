"""Ragas's faithfulness, judged by the same Workers AI model that answers.

A model judging itself is less trustworthy than an independent judge; the report
says so. Ragas is given our own LLM class, so its prompts and arithmetic are used
and no second client or account is.
"""

import asyncio
import math
import os
from collections.abc import Callable, Sequence
from typing import TypeVar

from pydantic import BaseModel

from rag_retrieval.observability import collected_fields

# Ragas sends usage events unless this is set before it is imported.
os.environ["RAGAS_DO_NOT_TRACK"] = "true"

from ragas.llms.base import InstructorBaseRagasLLM
from ragas.metrics.collections import Faithfulness

# The verdicts repeat every statement with a reason.
_MAX_TOKENS = 2000
_ATTEMPTS = 2

_Answer = TypeVar("_Answer", bound=BaseModel)
Complete = Callable[[list[dict[str, str]], int], str]


class JudgeError(Exception):
    """The judge did not answer in the shape asked for."""


class RagasJudge(InstructorBaseRagasLLM):
    """A Ragas LLM over a completion function; it counts the tokens it spends."""

    def __init__(self, complete: Complete) -> None:
        """Take the function that completes a list of messages."""
        self._complete = complete
        self.prompt_tokens = 0
        self.completion_tokens = 0

    def generate(self, prompt: str, response_model: type[_Answer]) -> _Answer:
        """Ask, and read the JSON in the reply; ask once more if there is none."""
        messages = [{"role": "user", "content": prompt}]
        for _ in range(_ATTEMPTS):
            with collected_fields() as fields:
                reply = self._complete(messages, _MAX_TOKENS)
            self.prompt_tokens += int(str(fields.get("prompt_tokens", 0)))
            self.completion_tokens += int(str(fields.get("completion_tokens", 0)))
            # The object, without any fence or sentence around it.
            found = reply[reply.find("{") : reply.rfind("}") + 1]
            try:
                return response_model.model_validate_json(found)
            except ValueError:
                continue
        msg = "the judge's reply is not the JSON asked for"
        raise JudgeError(msg)

    async def agenerate(self, prompt: str, response_model: type[_Answer]) -> _Answer:
        """As `generate`: the run asks one thing at a time."""
        return self.generate(prompt, response_model)

    def faithfulness(
        self, question: str, answer: str, passages: Sequence[str]
    ) -> float | None:
        """Return the share of the answer's claims the passages support.

        `None` if the answer makes no claim.
        """
        metric = Faithfulness(llm=self)
        result = asyncio.run(
            metric.ascore(
                user_input=question,
                response=answer,
                retrieved_contexts=list(passages),
            )
        )
        score = float(result.value)
        return None if math.isnan(score) else score
