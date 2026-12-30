# Proposal: the stream consumer and the content fetch

- **Status:** Approved by Carlos on 2026-12-29 with every recommended answer,
  changed for the deployment approved with it: a `--once` mode (decision 5).
  Recorded in ADRs 0010 and 0011. Also approved by Carlos: a `--once` run that
  leaves an entry pending exits 1 (decision 5). Built and wired, and it has run
  against the real services, started by hand: there is no schedule. Everything under
  "What it waits on" has since arrived.
- **Date:** 2026-12-29
- **Scope:** `ARCHITECTURE.md` Phase 9, first part: reading `documents.events`,
  calling `IndexDocument`, and fetching content over HTTP (contracts ADR 0010).

## What it waits on

- **The content route is not built or deployed** in ingestion (only its port, use
  case and adapter). The fetch can be written and tested against a local stand-in.
- **The result events are not approved** (contracts pull request 23). This consumer
  publishes nothing yet.
- **`contains` needs a real vector store**, which has its own proposal. Until then
  the consumer runs only against the in-memory double, which forgets on restart.

## Shape

The consumer is an inbound adapter, started by `python -m rag_retrieval.consumer`.
It reads one entry, validates it with `rag_contracts`, translates it into domain
types and calls `IndexDocument`. The content fetch implements
`DocumentContentSource`. **No port and no domain type changes.**

In C# or Java terms it is a hosted background service or a message-driven bean. The
patterns are the **consumer group** and the **idempotent receiver**: delivery is
at-least-once, so a repeat must be harmless. The trade-off: retries are simple and
nothing is dropped during an outage, but an entry that can never succeed is retried
until a person looks at it.

## Decisions

### 1. When an entry is acknowledged (`XACK`)

| Case | Action |
|---|---|
| Any `IndexOutcome`, success or permanent failure | acknowledge, log with `document_id` |
| A port raises | do not acknowledge |
| Unknown `event_type`, or a payload that is malformed | acknowledge, log the entry id |
| A `schema_version` this consumer does not know | do not acknowledge |
| A pending entry that the stream has since trimmed | acknowledge, log the loss |

Idempotency is `IndexDocument`'s first step, `contains(document_id)`, with `store`
replacing every chunk (retrieval ADR 0005). When result events exist, publishing
goes between indexing and `XACK` (contracts ADR 0011).

**Rejected: acknowledge on read** (`NOACK`). A crash loses the document.
**Rejected: a set of seen entry ids in Redis.** It costs commands and can disagree
with the index.

### 2. Retrying entries that were not acknowledged

Redis does not deliver a pending entry again by itself. The consumer has a **fixed
name** and reads its own pending entries at startup and after any failure, then new
ones. Each pending entry is tried once per cycle, so one that always fails does not
block new ones. Between failing cycles it waits, doubling from 5 s up to 5 minutes.
**No attempt limit.**

**Rejected: `XAUTOCLAIM`.** It is for taking over another consumer's entries. There
is one consumer, and it was not part of the Upstash test.
**Rejected: a dead-letter stream, or dropping after N attempts.** Nothing would read
the first, and the second loses documents during a long outage.

### 3. Creating the group

At startup, `XGROUP CREATE documents.events retrieval 0 MKSTREAM`, treating "already
exists" as success. It also restores the group if the database is recreated.

**Rejected: starting at `$`.** Everything published before the first run is skipped.

### 4. Polling and Upstash's command limit

The recorded limits are **500,000 commands a month**, each command counted once,
shared with ingestion's relay (ingestion ADR 0027), and a free database deleted
after about 30 idle days. **For the long-running mode, not used in production:**
`XREADGROUP ... COUNT 1 BLOCK 30000`, with a socket timeout of 40 s. By arithmetic, an idle month is 86,400 reads, about 17%
of the allowance. Each event adds a read and an `XACK`.

