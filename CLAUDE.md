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
- **It calls ingestion's HTTP API for exactly one thing**: `GET
  /documents/{document_id}/content`, to fetch bytes (contracts ADR 0010). No other
  route, and it sets no status over HTTP.
- **It does not define event shapes.** Every published event lives only in
  `devtools-rag-contracts` (principle 6). Restating one here defeats the split.
- **It does not optimise before it measures** (principle 10). Caching,
  quantisation or index tuning wait for the evaluation of Phase 11.

## What is already fixed, and where

These come from the contracts repository and the ingestion service, which are
ahead of this one. They are constraints, not choices.

- **One event exists: `DocumentIngested`**, with `document_id`, `collection_id`,
  `content_hash`, `metadata` and `occurred_at` (contracts ADR 0007).
- **It does not carry the content, and the consumer fetches it over HTTP**
  (contracts ADR 0010, accepted 2026-12-12). Ingestion will serve the raw bytes at
  `GET /documents/{document_id}/content`: `200`, `application/octet-stream`, no
  JSON, no metadata, no authentication until Phase 13. Retrieval builds the URL
  from a configured base URL and the event's `document_id`, never from anything
  the event names, and checks the SHA-256 of the body against `content_hash`.
  **The route is not built in ingestion yet, so nothing here calls ingestion until
  it exists.**
- **Indexing is reported back through a second Redis stream** (contracts ADR 0011,
  accepted 2026-12-12), **mechanism only**: retrieval will publish a result event
  per document it indexes or fails to index, and ingestion will consume it. The
  stream's name and bound and the event's class names and fields are **not
  decided**; they come from Phase 8. Retrieval acknowledges the `DocumentIngested`
  entry only after publishing the result.
- **Delivery is at-least-once, and the consumer must be idempotent** (principle
  7). `document_id` identifies a repeat; **`content_hash` alone does not**,
  because the same content can be stored again under a new `document_id`.
- **There is no global ordering guarantee** (ingestion ADR 0012).
- **The stream is bounded by an approximate `MAXLEN ~ 100000`** (ingestion ADR
  0029), so a consumer that is down for longer than the stream holds loses events.
- **`rag_contracts` is consumed as a Git dependency pinned by tag** (contracts
  ADR 0008), today `v0.3.0`. **Never `v0.2.0`**: it has no `py.typed`.

## Decisions this service waits on

- **Retrieval's failure handling when it fetches content** is a recommendation of
  ADR 0010 to Phase 9, not a decision: retry with backoff on a timeout, a
  connection failure or a `5xx` (the first request after an idle period can take
  close to a minute); `404 document_not_found` is permanent, so acknowledge it and
  log the `document_id`; a body whose SHA-256 differs from `content_hash` is a
  non-retryable error; do not acknowledge the stream entry until the document is
  indexed; on redelivery, check whether the `document_id` is already indexed
  before fetching again.
- **The result events** of ADR 0011: their class names and fields, a failure
  reason, the second stream's name and bound. They come from Phase 8 and then a
  contracts ADR and release (ADR 0008). Ingestion's consumer ships before
  retrieval starts publishing.
- **The vector store's index**: an ADR (principle 9), not written yet. Chunking
  is decided (ADR 0009). The providers are chosen: Cloudflare Workers AI for the
  LLM (ADR 0006) and the embeddings (ADR 0007), and Qdrant Cloud's free cluster for
  the vectors (ADR 0008). The project must cost nothing.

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

**The toolchain scaffold is complete.** All five pull requests are merged: the
working agreement, `docs/ARCHITECTURE.md` with ADRs 0001 and 0002, the toolchain,
CI, and the pinned contracts dependency (`v0.3.0`, never `v0.2.0`; pull request 8).
CI's one job, `Lint, types, tests`, is green on `main`.

- **Content fetch and report-back are decided** (contracts ADRs 0010 and 0011,
  accepted 2026-12-12), as described under "What is already fixed". Both depend on
  work in ingestion that does not exist: the content route, a port change, and a
  consumer for the result stream. Each needs its own proposal there, with Carlos's
  approval.
- **The `main` ruleset is not verified from here.** Rulesets need GitHub Pro on a
  private repository, so this session cannot read or set it. **Carlos must make the
  repository public and set or confirm the ruleset**, with `Lint, types, tests` as
  a required check; do not assume it is set.
- **Phase 8 is complete** (`docs/proposals/phase-8-domain.md`, accepted
  2026-12-29; ADRs 0003 to 0005): the domain types, the five ports, `IndexDocument`
  and `AnswerQuery`, which runs end to end against in-memory doubles. No `Clock`
  port yet. **Next:** Phase 9, where each adapter needs its own proposal.
  Consuming real events still waits on ingestion's content route.
- **Phase 9 has started.** The `Chunker` adapter (`infrastructure/markdown_chunker.py`,
  ADR 0009) and the content fetch adapter are built; nothing runs them yet. The consumer
  is approved (`docs/proposals/phase-9-consumer.md`, ADR 0010) and so is the deployment
  (ADR 0011); the consumer and its command are not built.
- **A follow-up outside this repository:** `docs/ARCHITECTURE.md` still describes
  ingestion as a producer only. It is kept identical in all three repositories, so
  it changes in a pair of pull requests, not here.

**Keep this section current.** It is the first thing a new session reads, and a
stale one sends the work in the wrong direction.
