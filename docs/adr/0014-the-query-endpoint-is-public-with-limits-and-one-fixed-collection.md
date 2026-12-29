# 14. The query endpoint is public, limited, and searches one configured collection

- **Status:** Accepted
- **Last revised:** 2026-12-29

## Context

Phase 9 adds `POST /query`. It is meant as a demo anyone can try, on the free
plans of ADRs 0006 and 0011, so every question spends a shared daily allowance.
Ingestion's write API is public until Phase 13 (ingestion ADR 0025): whoever
knows a collection's id can upload documents into it, and their text reaches the
model. Carlos approved `docs/proposals/phase-9-query.md`, decisions 2, 7 and 8,
on 2026-12-29.

## Options considered

- **The server fixes the collection.** Chosen. **`collection_id` in the request**
  was rejected: more general, but it publishes the id of the corpus.
- **No key, with limits for the whole service.** Chosen. Rejected: **an API key**,
  which closes the public demo; **a limit per client IP**, because Render's
  documentation gives no guarantee about `X-Forwarded-For`; **a limit in Redis**,
  which spends Upstash commands and needs more code.
- **Passages fenced and declared to be data.** Chosen. Rejected: **filtering
  suspicious phrases**, easy to evade and harmful to real documentation; **a
  second model call as a judge**, which doubles the cost.

## Decision

- `QUERY_COLLECTION_ID` is configuration. The request carries only the question.
- A question has 1 to 500 characters, in a body of at most 4 KB that has to
  arrive within 10 seconds (`408`).
- The server takes at most about 100 open connections or requests at once
  (uvicorn's `limit_concurrency`); beyond, it answers a plain-text `503`.
- 5 accepted questions a minute and 100 a day (UTC), and at most 2 in progress,
  all counted in memory. No access key and no CORS headers.
- The system message tells the model to answer only from the passages and to
  ignore instructions found in them. Each passage is fenced by a marker that is
  random per request. The model has no tools, and the prompt holds no secret.
- `sources` is built from stored metadata, never from the model's text, and a
  `source_url` that is not `http` or `https` is left out. A client treats `answer`
  as plain text.

## Consequences

**Positive.** Anyone can try the service, it cannot run up a bill on a free plan,
and the id of the corpus stays private.

**Negative: one abuser can use up everyone's quota**, and the demo then stops
until 00:00 UTC.

**Negative: about 100 idle connections can shut everyone out**, `/health`
included, because nothing limits how long the headers may take.

**Negative: the daily cap is soft.** The counters restart with the process; the
hard stop is Cloudflare's.

**Negative: one collection per deployment**, and its id is only a weak secret.

**Negative: prompt injection is reduced, not removed.** A planted document can
still make an answer wrong or add a bad link.

**Guesses, unmeasured:** the limits, the 10 seconds, the 100, and about 80 neurons for a worst-case
question.