**Rejected: polling every second** (about 2.6 million, five times the allowance).
**Rejected: a 60 s block.** It halves the cost, but a longer idle connection is more
likely to be cut, and that has not been measured.

**Unverified:** no repository document records that Upstash serves `BLOCK` over the
protocol or how it bills it, and `XGROUP CREATE`, `XREADGROUP` and `XACK` have only
been run in its console (ingestion ADR 0030). The implementation must check this
with `redis-py` against Upstash before it is relied on.

### 5. One process, one entry at a time

**In production, `python -m rag_retrieval.consumer --once`**, from a scheduled
GitHub Actions job (ADR 0011). It reads its pending entries, each once, then new
ones without `BLOCK` until none is left, and exits. The next run is the retry, so
the waits of decision 2 apply only to the long-running mode, which stays for local
use. Runs must not overlap, because they share the consumer's name.

**Exit status.** A `--once` run that leaves any entry pending exits 1, as when
Redis fails, so the scheduled job is shown as failed and GitHub can email about it.
The other entries are still handled first. **Rejected: exit 0 and rely on the
log**, which nobody reads. **Rejected: a separate exit code**, which the job would
treat the same.

**Rejected: a thread inside the FastAPI process.** Indexing would compete with
queries and share their lifecycle. **Rejected: several workers.** No measured need.
**Rejected: an always-on process in production.** No free host chosen for this
service runs one (ADR 0011).

### 6. Fetching the content

- `GET {INGESTION_BASE_URL}/documents/{document_id}/content`, built only from
  configuration and the id. Redirects are not followed.
- Timeout **90 s**, because a cold start can take close to a minute.
- Retry a timeout, a connection failure, a cut-off body or a `5xx` **three times,
  after 1, 2 and 4 s**, then raise: the entry stays pending (decision 2).
- Return `None` **only** for `404` with code `document_not_found`. Any other status
  raises, including any other `404`. Until the route is deployed every fetch gets
  such a `404`, and reading it as "not found" would discard real documents.
- A hash mismatch stays permanent, as ADR 0010 recommends and Phase 8 built.

**Rejected: no retry in the process.** Every blip waits for the next cycle.
**Rejected: retrying inside the process until it works.** One document blocks all.

### 7. Libraries and configuration

- **`redis` (redis-py, synchronous)**, as ingestion (its ADR 0030). Rejected:
  Upstash's REST API, which ties the adapter to one vendor.
- **The standard library's `urllib.request`** for the one `GET`. Rejected: `httpx`,
  a dependency this does not yet need.
- **`pydantic-settings`** for `REDIS_URL` (a secret) and `INGESTION_BASE_URL`, as
  ingestion. Rejected: reading `os.environ` by hand, with its own validation.
- **`testcontainers`** (development only), to test against a real Redis, with an
  `integration` marker. Rejected: mocking the client. A local run without Docker
  would then no longer give CI's coverage number.
- Logs are one JSON object per line, as ingestion (its ADR 0016), without the URL's
  password or exception text.

## Tests

The fetch against a local HTTP server: each status, a slow reply and a cut-off body.
The consumer against a real Redis: every row of decision 1, redelivery after a
failure, a restart with pending entries, a duplicate that indexes once, and a
`--once` run that drains the stream and exits 1 while an entry keeps failing.

## Order of work

The ADR; the content fetch; the consumer; the command. Each a pull request under 400
lines.

## Questions, all answered "as recommended" on 2026-12-29

1. Retry temporary failures with no limit and no dead-letter stream?
   **Recommended: yes.**
2. Add `redis`, `pydantic-settings` and `testcontainers`, with `urllib` for HTTP?
   **Recommended: yes.**
3. Block for 30 seconds on each read? **Recommended: yes.** It now applies only
   to the long-running mode (decision 5).
4. Keep the consumer off the production stream until it can publish results?
   Otherwise documents it acknowledges first stay `pending` for ever.
   **Recommended: yes.**
