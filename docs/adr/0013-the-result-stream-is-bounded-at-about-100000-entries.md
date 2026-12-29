# 13. The result stream is bounded at about 100,000 entries

- **Status:** Accepted
- **Last revised:** 2026-12-29

## Context

Retrieval reports what became of each document on `documents.indexing`
(contracts ADRs 0011 and 0012). A Redis stream grows until something trims it,
and the broker's free plan is 250 MB, shared with `documents.events`. Contracts
ADR 0012 leaves the bound to this service: the publisher sets it, and it is
recorded here. It is not part of the contracts package.

## Options considered

- **`MAXLEN ~ 100000` on every `XADD`.** Chosen: the bound ingestion uses on the
  other stream (its ADR 0029).
- **`MAXLEN ~ 10000`.** Rejected: reports are lost sooner while ingestion's
  consumer is off.
- **No bound.** Rejected: it grows until writes fail.
- **`MINID`, by age.** Rejected: it needs an outage window nobody has stated.

## Decision

The publisher passes `MAXLEN ~ 100000`, approximate, with each `XADD` to
`documents.indexing`. It is a constant in the adapter, not a setting.

## Consequences

**Positive.** The stream's size is limited without a job that trims it.

**Negative: a report can be lost.** If ingestion's consumer is off for longer
than the stream holds, the oldest reports are trimmed and those documents stay
`pending`: a stale status, never a wrong one.

**Negative: the size rests on a guess.** At about 200 bytes an entry, not
measured, it is about 20 MB of the 250 MB. It would nearly fill the 30 MB of the
fallback broker, so switching brokers means recomputing both bounds.

**Negative: the trim is approximate**, so the stream can hold somewhat more.
