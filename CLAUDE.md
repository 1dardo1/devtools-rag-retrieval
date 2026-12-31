# CLAUDE.md — devtools-rag-retrieval

You are working on the **retrieval service** of the Devtools RAG system.

## Read first

1. `docs/COLLABORATION.md` — the working agreement. It overrides your defaults.
   Propose before implementing. Never commit to `main`. Every change goes through
   a pull request. Every proposal names a rejected alternative.
2. `docs/ARCHITECTURE.md` — the full system: three repositories, why they are
   split, the principles in section 4, and the build order. Phases 8 to 12 are
   this repository's. It is a copy of ingestion's and kept identical to it.
3. `docs/HOW-IT-WORKS.md` — what happens when a page is indexed, a question is
   asked and a document is uploaded, with a link to the ADR behind each step.
4. `docs/adr/` — this service's decisions, 0001 to 0017. `docs/proposals/` holds the
   detail behind them; where the two differ, the ADR wins.
5. `../devtools-rag-contracts/` — the event contract and the system-wide ADRs.
   Its `docs/EVENT-INVENTORY.md` describes `DocumentIngested` field by field.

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

- **This service consumes one event, `DocumentIngested`**, with `document_id`,
  `collection_id`, `content_hash`, `metadata` and `occurred_at` (contracts ADR 0007).
- **It does not carry the content, and the consumer fetches it over HTTP**
  (contracts ADR 0010) from `GET /documents/{document_id}/content`: raw bytes, no
  authentication until Phase 13. The URL is built from a configured base URL and the
  event's `document_id`, never from anything the event names, and the SHA-256 of the
  body is checked against `content_hash`. The deployed ingestion service serves it.
- **It publishes two, `DocumentIndexed` and `DocumentIndexingFailed`**, to the stream
  `documents.indexing` (contracts ADRs 0011 and 0012), and acknowledges the
  `DocumentIngested` entry only after that. Ingestion's scheduled relay workflow
  records them, and documents do reach the status `indexed`.
- **Delivery is at-least-once, and the consumer must be idempotent** (principle
  7). `document_id` identifies a repeat; **`content_hash` alone does not**,
  because the same content can be stored again under a new `document_id`.
- **There is no global ordering guarantee** (ingestion ADR 0012).
- **The stream is bounded by an approximate `MAXLEN ~ 100000`** (ingestion ADR
  0029), so a consumer that is down for longer than the stream holds loses events.
- **`rag_contracts` is consumed as a Git dependency pinned by tag** (contracts
  ADR 0008), today `v0.4.0`. **Never `v0.2.0`**: it has no `py.typed`.

## Decisions this service waits on

- **Starting the consumer by itself** is approved and not built
  (`docs/proposals/automatic-indexing.md`): ingestion's Cloudflare trigger will start it
  every 30 minutes. Until then a person does. The limit on attempts it needed is built
  (ADR 0010).
- **Sentry and LLM traces are postponed**, not dropped (ADR 0015).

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
- **The project must cost nothing**: every provider is on a free plan (ADRs 0006 to
  0008 and 0011).
- **Everything that lands in the repository is in English** (principle 8).

## The toolchain

Python 3.14, `uv`, `hatchling`, `ruff`, `mypy --strict`, `pytest`
and `coverage`, at the versions ingestion locks (ADR 0002). Before opening a pull
request: `uv sync --locked --all-groups` (without it `ragas` is missing and
`mypy` and the tests fail), `uv run ruff check`, `uv run ruff format --check .`,
`uv run mypy`, `uv run coverage run -m pytest`, `uv run coverage report`. Tests
marked `integration` start a real Redis or Qdrant with `testcontainers` and need a
Docker daemon; without one, run `-m "not integration"` and pass `--fail-under=0` to the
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
disagree, the collaboration protocol wins. There are no hooks; adding
them is a proposal of its own.

## Current phase

**The service runs, and Phases 8 and 9 are done.** Phases 10 and 11 are done except
Sentry and LLM traces (ADR 0015). For Phase 12, both services are public, and
https://devtools-rag-retrieval.onrender.com answers from pages submitted to the deployed
ingestion service; the consumer in between is started by hand. Phase 13 has not started, though limits,
two access keys and the fencing of passages came early (ADR 0014).

- **The query API** has `GET /`, `POST /query`, `GET /corpus`, `GET /allowance`,
  `GET /health` and `POST /uploads` (ADRs 0014 and 0017). `QUERY_API_KEY` and `QUERY_GUEST_KEY` are set
  on Render. The guest key is public on purpose: the portfolio's link carries it.
- **The corpus** is 39 pages, 982 passages. `tools/corpus.json` lists 45: Qdrant's 6
  are left out, because no licence for them was found (ADR 0016).
- **Questions are rewritten before searching** (ADR 0018), on in `render.yaml` with
  `REWRITE_QUESTIONS`; the default in the code is off.
- **The last evaluation** (runs 52868463103 and 52869698823, 2026-12-31, 50 questions)
  found the right pages for 40 of 45 without rewriting and 42 with it, with a
  faithfulness of 0.99; with it, it misses 47, 48 and 50. No person has verified the expected
  answers: an AI agent checked them, and Carlos accepted 1 to 32 without verifying
  each himself.
- **CI has three jobs.** `Lint, types, tests` is required by the ruleset of `main`; the
  two that start the image and the Compose stack are not.

**Next:** in ingestion, the trigger starts this consumer too, and the watchdog checks it
(above).

### Traps

- **Run the consumer on your machine against a local Redis only.** With the production
  `REDIS_URL` and a local `QDRANT_URL` it acknowledges and reports as indexed documents
  that the deployed index never gets.
- **Two consumer runs must never overlap**: its name is fixed, and a pending entry
  belongs to a name (ADR 0010).
- **Upstash is not all of Redis**: `XCLAIM` refuses `IDLE`, `TIME`, `RETRYCOUNT`, `FORCE`
  and `LASTID` there. Try a new command in its console before relying on it.
- **The write key belongs to `tools/load_corpus.py`**, a program run by hand. The
  service never holds it.
- **The API must stay one process**: its limits and the uploaded documents are held in
  memory. Any restart empties them.
- **Without `QUERY_API_KEY` anyone can ask**, and `POST /uploads` does not exist.
- **Render's firewall refuses some uploads** before they reach the service, with a `403`
  and an HTML page (seen on 2026-12-30 with this repository's README).
- **Indexing, evaluating and answering share 10,000 free neurons a day.** An evaluation
  of 50 questions takes about 2,900. **Two in one night left the public page without
  answers on 2026-12-31**: count what the last 24 hours spent, not only today (ADR 0006). It exits 1, and GitHub shows it red, when the judge
  gives no score for an answer or a rewrite fails: read the report before repeating it.
- **The free Qdrant cluster** is suspended after a week without use and deleted after
  four more without being reactivated (ADR 0008).
- **Nothing fills the Ollama index.** The consumer always writes Cloudflare's,
  `chunks-cloudflare-bge-m3`, so with `EMBEDDING_PROVIDER=ollama` every question about
  the corpus is declined.
- **Never observed:** the Ollama adapter against a real Ollama; the consumer's continuous mode (`XREADGROUP`
  with `BLOCK`) against Upstash.

**Keep this section current.** It is the first thing a new session reads, and a
stale one sends the work in the wrong direction. History belongs in the ADRs and git.
