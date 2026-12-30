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
  **The route is built and merged in ingestion.** Whether the deployed service
  serves it has not been checked from here.
- **Indexing is reported back through a second Redis stream** (contracts ADRs
  0011 and 0012): retrieval will publish `DocumentIndexed` or
  `DocumentIndexingFailed` to `documents.indexing`, and ingestion consumes them.
  The events are released in contracts `v0.4.0`. Ingestion's consumer is built and
  is a step of its scheduled relay workflow. Retrieval's publisher is built and
  acknowledges the `DocumentIngested` entry only after publishing the result.
  `consumer.yml` runs it, by hand only; **no run against the real services has been seen.**
- **Delivery is at-least-once, and the consumer must be idempotent** (principle
  7). `document_id` identifies a repeat; **`content_hash` alone does not**,
  because the same content can be stored again under a new `document_id`.
- **There is no global ordering guarantee** (ingestion ADR 0012).
- **The stream is bounded by an approximate `MAXLEN ~ 100000`** (ingestion ADR
  0029), so a consumer that is down for longer than the stream holds loses events.
- **`rag_contracts` is consumed as a Git dependency pinned by tag** (contracts
  ADR 0008), today `v0.4.0`. **Never `v0.2.0`**: it has no `py.typed`.

## Decisions this service waits on

- **A schedule for the consumer** (ADR 0011). Until then it runs by hand.
- **Qdrant's documentation** has no licence that was found. Its pages are left out
  of the corpus, which Carlos confirmed on 2026-12-30 (ADR 0016).
- Chunking (ADR 0009), the providers (ADRs 0006 to 0008: Cloudflare Workers AI
  for the LLM and the embeddings, a free Qdrant Cloud cluster for the vectors) and
  the vector store's index (ADR 0012) are decided. The project must cost nothing.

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
request: `uv sync --locked --all-groups` (without it `ragas` is missing and
`mypy` and the tests fail), `uv run ruff check`, `uv run ruff format --check .`,
`uv run mypy`, `uv run coverage run -m pytest`, `uv run coverage report`. Tests
marked `integration` start a real Redis with `testcontainers` and need a Docker
daemon; without one, run `-m "not integration"` and pass `--fail-under=0` to the
report, and CI's number is the one that counts.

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
CI, and the pinned contracts dependency (now `v0.4.0`, never `v0.2.0`).
CI's checks are the job `Lint, types, tests`; two more jobs build and start the
container.

- **Content fetch and report-back are decided** (contracts ADRs 0010 to 0012).
  Ingestion's content route and its consumer of the results are built; the
  consumer is scheduled with its relay.
- **The `main` ruleset is not verified from here.** Rulesets need GitHub Pro on a
  private repository, so this session cannot read or set it. **Carlos must make the
  repository public and set or confirm the ruleset**, with `Lint, types, tests` as
  a required check; do not assume it is set.
- **Phase 8 is complete** (`docs/proposals/phase-8-domain.md`, accepted
  2026-12-29; ADRs 0003 to 0005): the domain types, the five ports, `IndexDocument`
  and `AnswerQuery`, which runs end to end against in-memory doubles. No `Clock`
  port yet.
- **Phase 9 has started.** Built: the `Chunker` adapter
  (`infrastructure/markdown_chunker.py`, ADR 0009), the content fetch, the
  consumer (`infrastructure/stream_consumer.py`, ADR 0010) with its command,
  `python -m rag_retrieval.consumer [--once]`, and the publisher of the indexing
  results (`infrastructure/stream_reporter.py`, ADR 0013). **The consumer's
  command is wired** to Cloudflare's embeddings, the Qdrant index
  `chunks-cloudflare-bge-m3` and the publisher.
  `.github/workflows/consumer.yml` runs it by hand only, from `main`, with the
  environment `consumer` (ADR 0011). **It ran for real on 2026-12-30** (GitHub
  Actions run 52734671471) and indexed 3 documents, as reported to the session
  that wrote this; the run was not read from here. `XREADGROUP` with `BLOCK`,
  which only the continuous mode uses, has not been run against Upstash.
- **The embedding and vector store proposals are approved** (2026-12-29; ADRs 0007
  and 0012). The Qdrant adapter is built (`infrastructure/qdrant_store.py`),
  tested against a server; the consumer's run above was its first use of a cluster.
  The Ollama embedding adapter is built and has never been run against Ollama.
- **The query API is built** (`docs/proposals/phase-9-query.md`, ADR 0014):
  `POST /query`, `GET /corpus` (what the index holds) and `GET /health` in `api/`, `CloudflareLLM`, and the command
  `python -m rag_retrieval.main`. **It is deployed** at
  `https://devtools-rag-retrieval.onrender.com` and answered a question there on
  2026-12-30, on the code before the next point.
- **An access key and a page** (ADR 0014, corrected 2026-12-30): `QUERY_API_KEY`,
  and `GET /` to ask from a browser. Without the variable on Render, anyone can ask.
  `QUERY_GUEST_KEY` is for a link given to recruiters (`/#key=...`), with 20
  questions a day of its own.
- **A visitor can ask about a document of their own** (ADR 0017): `POST /uploads`
  keeps its text in memory until 00:00 UTC. It never goes to Qdrant or ingestion.
- **The deployment files are built:** `Dockerfile`, `render.yaml` for the query API
  and `compose.yaml` with the app and Qdrant. CI builds and starts the image and
  the stack with dummy settings. The hand-run smoke check is removed.
- **The Cloudflare embedding adapter is built** and wired into the query API
  (`EMBEDDING_PROVIDER=cloudflare`) and the consumer. A real call on
  2026-12-30 (GitHub Actions run 52719611147) confirmed the request and answer of
  both Workers AI models. **A spent allowance (429, code 3036) was not observed**;
  both adapters report it as `AnswerUnavailable` with `ALLOWANCE_SPENT`.
- **39 pages are indexed** (2026-12-30: 34 by consumer run 52739798897, then the
  five introduction pages), and ingestion recorded the results.
- **Next:** rewriting the question before searching, for those two misses, approved
  on 2026-12-30 (`docs/proposals/question-rewriting.md`), is built and **switched
  off** (`REWRITE_QUESTIONS`). Run `Evaluate` without it and with it, over the 50
  questions, and then switch it on or remove it.

- **Sentry and LLM traces are postponed** (ADR 0015).
- **The corpus loader and the evaluation are built** (ADR 0016).
  `tools/load_corpus.py` is a program run by hand, **not the service**: it calls
  ingestion's write API with `WRITE_API_KEY`, which the service never does or
  holds. **The `Load corpus` workflow uploaded 34 pages on 2026-12-30** (run
  52734941539), Qdrant's 6 left out. `evaluation/run.py` needs
  `uv sync --locked --all-groups`. **The `Evaluate` workflow ran on 2026-12-30** (run
  52770804696): hit@5 27/27. With twelve harder questions (33 to 44) it was 37/39
  (run 52774155892), faithfulness 0.99, about 2,500 neurons; it missed 40 and 44.
  An AI agent checked the answers of its questions against the documentation, and
  Carlos accepted those of 1 to 32 on 2026-12-30 without verifying each himself.

**Keep this section current.** It is the first thing a new session reads, and a
stale one sends the work in the wrong direction.
