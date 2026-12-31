# devtools-rag-retrieval

Ask a question about FastAPI, Pydantic, uv, Redis or pytest and get an answer taken
from their documentation, with its sources. If the documentation it holds does not
cover the question, it is told to say so instead of guessing.

This is the reading half of a RAG system (retrieval-augmented generation: find the
relevant text first, then let a language model answer from it alone). It indexes the
documents the other half accepts, and answers questions about them.

| Repository | What it does |
|---|---|
| [`devtools-rag-ingestion`](https://github.com/1dardo1/devtools-rag-ingestion) | Accepts and stores documents, and announces each one |
| [`devtools-rag-contracts`](https://github.com/1dardo1/devtools-rag-contracts) | The events the two services exchange |
| `devtools-rag-retrieval`, this one | Indexes the documents and answers questions |

**It runs at https://devtools-rag-retrieval.onrender.com**, on free plans only. It
holds 39 pages, in 982 passages. New documents are indexed by themselves, usually within an hour.

**Measured on 2026-12-30:** the right pages reached the model for 37 of 39
questions, in 3.3 seconds per answer (median), at no cost. [What that does and does
not show](#results).

**New to RAG?** [How it works](docs/HOW-IT-WORKS.md) follows a page, a question and
an uploaded file through the service, step by step.

## Try it

Open https://devtools-rag-retrieval.onrender.com. The page shows what the corpus
holds. Asking needs an access key, which the page asks for once; the link on
[Carlos's portfolio](https://1dardo1.github.io/#proyectos) carries a guest one. After 15 quiet minutes the service sleeps, and the first visit takes about a
minute.

From a terminal:

```
curl https://devtools-rag-retrieval.onrender.com/corpus

curl -X POST https://devtools-rag-retrieval.onrender.com/query \
  -H 'Content-Type: application/json' -H "X-API-Key: $QUERY_API_KEY" \
  -d '{"question": "How do I write a field validator?"}'
```

And about a document of your own, with the `upload_id` the first command returns:

```
curl -X POST https://devtools-rag-retrieval.onrender.com/uploads \
  -H 'Content-Type: application/octet-stream' -H "X-API-Key: $QUERY_API_KEY" \
  --data-binary @notes.md

curl -X POST https://devtools-rag-retrieval.onrender.com/query \
  -H 'Content-Type: application/json' -H "X-API-Key: $QUERY_API_KEY" \
  -d '{"question": "What do my notes say?", "upload_id": "..."}'
```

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
GET  /allowance  whether the free allowance is spent and when it renews; no key
GET  /        a page to ask from a browser
```

`sources` lists every passage the model was given, numbered as the answer cites them;
the answer may not cite them all. `/docs` describes the API.

A question with `"upload_id"` is about that document and nothing else. A document
is a PDF with text, or UTF-8 text or Markdown, of at most 2 MB and 200,000
characters. Only its text is kept, in memory: it is gone at 00:00 UTC, or sooner if
the service restarts, which Render's free plan does after 15 idle minutes. Its text
goes to Cloudflare. Without `QUERY_API_KEY` there is no `POST /uploads`
([ADR 0017](docs/adr/0017-uploaded-documents-live-in-memory-until-midnight.md)).

With `QUERY_API_KEY` set, `POST /query` needs it in the `X-API-Key` header, and
the page asks for it once and keeps it in the browser. Unset, anyone can ask.
Use a long random value: nothing limits wrong guesses.

`QUERY_GUEST_KEY`, a second value, is for people you give a link to:
`https://<service>/#key=<guest key>`. All guests share 20 questions and 5
uploads a day, counted in memory, so a restart starts the count again. It is refused
unless a different `QUERY_API_KEY` is set. Change the key to cut the old link off.
Use letters and numbers only in it: it travels in an address. On the deployed service
it is public on purpose, in the portfolio's link (ADR 0014): changing it means
changing that link too.

Treat `answer` as plain text. An error is `{"code": "...", "detail": "..."}`:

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
| 429 | `too_many_uploads` | 10 a day, 5 of them by guests; or 50 attempts |
| 500 | `internal_error` | A defect |
| 502 | `provider_error` | A provider could not do its part |
| 503 | `allowance_spent` | The free allowance is spent until 00:00 UTC |
| 503 | `temporarily_unavailable` | A provider is unreachable or busy |
| 503 | `busy` | 2 questions are already being answered, or a document being read |

On Render, its firewall stands in front and refuses some files by their content, with
a `403` and an HTML page of its own: this README, uploaded on 2026-12-30, was one.

Past about 100 open connections the server answers a plain-text `503`. The limits
are for the whole service and held in memory
([ADR 0014](docs/adr/0014-the-query-endpoint-is-public-with-limits-and-one-fixed-collection.md)).

## Running it

You need Python 3.14, [`uv`](https://docs.astral.sh/uv/), a Qdrant 1.20 or
later, and a Cloudflare account with a Workers AI token, whose free plan is enough.

```
uv sync --locked
uv run python -m rag_retrieval.main --port 8000
```

It exits 2 if a setting is missing or not usable; the log says which are missing.

### Settings

They are read from the environment ([`config.py`](src/rag_retrieval/config.py)). An
empty variable counts as a missing one.

| Variable | Used by | What it is |
|---|---|---|
| `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN` | API, consumer, evaluation | The account of the model and the embeddings |
| `QDRANT_URL` | API, consumer, evaluation | Where the index is |
| `QDRANT_API_KEY` | API, consumer, evaluation | Only for a cluster; sent only over `https`, or to this machine |
| `QUERY_COLLECTION_ID` | API, evaluation | The one collection questions are asked of |
| `EMBEDDING_PROVIDER` | API | `cloudflare` or `ollama`; required |
| `OLLAMA_URL` | API | Where Ollama listens; only for `ollama` |
| `QUERY_API_KEY` | API | What a question has to send in `X-API-Key`; unset, anyone can ask |
| `QUERY_GUEST_KEY` | API | A second key, limited to 20 questions a day |
| `REWRITE_QUESTIONS` | API | `true` to search for the model's rewriting of a question too; off by default, on in `render.yaml` ([ADR 0018](docs/adr/0018-questions-are-rewritten-before-searching.md)) |
| `REDIS_URL` | consumer | The Redis that holds `documents.events` |
| `INGESTION_BASE_URL` | consumer, corpus loader | The ingestion service |
| `WRITE_API_KEY` | corpus loader | Ingestion's write key. The service never uses it |

`ollama` embeds with the `bge-m3` model on your own machine. **The consumer does not
fill its index**: it always writes Cloudflare's. With `ollama`, every question about
the corpus is declined, and that adapter has not been tried against a real Ollama.

### With Docker

```
CLOUDFLARE_ACCOUNT_ID=... CLOUDFLARE_API_TOKEN=... docker compose up --wait
```

This starts the API on `127.0.0.1:8001` and an empty Qdrant on `127.0.0.1:6333`.
Until something is indexed, every question is answered "The corpus does not cover this
question." To fill it:

1. Start ingestion's own Compose stack. It serves its API on `127.0.0.1:8000` and a
   Redis on `127.0.0.1:6379`.
2. Load the corpus with `INGESTION_BASE_URL=http://127.0.0.1:8000` and any value in
   `WRITE_API_KEY` ([below](#the-corpus)). It prints the collection's id.
3. Run the consumer with `REDIS_URL=redis://127.0.0.1:6379/0`, the same
   `INGESTION_BASE_URL` and `QDRANT_URL=http://127.0.0.1:6333`
   ([below](#the-consumer)).
4. Start this stack again with `QUERY_COLLECTION_ID` set to that id.

These steps follow from the code and the two Compose files; they have not been run as
a whole.

### On Render

`render.yaml` describes a free web service in Frankfurt that deploys `main` once
its checks pass ([ADR 0011](docs/adr/0011-deploy-on-free-plans-and-drain-the-stream-from-github-actions.md)).
Its secrets are `QUERY_COLLECTION_ID`, `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`,
`QDRANT_URL`, `QDRANT_API_KEY`, `QUERY_API_KEY` and, for guests, `QUERY_GUEST_KEY`;
none of them is in the repository. Render asks for them when the Blueprint is created;
one added later is set by hand in the service's Environment tab.

The free plan's 750 hours a month are per workspace, shared with ingestion if both are
in one.

## The consumer

```
uv run python -m rag_retrieval.consumer --once
```

It drains the stream `documents.events`: it fetches each document from ingestion, cuts
it into passages, embeds them with Cloudflare, stores them in Qdrant and publishes the
result, which ingestion records. It creates the index if there is none. Without
`--once` it keeps waiting for more.

It exits 0 when nothing failed, 1 if Redis or Qdrant failed or a document did, and 2 on
bad configuration. Every document is embedded, which spends the free allowance, and a run
stops when the day's allowance is spent.

A document that fails is tried by the next two runs, then once a day. When the eighth
attempt fails it is reported to ingestion as `failed`, with the reason `gave_up`, and not
tried again: upload it again for that. One that waits for its next day fails no run;
`--once --retry-waiting` tries it now, and that try counts towards the eight
([ADR 0010](docs/adr/0010-the-consumer-acknowledges-after-indexing-and-fetches-content-over-http.md)).

The `Consumer` workflow runs it from the Actions tab, on `main` only, with the secrets
of the environment `consumer`. **Try the waiting ones now** is that option. A
Cloudflare Worker, kept in ingestion, also starts it every 30 minutes
([ADR 0011](docs/adr/0011-deploy-on-free-plans-and-drain-the-stream-from-github-actions.md)).

**Run it on your machine against a local Redis only.** With the production `REDIS_URL`
and a local `QDRANT_URL` it would index each document on your machine, report it as
indexed and acknowledge it: the deployed index would never get it.

## The corpus

`tools/corpus.json` lists 45 documentation pages of FastAPI, Pydantic, Qdrant,
uv, Redis and pytest, each with its licence, its source and the SHA-256 of its
text once converted to Markdown. The text itself is not committed.
`tools/load_corpus.py` fetches, converts and uploads them through ingestion's
write API. It is a program run by hand, not part of the service.

```
uv run python tools/load_corpus.py --dry-run               # reads the pages, uploads nothing
uv run python tools/load_corpus.py                         # the first time
uv run python tools/load_corpus.py --collection-id <id>    # every time after
```

It needs `INGESTION_BASE_URL` and `WRITE_API_KEY`, except for a dry run. The `Load
corpus` workflow runs it too. Loading only submits the pages: run the consumer
afterwards to index them, once ingestion's relay has announced them. Running it again
adds nothing that is already there.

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
text changed is left out and the run fails, unless `--accept-changes` is given, which
adds the new text beside the old one. `--pin` records the new text, to be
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

A run spends about a quarter of the day's free allowance, which the public service
shares.

It asks each question of the indexed corpus and writes `evaluation-report.md`:
whether a right page was among the five passages sent to the model (hit@5 and
MRR), Ragas's faithfulness judged by the same model, seconds, tokens and
estimated neurons. A question that got no answer is counted apart, not as a miss,
and a run that retrieved nothing at all says so and fails. The `Evaluate` workflow runs it and shows the report in the
run's summary. It needs `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`,
`QDRANT_URL`, `QDRANT_API_KEY` and `QUERY_COLLECTION_ID`.

### Results

Two runs on 2026-12-31 over the same 50 questions and 39 indexed pages:
[one](https://github.com/1dardo1/devtools-rag-retrieval/actions/runs/52868463103)
searching only for the question, and
[one](https://github.com/1dardo1/devtools-rag-retrieval/actions/runs/52869698823) that
also searches for the model's rewriting of it, which is what the service does now
([ADR 0018](docs/adr/0018-questions-are-rewritten-before-searching.md)). GitHub shows both
as failed: in the first the judge gave no score for one answer, and in the second one
rewrite failed. All 50 questions were answered in both.

| Measure | Question alone | With rewriting |
|---|---|---|
| Right pages among the five passages (hit@5) | 40 of 45 | **42 of 45** |
| on details of the documentation | 27 of 27 | 27 of 27 |
| on basic questions | 3 of 3 | 3 of 3 |
| on questions in Spanish | 3 of 3 | 3 of 3 |
| on misspelt questions | 4 of 6 | 5 of 6 |
| on questions that need two pages, both found | 3 of 6 | 4 of 6 |
| MRR@5 | 0.87 | 0.90 |
| Faithfulness to the passages, 0 to 1 | 0.99 | 0.99 |
| Questions without an answer, declined without inventing one | 5 of 5 | 5 of 5 |
| Seconds to answer, median and worst | 2.1 and 12.2 | 4.0 and 12.6 |
| Estimated neurons for the run, judge included | 2,885 | 2,862 |

Still missed: a misspelt question about reading a field from another JSON key (47), and
two that need two pages, on trimming a Redis stream (48) and on refusing unknown fields in
a FastAPI endpoint (50).

What weakens these figures:

- The corpus is small, and most of its pages were chosen from the questions.
- The model that writes the answers also judges their faithfulness.
- There are three to six questions of each harder kind, asked once: enough to show a
  fault, not to give a rate.
- The two questions that rewriting gained, 40 and 44, are the ones it was designed for.
- An AI agent, not a person, checked the five declined answers and described the
  misses.

## Working on it

```
uv sync --locked --all-groups
uv run ruff check
uv run ruff format --check .
uv run mypy
uv run coverage run -m pytest
uv run coverage report
```

Tests marked `integration` start a real Redis and Qdrant and need Docker. Without it,
run `uv run pytest -m "not integration"`. No test calls Cloudflare.

The code is hexagonal: `domain/` holds the types and the ports, `application/` the use
cases, `infrastructure/` the adapters and `api/` the routes. The decisions are in
[`docs/adr/`](docs/adr/), the whole system in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
and the way of working in [`docs/COLLABORATION.md`](docs/COLLABORATION.md).
