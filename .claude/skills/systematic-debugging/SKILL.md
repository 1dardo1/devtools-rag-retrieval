---
name: systematic-debugging
description: Use in devtools-rag-retrieval when a test fails, CI is red, the consumer misbehaves, or a query returns wrong or empty results, before proposing any fix. Finds the root cause first, walks the indexing and query paths layer by layer, and stops to report to Carlos when the cause lies outside the approved change.
---

# Root cause before any fix

**No fix without a root cause.** A change that makes a symptom disappear without
explaining it is a guess, and `docs/COLLABORATION.md` section 7 forbids papering
over a failure.

## Phase 1: find the cause

1. **Read the whole error.** The full traceback, the exit code, the CI log of the
   failing step, not just its last line.
2. **Reproduce it as narrowly as possible**, with the single failing test. If it
   does not reproduce, gather more evidence; do not guess.
3. **Check what changed:** `git diff origin/main`, `git log -p -5`, `uv.lock`, the
   pinned contracts tag, the Python version.
4. **Find the failing layer.** Look at what crosses each boundary until you find
   the layer where it goes wrong:
   - **indexing:** stream entry, consumer, `DocumentIngested` from `rag_contracts`,
     content fetch, `Chunker`, `EmbeddingProvider`, `VectorStore`, `IndexingReporter`;
   - **query:** endpoint, `AnswerQuery`, `QuestionRewriter` (ADR 0018), embedding of
     the question, `VectorStore` search, `LLMClient`.

   A wrong answer is often a retrieval problem, not a generation problem: check
   what the search returned before blaming the model.
5. **Suspect non-determinism explicitly.** Embeddings, approximate search and
   language models can return different results for the same input. Pin what can
   be pinned, such as the model version, the index configuration and fixed seeds
   in tests, before concluding that a result is wrong.

If you add temporary logging, use the standard `logging` module with structured
fields, and remove it before committing. Never log a credential or a whole
prompt that may carry user input.

## Phase 2: compare with what works

Find the closest working code: an adapter of the same shape, a test of the same
shape, or the equivalent in `devtools-rag-ingestion`. List every difference.

## Phase 3: one hypothesis at a time

State it: "X is the cause because Y". Make the smallest change that tests it, and
change one thing only. If it fails, form a new hypothesis; do not stack fixes.

## Phase 4: fix, inside the approved scope only

1. **Write the failing test first** (see `test-driven-development`).
2. **Fix the cause, once.** No "while I'm here" changes.
3. **Verify** (see `verification-before-completion`).

**If the cause is outside the change Carlos approved, stop and report it**
(`docs/COLLABORATION.md` section 3, step 3). That applies above all to the event
schema, which lives only in `devtools-rag-contracts` (principle 6 of
`docs/ARCHITECTURE.md`), to a port, a dependency, CI and configuration.

**Never:** weaken an assertion, add `# type: ignore`, skip, delete or quarantine a
test, or re-run CI hoping it turns green.

**Never tune for performance to make a symptom go away** without measuring it with
the evaluation (ADR 0016). Principle 10 of `docs/ARCHITECTURE.md` says there is no
optimization before measurement.

**After three failed fixes, stop.** Write down what you tried and what each
attempt showed, and take it to Carlos.

## Source

Adapted for this repository from `systematic-debugging` in
[obra/superpowers](https://github.com/obra/superpowers) at commit `22f0b46`,
under the MIT licence in `LICENSE` beside this file
(Copyright (c) 2025 Jesse Vincent). The original's TypeScript example and shell
script were not copied.
