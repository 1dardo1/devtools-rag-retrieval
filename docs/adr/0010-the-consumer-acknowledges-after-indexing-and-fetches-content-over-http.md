# 10. The consumer acknowledges after indexing and fetches content over HTTP

- **Status:** Accepted
- **Last revised:** 2026-12-31

## Context

`documents.events` delivers at least once, and the event does not carry the
content. Contracts ADR 0010 decides that retrieval fetches it from ingestion and
leaves failure handling to this service. The detail, approved by Carlos on
2026-12-29, is `docs/proposals/phase-9-consumer.md`. The first version had no limit on
attempts. On 2026-12-31 Carlos approved one, so that the consumer can run without a
person (`docs/proposals/automatic-indexing.md`).

## Options considered

- **Acknowledge on read (`NOACK`).** Rejected: a crash loses the document.
- **A set of seen entry ids in Redis.** Rejected: it costs commands and can
  disagree with the index.
- **`XAUTOCLAIM`, or a dead-letter stream.** Rejected: there is one consumer, and
  nothing would read the stream.
- **No limit on attempts.** Chosen first, and rejected on 2026-12-31: a document that
  can never be stored is embedded again on every run.
- **Dropping after N attempts in a row.** Rejected: with a run every 30 minutes, five
  attempts last two and a half hours, and a longer outage would lose documents.
- **A limit by age alone.** Rejected: it allows about 48 attempts a day.
- **Not counting an attempt refused because the day's allowance is spent.** Rejected:
  Redis counts deliveries, not reasons, so it would need a count of our own.
- **Read the group from `$`.** Rejected: it skips everything already published.
- **No retry inside a fetch, or retry until it works.** Rejected: every blip
  waits for the next run, or one document blocks all.
- **`httpx`.** Rejected: a dependency one `GET` does not need.
- **Acknowledge after indexing, a fixed consumer name, a bounded retry, and
  `urllib`.** Chosen.

## Decision

**Consumer.** One consumer with a fixed name in the group `retrieval`, one entry
at a time. An entry is acknowledged after any `IndexOutcome`, once its result
event is published (contracts ADR 0011), or when it can never be read (unknown
`event_type`, malformed payload, or already trimmed). It is not acknowledged when
a port raises, publishing included, until its last attempt (below), or when the `schema_version` is unknown. Idempotency
is `VectorStore.contains(document_id)` (ADR 0005). Pending entries that are due are
read before new ones, each once per run. In production the consumer runs with
`--once` and exits (ADR 0011). A `--once` run in which any entry failed exits 1, as it
does when Redis fails, so the run is shown as failed. The long-running mode does not
exit.

**Attempts.** Redis counts how many times each pending entry was delivered, and that
count is the limit: nothing else is stored. An entry is tried three times in a row, then
once a day. When the eighth attempt fails it is dropped: the consumer reports
`DocumentIndexingFailed` with the reason `gave_up`, acknowledges it, logs it and fails
the run. One that reaches a ninth delivery, because a run was killed during the eighth,
is dropped without trying. An entry that waits for its next day is skipped and fails
nothing; `--retry-waiting` tries it now, and that try counts towards the eight.

Before giving up, the consumer asks the index whether it holds the document: an earlier
attempt may have stored it without managing to say so. If it does, `DocumentIndexed` is
reported instead.

Three failures are not the document's, and never lead to dropping it:

- **An unknown `schema_version`, or an index that does not answer.** From the fourth
  attempt on, the consumer looks at the entry first, with `XRANGE`, which counts no
  delivery. If it is one of these, it starts the day's wait again (`XCLAIM` with
  `JUSTID`), and the attempt is not counted.
- **A document already dealt with whose result could not be published.** The question to
  the index, above, settles it.

The first version set the count back with `XCLAIM ... RETRYCOUNT`. **Upstash refuses that
option** (seen in its console on 2026-12-31), although Redis accepts it.

When the embedding provider says that the day's allowance is spent, the run stops there,
as failed: every other entry would be refused too, and lose an attempt. The long-running
mode only waits, as after any other failure.

**Content fetch.** `GET {base URL}/documents/{document_id}/content`, built from
configuration and the id, following no redirect, with a 90 s timeout. A timeout,
a connection failure, a cut-off body or a `5xx` is retried after 1, 2 and 4 s,
then raised. Only a `404` with code `document_not_found` means there is no such
document. Every other answer raises at once.

**Libraries**, added with the code that needs them: `redis`, `pydantic-settings`,
and `testcontainers` for development.

## Consequences

**Positive.** A repeat is harmless, and a route that is not deployed cannot make
documents look deleted. A failure shows as a failed run. A document that can never be
stored costs eight attempts and no more.

**Negative: a document can be lost to an outage longer than about five days**, or sooner
if a person keeps asking for the waiting ones to be tried. An outage of the index loses
none. The document is
then `failed` in ingestion, which is final: it has to be uploaded again, with a new id.

**Negative: a document that fails three times in a short outage waits a day**, unless a
person runs the workflow with **Try the waiting ones now**.

**Negative: the numbers are judgement.** No document had failed for good when they were
chosen, so there was nothing to measure them with.

**Negative: the 90 s bounds each socket operation, not the whole request.** A
server that sends a byte now and then can hold a fetch for longer.

**Negative: a body cut short is only detected if the response declares its length
or is chunked.** Otherwise it shows up as a hash mismatch, which is permanent.

**Verified by the consumer's runs** since 2026-12-30: `XGROUP CREATE`, `XREADGROUP`
and `XACK` work against Upstash through `redis`, over TLS, and the fetch works against
the deployed ingestion service.

**Upstash counts deliveries as Redis does**: checked in its console on 2026-12-31, with
`XREADGROUP` and `XPENDING`. `XCLAIM` with `JUSTID` too: it kept the count and started the
wait again.

**Unverified:** `XREADGROUP` with `BLOCK`, which only the long-running mode uses, has not
been run against Upstash.
