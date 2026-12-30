# devtools-rag-retrieval
Retrieval and answering service for a RAG system over developer documentation. Idempotent event consumer, hybrid search on Qdrant, and quantitative evaluation with Ragas.

**Status:** it runs at https://devtools-rag-retrieval.onrender.com, on free plans
only; asking needs an access key. New documents are indexed by a workflow run by
hand. The ingestion service and the event contract live in `devtools-rag-ingestion`
and `devtools-rag-contracts`.

**Measured on 2026-12-30:** the right pages reached the model for 37 of 39
questions, in 3.3 seconds per answer (median), at no cost. [What that does and does
not show](#results).

## The query API

```
POST /query   {"question": "How do I write a field validator?"}
200           {"answer": "... [1]", "sources": [{"number": 1, "document_id": "...",
               "source_library": "pydantic", "library_version": "2.9",
               "doc_type": "guide", "source_url": "https://..."}]}
POST /uploads a file as the body, to ask about it alone until 00:00 UTC
201           {"upload_id": "...", "passages": 12, "deleted_at": "..."}
GET  /health  200, calls no provider
GET  /corpus  what the index holds, by library; no key, kept for 10 minutes
GET  /        a page to ask from a browser
```

A question with `"upload_id"` is about that document and nothing else. A document
is a PDF with text, or UTF-8 text or Markdown, of at most 2 MB and 200,000
characters. Only its text is kept, in memory: it is gone at 00:00 UTC, or sooner if
the service restarts, which Render's free plan does after 15 idle minutes. Its text
goes to Cloudflare. Without `QUERY_API_KEY` there is no `POST /uploads` (ADR 0017).

With `QUERY_API_KEY` set, `POST /query` needs it in the `X-API-Key` header, and
the page asks for it once and keeps it in the browser. Unset, anyone can ask.
Use a long random value: nothing limits wrong guesses.

`QUERY_GUEST_KEY`, a second value, is for people you give a link to:
`https://<service>/#key=<guest key>`. All guests share 20 questions and 5
uploads a day, counted in memory, so a restart starts the count again. Change the key to cut
the old link off. Use letters and numbers only in it: it travels in an address.

`answer` is plain text. An error is `{"code": "...", "detail": "..."}`:

| Status | Code | Meaning |
|---|---|---|
| 401 | `invalid_api_key` | No access key, or not the right one |
| 404 | `upload_not_found` | The document has been deleted |
| 408 | `request_timeout` | The body did not arrive within 10 seconds, or 60 for a document |
| 413 | `request_too_large` | The body is over 4 KB, or 2 MB for a document |
| 413 | `document_too_long` | Over 200,000 characters, or 400 passages |
| 415 | `unsupported_document` | Neither a PDF nor UTF-8 text |
| 422 | `document_without_text` | Empty, or a scanned PDF |
| 422 | `unreadable_document` | A damaged PDF, or one with a password |
| 422 | `invalid_request` | Not a question of 1 to 500 characters |
| 429 | `too_many_questions` | 5 a minute or 100 a day; see `Retry-After` |
| 429 | `too_many_uploads` | 10 a day, 5 of them by guests |
| 500 | `internal_error` | A defect |
| 502 | `provider_error` | A provider could not do its part |
| 503 | `allowance_spent` | The free allowance is spent until 00:00 UTC |
| 503 | `temporarily_unavailable` | A provider is unreachable or busy |
| 503 | `busy` | 2 questions are already being answered, or a document being read |

Past about 100 open connections the server answers a plain-text `503`. The limits
are for the whole service and held in memory (ADR 0014).

### Running it

It needs a Qdrant and a Cloudflare account for the answers. Embeddings come from
the same account (`EMBEDDING_PROVIDER=cloudflare`) or, for development, from an
Ollama with the `bge-m3` model (`ollama`). Each has its own index.

One real call on 2026-12-30 confirmed the request and answer of both Cloudflare
models. The deployed service answered a question on 2026-12-30. The refusal of a spent
allowance has not been observed.

| Variable | What it is |
|---|---|
| `QUERY_COLLECTION_ID` | The one collection questions are asked of |
| `EMBEDDING_PROVIDER` | `cloudflare` or `ollama` |
| `QUERY_API_KEY` | What a question has to send in `X-API-Key`; unset, none |
| `QUERY_GUEST_KEY` | A second key, limited to 20 questions a day |
| `REWRITE_QUESTIONS` | `true` to search for the model's rewriting of a question too; off by default |
| `OLLAMA_URL` | Where Ollama listens; only for `ollama` |
| `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN` | For the model and the hosted embeddings |
| `QDRANT_URL`, `QDRANT_API_KEY` | The key only for a cluster |

```
uv sync --locked
uv run python -m rag_retrieval.main --port 8000
```

### With Docker

```
CLOUDFLARE_ACCOUNT_ID=... CLOUDFLARE_API_TOKEN=... docker compose up --wait
```

This starts the API on `127.0.0.1:8001` and an empty Qdrant on `127.0.0.1:6333`.
To answer anything, the consumer has to fill it, run outside Compose with that
`QDRANT_URL`, and `QUERY_COLLECTION_ID` has to name the collection it indexed.
Until then every question is answered "The corpus does not cover this question."

**Fill it from a local Redis only**: start ingestion's Compose stack and run the
consumer with `REDIS_URL=redis://127.0.0.1:6379/0` and
`INGESTION_BASE_URL=http://127.0.0.1:8000`. With the production `REDIS_URL` it
would acknowledge documents that the deployed index never gets.

### On Render

`render.yaml` describes a free web service in Frankfurt that deploys `main` once
its checks pass (ADR 0011). Its secrets are `QUERY_COLLECTION_ID`,
`CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, `QDRANT_URL`, `QDRANT_API_KEY`
`QUERY_API_KEY` and, for guests, `QUERY_GUEST_KEY`; none of them is in the repository. Render asks for them when
the Blueprint is created; one added later is set by hand in the service's
Environment tab. The demonstration is the page at `/`; `/docs` describes the API.

**The service sleeps after 15 minutes without traffic and takes about a minute to
wake.** The free plan's 750 hours a month are per workspace, shared with
ingestion if both are in one.

## The consumer

`uv run python -m rag_retrieval.consumer --once` drains `documents.events`:
it fetches each document from ingestion, chunks it, embeds it with Cloudflare,
indexes it into Qdrant and publishes the result. It exits 0 when the stream is
drained, 1 if Redis or Qdrant failed or an entry was left pending, and 2 on bad
configuration.

It needs `REDIS_URL`, `INGESTION_BASE_URL`, `CLOUDFLARE_ACCOUNT_ID`,
`CLOUDFLARE_API_TOKEN`, `QDRANT_URL` and, for a cluster, `QDRANT_API_KEY`. Every
document on the stream is embedded, which spends the free allowance.

The `Consumer` workflow runs it by hand, from the Actions tab, on `main` only.
Its job uses the environment `consumer`, and takes those variables from that
environment's secrets or the repository's. It has no schedule yet (ADR 0011).

**Run it on your machine against a local Redis only**, such as the one in
ingestion's `compose.yaml` (`redis://127.0.0.1:6379/0`, with `INGESTION_BASE_URL`
its local API). With the production `REDIS_URL` and a local `QDRANT_URL` it
would index each document on your machine, report it as indexed and acknowledge
it: the deployed index would never get it.

