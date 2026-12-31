# 10. The consumer acknowledges after indexing and fetches content over HTTP

- **Status:** Accepted
- **Last revised:** 2026-12-31

## Context

`documents.events` delivers at least once, and the event does not carry the
content. Contracts ADR 0010 decides that retrieval fetches it from ingestion and
leaves failure handling to this service. The detail, approved by Carlos on
2026-12-29, is `docs/proposals/phase-9-consumer.md`.

## Options considered

- **Acknowledge on read (`NOACK`).** Rejected: a crash loses the document.
- **A set of seen entry ids in Redis.** Rejected: it costs commands and can
  disagree with the index.
- **`XAUTOCLAIM`, a dead-letter stream, or dropping after N attempts.** Rejected:
  there is one consumer, nothing would read the stream, and dropping loses
  documents during a long outage.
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
a port raises, publishing included, or the `schema_version` is unknown. Idempotency
is `VectorStore.contains(document_id)` (ADR 0005). Pending entries are read before
new ones, each once per run, with no attempt limit. In production the consumer
runs with `--once` and exits (ADR 0011). A `--once` run that leaves any entry
pending exits 1, as it does when Redis fails, so the scheduled run is shown as
failed. The long-running mode does not exit.

**Content fetch.** `GET {base URL}/documents/{document_id}/content`, built from
configuration and the id, following no redirect, with a 90 s timeout. A timeout,
a connection failure, a cut-off body or a `5xx` is retried after 1, 2 and 4 s,
then raised. Only a `404` with code `document_not_found` means there is no such
document. Every other answer raises at once.

**Libraries**, added with the code that needs them: `redis`, `pydantic-settings`,
and `testcontainers` for development.

## Consequences

**Positive.** A repeat is harmless, an outage drops nothing, and a route that is
not deployed cannot make documents look deleted. An entry left pending shows as a
failed run.

**Negative: an entry that can never succeed is retried on every run until a person
looks at it**, and costs commands and, up to four requests each time, ingestion's
instance hours. Every one of those runs fails until then, including the runs that
indexed everything else.

**Negative: the 90 s bounds each socket operation, not the whole request.** A
server that sends a byte now and then can hold a fetch for longer.

**Negative: a body cut short is only detected if the response declares its length
or is chunked.** Otherwise it shows up as a hash mismatch, which is permanent.

**Verified by the consumer's runs** since 2026-12-30: `XGROUP CREATE`, `XREADGROUP`
and `XACK` work against Upstash through `redis`, over TLS, and the fetch works against
the deployed ingestion service.

**Unverified:** `XREADGROUP` with `BLOCK`, which only the long-running mode uses, has
not been run against Upstash.
