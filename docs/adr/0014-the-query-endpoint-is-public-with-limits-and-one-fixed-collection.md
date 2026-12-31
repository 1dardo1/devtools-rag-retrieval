# 14. The query endpoint is public, limited, and searches one configured collection

- **Status:** Accepted
- **Last revised:** 2026-12-31

## Context

Phase 9 adds `POST /query`. It is meant as a demo anyone can try, on the free
plans of ADRs 0006 and 0011, so every question spends a shared daily allowance.
Ingestion's write API was public then (ingestion ADR 0025): whoever knew a
collection's id could upload documents into it, and their text would reach the
model. It now needs a key (ingestion ADR 0033). Carlos approved
`docs/proposals/phase-9-query.md`, decisions 2, 7 and 8, on 2026-12-29.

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

## Correction, 2026-12-30: an access key and a page

The service was deployed, and a page at `/` was wanted to ask it from a browser,
which makes spending the day's allowance easier. Carlos approved the page **with a
key**. The title's "public" and the rejection of an API key no longer hold.

- `POST /query` needs `QUERY_API_KEY` in the `X-API-Key` header, compared in
  constant time, before the limits, so a wrong key spends none of them. Unset,
  anyone can ask, as before, and the service says so when it starts.
- `GET /` serves one HTML file from this service: same origin, so still no CORS.
  It writes the model's text only as text (headings, lists, bold and code become
  elements, never links), lists the cited sources first, its content security policy runs only
  its own script, and it keeps the key in the browser's storage.
- Rejected: **leaving it open**, one visitor can spend the day; **a site of its
  own**, needs CORS and a second deployment; **Streamlit or Gradio**, a large
  dependency and another process for one field.
- Costs: the demo is closed to whoever has no key; anyone with access to the
  browser can read the stored key; wrong guesses are not limited.

## Addition, 2026-12-30: a guest key

Carlos approved a link that lets a recruiter try the service. `QUERY_GUEST_KEY`
is a second key, refused unless a different `QUERY_API_KEY` is set. All guests
together have 20 accepted questions a day (UTC), counted within the 100 and the
5 a minute. The link carries the key in its fragment (`/#key=...`), which is not
sent to the server; the page keeps it and takes it out of the address bar.
Rejected: **accounts**, which nobody makes to try a demo; **no key**, which
cannot be revoked without closing the owner out too. Costs: whoever sees the
link can use it, guests can spend the minute's five, and the twenty are counted
in memory, so a restart starts them again.

## Addition, 2026-12-30: the guest key is published

Carlos asked that visitors of his portfolio need no key. Its link to this service
now carries the guest key, so that key is public on purpose and is a plain word,
not a random value. What protects the service is no longer that few people know it,
but the guests' own limits: 20 questions and 5 uploads a day. The owner's key stays
secret. Rejected: **unsetting `QUERY_API_KEY`**, which removes the guests' separate
limits and turns uploads off; **a page that sends the guest key by itself**, which
opens the service to everyone who finds the address and needs code. Costs: one
visitor can spend every guest's day; changing the key on Render breaks the
portfolio's link until that is changed too.

## Addition, 2026-12-30: what the index holds

`GET /corpus`, without a key, gives each library's version, pages, passages and
types of page, and the page shows it. It is read from the index and kept for ten
minutes, a failure for thirty seconds; nothing else limits it. Rejected: **the list in
`tools/corpus.json`**, which says what should be loaded, not what is. Cost: every
passage's metadata is read each time, which is fine for hundreds, not for millions.

## Addition, 2026-12-31: whether the allowance is spent

Carlos asked that the page say when the free allowance is used up and when it renews.
`GET /allowance`, without a key, answers `spent` and `renews_at`, and the page shows a
notice before anyone asks. It uses what the last question found out; after ten minutes,
or after a restart, it embeds one word to find out, at most once in ten minutes.
Rejected: **a notice only after a refused question**, which nobody sees before asking,
because the service forgets each time Render puts it to sleep; **reading the account's
usage from Cloudflare**, which needs a token with more permissions. Costs: one more
public route, and `renews_at` is what Cloudflare documents, not what was seen (ADR 0006),
so the page says that it may take longer.

## Consequences

**Positive.** Anyone with the key can try the service (see the correction), it
cannot run up a bill on a free plan,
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