## The corpus

`tools/corpus.json` lists 45 documentation pages of FastAPI, Pydantic, Qdrant,
uv, Redis and pytest, each with its licence, its source and the SHA-256 of its
text once converted to Markdown. The text itself is not committed.
`tools/load_corpus.py` fetches, converts and uploads them through ingestion's
write API. It is a program run by hand, not part of the service.

```
uv run python tools/load_corpus.py --dry-run
```

The `Load corpus` workflow runs it with `INGESTION_BASE_URL` and `WRITE_API_KEY`.
The first run prints the collection's id; give it to every later run. If that id
was never printed, give a new `collection_name` instead.

Each uploaded document starts, under its title, with its address, its copyright
notice, a link to its licence and a line saying it was converted and modified.

| Library | Licence of its documentation |
|---|---|
| FastAPI, Pydantic, pytest | MIT |
| uv | MIT or Apache-2.0 |
| Redis | [CC BY-NC-SA 4.0](https://github.com/redis/docs/blob/main/LICENSE): non-commercial, converted and shortened here |
| Qdrant | None published. **Left out unless `--include-unlicensed` is given** |

Each uploaded document keeps its page's address in `source_url`. The sites serve
their latest version, which may be newer than the version recorded: a page whose
text changed is left out and the run fails. `--pin` records the new text, to be
reviewed as a change to the manifest.

## Evaluation

`evaluation/questions.json` holds 45 questions the corpus answers and 5 it does
not. Eighteen are harder: basic, in Spanish, misspelt, or needing two pages. **An AI
agent checked the expected answers against the documentation. Carlos accepted the
first 32 on 2026-12-30 without verifying each himself; no person has verified the
harder ones.**

```
uv sync --locked --group evaluation
uv run python evaluation/run.py            # --rewrite to rewrite questions first
```

It asks each question of the indexed corpus and writes `evaluation-report.md`:
whether a right page was among the five passages sent to the model (hit@5 and
MRR), Ragas's faithfulness judged by the same model, seconds, tokens and
estimated neurons. A question that got no answer is counted apart, not as a miss,
and a run that retrieved nothing at all says so and fails. The `Evaluate` workflow runs it and shows the report in the
run's summary. It needs `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`,
`QDRANT_URL`, `QDRANT_API_KEY` and `QUERY_COLLECTION_ID`.

### Results

[Run 52774155892](https://github.com/1dardo1/devtools-rag-retrieval/actions/runs/52774155892),
on 2026-12-30, over 39 indexed pages. Questions 45 to 50 were added after it:

| Measure | Value |
|---|---|
| Right pages among the five passages (hit@5) | **37 of 39** |
| on details of the documentation | 27 of 27 |
| on basic questions | 3 of 3 |
| on questions in Spanish | 3 of 3 |
| on misspelt questions | 2 of 3 |
| on questions that need two pages, both found | 2 of 3 |
| MRR@5 | 0.92 |
| Faithfulness to the passages, 0 to 1 | 0.99 |
| Questions without an answer, declined without inventing one | 5 of 5 |
| Seconds to answer, median and worst | 3.3 and 25.4 |
| Estimated neurons for the run, judge included | 2,468 of the 10,000 free each day |

The two misses:

- *"fastapi aply same dependancy to all the rutes"*: the page on global dependencies
  was not found, and the answer explained how to repeat the dependency instead. Its
  faithfulness is still 1.00: that measure says an answer follows its passages, not
  that it is right.
- *A Redis consumer group that also takes over a crashed consumer's messages*: only
  the first half was found, and the answer says that the second is missing.

What weakens these figures:

- The corpus is small, and most of its pages were chosen from the questions.
- The model that writes the answers also judges their faithfulness.
- There are three questions of each harder kind: enough to show a fault, not to give
  a rate.
- An AI agent, not a person, checked the five declined answers and described the two
  misses.
