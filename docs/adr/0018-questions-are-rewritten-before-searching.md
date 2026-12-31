# 18. Questions are rewritten before searching

- **Status:** Accepted
- **Last revised:** 2026-12-31

## Context

The evaluation of ADR 0016 missed two questions, both in the search: 40, misspelt,
and 44, which needs two pages. Carlos approved
`docs/proposals/question-rewriting.md` on 2026-12-30: build the rewriting switched
off, add six questions, measure without it and with it, and switch it on only if
four conditions were met. Otherwise the code would be removed.

## Options considered

- **Search the question and the model's rewrites of it.** Chosen.
- **Search only the rewrites.** Rejected: every hit would depend on the rewrite.
- **Send more passages.** Rejected: it corrects no spelling, and every question
  would pay for it.
- **Report an error when the rewrite fails.** Rejected: the question can be
  answered without it.
- **A spelling library.** Rejected: a new dependency that does not know names such
  as `XAUTOCLAIM` and does not split a question.
- **A method on `LLMClient`.** Rejected: uploads would have to carry it too.
- **Switch it on and look later.** Rejected: any harm would go unseen.
- **Remove the code.** Rejected: the conditions agreed beforehand were met.

## Decision

`REWRITE_QUESTIONS` is `true` in `render.yaml`. Its default in `config.py` stays
`false`.

- `gemma-4` (ADR 0006), behind the port `QuestionRewriter`, writes at most two
  search queries: the spelling corrected, and one for each thing asked.
- `AnswerQuery` searches the original question and those, and takes passages in
  turns, without repeats, up to five. The model is asked the original question.
- The rewrite waits 5 seconds and is not repeated. If it fails, the original search
  is used and the log says so.
- Uploaded documents (ADR 0017) are searched without it: no evaluation measures them.

**To undo it**, set `REWRITE_QUESTIONS` to `false` on Render, and in `render.yaml`
so that the two agree.

Measured on 2026-12-31 with the `Evaluate` workflow, the same 50 questions, one run
each:

| | Without (run 52868463103) | With (run 52869698823) |
|---|---|---|
| Right pages found (hit@5) | 40/45 | 42/45 |
| Detail / basic / Spanish | 27/27, 3/3, 3/3 | 27/27, 3/3, 3/3 |
| Misspelt / two pages | 4/6, 3/6 | 5/6, 4/6 |
| Without an answer, declined | 5/5 | 5/5 |
| MRR | 0.87 | 0.90 |
| Faithfulness | 0.99 | 0.99 |
| Seconds, median / worst | 2.1 / 12.2 | 4.0 / 12.6 |
| Tokens to answer, in / out | 88,680 / 5,024 | 95,204 / 5,569 |

The four conditions were met: more questions found, none of the 27 on details lost,
the 5 without an answer still declined, and a median of at most 5 seconds.

## Consequences

**Positive.** Questions 40 and 44 are now found. One rewrite of the 50 failed
(question 45), and the original search still found its page.

**Negative: there is no evidence yet of a gain on unseen questions.** The two gained
are the ones that shaped the design. Of the six added to test it, 47, 48 and 50 are
missed with and without it, and the other three were found already.

**Negative: a difference of two could partly be chance**, with one run each.

**Negative: a rewrite can push out the best passage.** In question 9 the page was
still found, but the passage with the example was probably displaced. The answer
then said that the documentation has no such example; without rewriting it quoted
it. The code it gave was still valid. hit@5 counts pages, so it does not see this.

**Negative: the median time nearly doubled**, and each question makes one more call to
the model. From the tokens above and Cloudflare's prices, a question costs about 20
neurons instead of 19. That is an estimate, not a reading of the account.

**Negative: a complete evaluation can show as failed.** The program exits with 1 when
a rewrite fails or the judge gives no score for one answer. The figures above are
complete all the same.

**Guesses, unmeasured:** the 5 seconds, the two queries and their 500 characters.
