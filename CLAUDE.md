# CLAUDE.md — devtools-rag-retrieval

You are working on the **retrieval service** of the Devtools RAG system.

## Read first

1. `docs/COLLABORATION.md` — the working agreement. It overrides your defaults.
   Propose before implementing. Never commit to `main`. Every change goes through
   a pull request. Every proposal names a rejected alternative.
2. `docs/ARCHITECTURE.md` — the full system: three repositories, why they are
   split, the principles in section 4, and the build order. Phases 8 to 12 are
   this repository's. **It arrives with the second scaffold pull request**; until
   then, read `../devtools-rag-ingestion/docs/ARCHITECTURE.md`.
3. `docs/proposals/toolchain-scaffold.md` — how this repository gets its
   toolchain, in five pull requests. **Proposed**; Carlos approves each step.
4. `../devtools-rag-contracts/` — the event contract and the system-wide ADRs.
   Its `docs/EVENT-INVENTORY.md` describes `DocumentIngested` field by field, and
   its `docs/proposals/` holds the two proposals this service waits on (below).

## What this repository is

The read path. It consumes `DocumentIngested` from a Redis stream, fetches the
document's content, chunks it, embeds the chunks, indexes them into Qdrant, and
answers natural-language questions with an LLM, grounded in what it retrieved
(`docs/ARCHITECTURE.md`, Phases 8 and 9). **AI belongs here and only here**:
ingestion knows nothing about embeddings, chunking, vector stores or LLMs.

It is a hexagonal-architecture service in Python, like ingestion: domain, ports,
use cases, adapters, with the dependency arrow pointing inward. The import root
is `rag_retrieval` (ingestion ADR 0003).

## What this repository is NOT

- **It does not write documents.** Ingestion owns them; this service only indexes.
- **It never reads ingestion's database.**
- **It does not define event shapes.** Every published event lives only in
  `devtools-rag-contracts` (principle 6). Restating one here defeats the split.
- **It does not optimise before it measures** (principle 10). Caching,
  quantisation or index tuning wait for the evaluation of Phase 11.

## What is already fixed, and where

These come from the contracts repository and the ingestion service, which are
ahead of this one. They are constraints, not choices.

- **One event exists: `DocumentIngested`**, with `document_id`, `collection_id`,
  `content_hash`, `metadata` and `occurred_at` (contracts ADR 0007).
- **It does not carry the content.** How the consumer gets the bytes is not
  decided yet (below).
- **Delivery is at-least-once, and the consumer must be idempotent** (principle
  7). `document_id` identifies a repeat; **`content_hash` alone does not**,
  because the same content can be stored again under a new `document_id`.
- **There is no global ordering guarantee** (ingestion ADR 0012).
- **The stream is bounded by an approximate `MAXLEN ~ 100000`** (ingestion ADR
  0029), so a consumer that is down for longer than the stream holds loses events.
- **`rag_contracts` is consumed as a Git dependency pinned by tag** (contracts
  ADR 0008), today `v0.3.0`. **Never `v0.2.0`**: it has no `py.typed`.

## Decisions this service waits on

- **How the consumer fetches a document's content.**
  `devtools-rag-contracts/docs/proposals/content-fetch.md` recommends a read
  endpoint on ingestion. `docs/proposals/toolchain-scaffold.md` says retrieval
  must not call ingestion's HTTP API. **The two contradict each other, neither is
  approved, and Carlos decides.** Until then, nothing here calls ingestion.
- **How indexing is reported back**, so ingestion's status can leave `pending`:
  `devtools-rag-contracts/docs/proposals/indexing-report-back.md`, proposed.
- **Whether ports are synchronous**, as ingestion's are (ingestion ADR 0007), and
  **whether time is a port** (ingestion ADR 0009): Phase 8 decisions.
- **The vector store's index, the chunking strategy, the embedding model and the
  LLM provider**: each an ADR (principle 9), none written yet.

## Rules specific to this repository

- **The domain imports nothing external** (principle 2): no Qdrant client, no
  embedding library, no LLM SDK, no Redis client, no FastAPI, no HTTP library. If
  an external type seems necessary, a port is missing.
- **Ports are `typing.Protocol`** (principle 3).
- **Use cases are tested with in-memory doubles** (principle 4) for `Chunker`,
  `EmbeddingProvider`, `VectorStore` and `LLMClient`. Never mock a client we do
  not own. **No test calls a paid API.**
- **Fenced code blocks are never split by the chunker** (`docs/ARCHITECTURE.md`,
  the corpus rules). A truncated example is worse than no example.
- **Everything that lands in the repository is in English** (principle 8).

## The toolchain

**It does not exist yet.** `docs/proposals/toolchain-scaffold.md` plans Python
3.14, `uv`, `hatchling`, `ruff`, `mypy --strict`, `pytest` and `coverage`, at the
versions ingestion locks, and CI. Until its third pull request merges there is
nothing to run, and a change is checked by reading its diff.

## Subagents and skills

In `.claude/`, adapted for this service:

- Skills: `verification-before-completion` before any claim that something is
  done or green; `systematic-debugging` before proposing a fix for any failure;
  `test-driven-development` when implementing an approved change; and `new-adr`
  for any decision record.
- Agents: `boundary-reviewer` after any change under `src/`, and `adr-writer`,
  through `new-adr`, once Carlos has approved a decision that is expensive to
  reverse.

The first three skills are adapted from the MIT-licensed `obra/superpowers` and
keep its licence beside them. Where any of them and `docs/COLLABORATION.md`
disagree, the collaboration protocol wins. There are no hooks yet: they run
`ruff`, `mypy` and the tests, which do not exist yet.

## Current phase

**The toolchain scaffold has started.** The proposal is merged as Proposed, and
this file is part of its first pull request.

- **Done:** the scaffold proposal, and the agent tooling in `.claude/`.
- **In progress:** scaffold pull request 1 of 5, the working agreement
  (`docs/COLLABORATION.md`, the pull request template, this file).
- **Next, in order:** (2) `docs/ARCHITECTURE.md` and ADR 0001; (3) the toolchain
  and ADR 0002, which **adds four dev dependencies and needs Carlos's approval**;
  (4) CI, which **touches CI and needs Carlos's approval**, after whose first run
  Carlos sets the `main` ruleset; (5) the pinned contracts dependency.
- **Before any retrieval code:** Carlos settles how the consumer fetches content.

**Keep this section current.** It is the first thing a new session reads, and a
stale one sends the work in the wrong direction.
