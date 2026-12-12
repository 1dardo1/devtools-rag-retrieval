# CLAUDE.md — devtools-rag-retrieval

You are working on the **retrieval service** of the Devtools RAG system.

## Read first

1. `docs/COLLABORATION.md` — the working agreement. It overrides your defaults.
   Propose before implementing. Never commit to `main`. Every change goes through
   a pull request. Every proposal names a rejected alternative.
2. `docs/ARCHITECTURE.md` — the full system: three repositories, why they are
   split, the principles in section 4, and the build order. Phases 8 to 12 are
   this repository's. It is a copy of ingestion's and kept identical to it.
3. `docs/proposals/toolchain-scaffold.md` — how this repository gets its
   toolchain, in five pull requests, all merged or in review. Its decisions 1 to 6
   are recorded in `docs/adr/0002-*.md`.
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

**It exists.** Python 3.14, `uv`, `hatchling`, `ruff`, `mypy --strict`, `pytest`
and `coverage`, at the versions ingestion locks (ADR 0002). Before opening a pull
request: `uv sync --locked`, `uv run ruff check`, `uv run ruff format --check .`,
`uv run mypy`, `uv run coverage run -m pytest`, `uv run coverage report`. There is
no integration half yet, so a local report is the number CI enforces.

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
disagree, the collaboration protocol wins. There are no hooks yet; they would run
`ruff`, `mypy` and the tests, which now exist, so adding them is a proposal of its own.

## Current phase

**The toolchain scaffold is complete once its fifth pull request merges.** Pull
requests 1 to 4 are merged: the working agreement, `docs/ARCHITECTURE.md` with
ADRs 0001 and 0002, the toolchain, and CI. The fifth, the pinned contracts
dependency, is in review.

- **Done:** the scaffold proposal, the agent tooling in `.claude/`, the working
  agreement, the architecture copy and ADRs 0001 and 0002, the toolchain, and CI.
  CI's one job, `Lint, types, tests`, is green on `main`.
- **In review:** scaffold pull request 5 of 5: `devtools-rag-contracts` as a Git
  dependency pinned by tag `v0.3.0` (never `v0.2.0`), one import test, and the
  new packages' lock lines (ADR 0002).
- **The `main` ruleset is not verified from here.** Rulesets need GitHub Pro on a
  private repository, so this session cannot read or set it. **Carlos must set or
  confirm it**, with `Lint, types, tests` as a required check; do not assume it
  is set.
- **Next:** no retrieval code. **Before any, Carlos settles how the consumer
  fetches content** (see "Decisions this service waits on"); then Phase 8 begins
  with its own proposals and ADRs.

**Keep this section current.** It is the first thing a new session reads, and a
stale one sends the work in the wrong direction.
