# Proposal: rewrite the question before searching

- **Status:** Approved by Carlos on 2026-12-30, with the recommended answer to every
  question. Built and switched off. Not measured yet, so step 3 of "Pull requests"
  is still to come.
- **Date:** 2026-12-30
- **Scope:** one new port, one adapter, and a change to `AnswerQuery`. No new
  dependency, no change to the API, the index or the contracts.

## Why

The evaluation (run 52774155892) found the right pages for 37 of 39 questions. The
two misses are failures of the search, not of the model that answers:

- **40**, *"fastapi aply same dependancy to all the rutes"*: the misspelt words match
  nothing in the search by words, and the page on global dependencies was not found.
  The answer was confident and did not solve the question.
- **44**, *create a consumer group and take over a crashed consumer's messages*: one
  search for two things; only the page of the first was found.

## Shape and why this way

Before searching, the model turns the question into one or two search queries: the
spelling corrected, and one query for each thing asked. For example:

| Question | Searches added |
|---|---|
| fastapi aply same dependancy to all the rutes | FastAPI apply the same dependency to all routes |
| 44 | Create a Redis consumer group from the start of a stream / Claim pending messages of a crashed consumer |

`AnswerQuery` searches with the original question **and** with those, merges what
they found and asks the model the original question, as today. The examples are what
we would want; no real call has been made.

The trade-off: one more model call for each question, in exchange for searches that
do not depend on how well the question was written.

## Decisions

### 1. The original question is always searched too

A rewrite can lose or change something. Searching the original as well keeps a bad
rewrite from hiding what is found today.

**Rejected: searching only the rewrites.** Cheaper by one search, but every one of the
37 hits would then depend on the rewrite. **The cost:** up to three searches.

### 2. Still five passages, taken in turns

The best of each search, then the second of each, without repeats, until there are
five. So each half of a question has a place.

**Rejected: more passages.** It does not correct spelling, and every question would
pay for it: passages are most of what an answer costs. **The cost:** the question as asked
keeps its best three passages beside one rewrite, or its best two beside two.
Decision 6 measures it.

### 3. A failed rewrite is not a failed question

If the call fails, takes too long or returns nothing usable, the original question is
searched alone, as today, and the log says so. At most two lines of the reply are
used, each cut at 500 characters. The call waits 5 seconds and is not repeated.

**Rejected: reporting an error.** It would make the service less available for an
improvement it can do without.

### 4. The same model, behind a port of its own

`QuestionRewriter.rewrite(question) -> Sequence[str]`, over Cloudflare's `gemma-4`,
which is already in use and free. Text in the question that tries to instruct the
model can only change what is searched for, in the one collection the server chose.

**Rejected: a spelling library.** No call and no wait, but it would be a new
dependency, does not know names such as `Depends` or `XAUTOCLAIM`, and does not split
a question. **Rejected: a method on `LLMClient`.** Uploads would have to carry it too.

### 5. Not for uploaded documents

They are searched in memory, and no evaluation measures them. **The cost:** misspelt
questions about them stay as they are.

### 6. It stays only if it measures better

It ships **switched off** (`REWRITE_QUESTIONS`, off by default), and the `Evaluate`
workflow gets an option to run with it. First, six new questions, three misspelt and
three needing two pages, since 40 and 44 have now shaped the design and prove little.
Then two runs over the same 50 questions, without it and with it. It is switched on
only if, with it:

- it finds more of the questions than without it;
- none of the 27 on details is lost;
- the 5 without an answer are still declined;
- the median time is at most 5 seconds.

Otherwise the code is removed. **Rejected: switching it on and looking later.** The
first 27 questions already do well, so any harm would go unseen.

## Cost, estimated and not measured

| | Today | With it |
|---|---|---|
| Neurons for a question | about 19 | about 22 |
| Questions in a day's free allowance | about 520 | about 450 |
| Seconds, median | 3.3 | 1 to 2 more |

It assumes 200 tokens in and 40 out for the rewrite. The log and the evaluation have
to count these tokens apart: today a second call would overwrite the first one's.
The two runs take about 6,000 of the 10,000 neurons of a day, so they need a day with
little other use.

## What I am least sure of

- **That the search is the only cause of 40.** I have not seen how far down the right
  page was. If it was just below the fifth place, reordering what is found with a
  ranking model could be enough; that would be the next thing to try.
- **The time.** The slowest answer already took 25.4 seconds, and I do not know why.
- **The size of the measure.** Six harder questions of each of the two kinds, asked
  once, show a clear improvement or a clear harm, and not a small one.

## Pull requests

1. The six questions.
2. The port, the adapter, the change to `AnswerQuery` and the switch, off, with the
   option in `Evaluate`.
3. After the two runs: an ADR, and either the switch on or the code removed.

## Questions for Carlos

1. Do you accept one more model call for each question, about 1 to 2 seconds and 15%
   more of the allowance? **Recommended: yes**, subject to decision 6.
2. Are the four conditions of decision 6 the right bar? **Recommended: yes.**
3. Leave uploaded documents out for now? **Recommended: yes.**
