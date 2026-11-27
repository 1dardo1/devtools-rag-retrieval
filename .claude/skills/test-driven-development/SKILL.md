---
name: test-driven-development
description: Use in devtools-rag-retrieval when implementing an approved change or fixing a bug, before writing the production code. Red, green, refactor with pytest and in-memory doubles for the retrieval ports, what may and may not be tested against a model, and which tests may never be deleted without approval.
---

# Watch it fail, then make it pass

TDD here starts **after** Carlos has approved the change (`docs/COLLABORATION.md`
section 3, step 3). It does not replace the proposal.

**If you did not watch a test fail, you do not know that it tests anything.**

## The cycle

1. **Red.** Write one test for one behaviour. Before writing it, name the
   production change that would make it fail. Run it and confirm that it fails,
   and fails for the expected reason (the behaviour is missing, not a typo or an
   import error).
2. **Green.** Write the least code that passes. Run that test, then the whole
   suite: green means the suite, not one file.
3. **Refactor.** Only with everything green, and without adding behaviour.

## What a test here may do

- **Use cases are tested with in-memory doubles** (principles 4 and 5 of
  `docs/ARCHITECTURE.md`). Write a fake for each port the use case needs:
  `Chunker`, `EmbeddingProvider`, `VectorStore`, `LLMClient`, and whatever the
  consumer and the content fetch need. A use case that cannot run without
  Qdrant or a model is a design error, not a testing problem.
- **Never mock what we do not own**: no mocked Qdrant client, Redis client, LLM
  SDK or HTTP library (section 7). Adapters are tested against the real thing in
  a container, as integration tests.
- **Never call a paid API in a test**, not even "just once". A hosted embedding
  model or an LLM goes behind its port, and the test uses the fake.
- **Test what is deterministic.** For example: the chunker never splits a fenced
  code block (`docs/ARCHITECTURE.md`, corpus rules); the consumer indexes a
  repeated event once (principle 7); the use case passes the retrieved chunks to
  the `LLMClient`. Whether an answer is good is not a unit test. It is the
  evaluation of Phase 11.
- **Assert behaviour, never implementation.** A test that breaks when the code is
  refactored without a change of behaviour is a bad test.
- **Name tests as sentences about behaviour**, for example
  `test_a_repeated_event_does_not_duplicate_chunks`.

## When the code already exists

**Do not delete approved or merged code**, and **never delete or rewrite an
existing test without Carlos's approval** (section 4). To prove a new test can
fail, revert the production change temporarily, or break it on purpose, run the
test and watch it fail, then restore the code. Say in the pull request that you
did this.

## Checklist before calling it done

- [ ] Every new behaviour has a test, and each test was seen to fail first.
- [ ] Each failure had the expected reason.
- [ ] The whole suite is green, or what could not run here is reported as such
      (`verification-before-completion`).
- [ ] No test calls a paid API, and no test mocks a client we do not own.
- [ ] No existing test was weakened, skipped or removed.

## Source

Adapted for this repository from `test-driven-development` in
[obra/superpowers](https://github.com/obra/superpowers) at commit `22f0b46`,
under the MIT licence in `LICENSE` beside this file
(Copyright (c) 2025 Jesse Vincent). The TypeScript examples, and the rule to
delete code written before its test, were replaced with this repository's
practice.
