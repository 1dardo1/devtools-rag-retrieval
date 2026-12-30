# Proposal: publishing the indexing results

- **Status:** Approved by Carlos on 2026-12-29, with the changes to existing tests.
  Built and wired: the consumer's command publishes the results, and ingestion records
  them.
- **Date:** 2026-12-29
- **Scope:** `ARCHITECTURE.md` Phase 9: reporting each indexing on
  `documents.indexing` (contracts ADRs 0011 and 0012).

## Already decided

- Two events, `DocumentIndexed` and `DocumentIndexingFailed`, from `rag_contracts`
  `v0.4.0`. Each entry has `event_type` and a JSON `payload`.
- Only permanent outcomes are reported. `INDEXED` and `ALREADY_INDEXED` are both
  `DocumentIndexed` (Phase 8 proposal).
- The reasons are `content_not_found`, `hash_mismatch`, `not_text` and
  `empty_document` (contracts ADR 0012).
- The consumer publishes after indexing and before `XACK`.
- `MAXLEN ~ 100000` (ADR 0013).

## Shape

The consumer calls a new port, `IndexingReporter`, between `IndexDocument` and
`XACK`. Its adapter does one `XADD`. In C# terms, the consumer takes an
`IIndexingReporter` in its constructor. Retrieval has no database, so it cannot
use an outbox: acknowledging only after publishing stands in for it
(**at-least-once** reporting). A crash between the two repeats the report, and
ingestion ignores repeats.

## Decisions to approve

### 1. The port (adds to `domain/`, so it needs approval)

In `domain/ports.py`:

```python
class IndexingReporter(Protocol):
    def indexed(self, document_id: DocumentId) -> None: ...
    def failed(self, document_id: DocumentId, reason: str) -> None: ...
```

It raises if the report was not accepted. The use case does not change.

**Rejected: the consumer takes the Redis class directly.** No domain change, but
one adapter would depend on another and no double could stand in for it.
**Rejected: `IndexDocument` publishes.** The Phase 8 proposal leaves publishing to
the consumer. **Rejected: one method taking `IndexOutcome`.** The domain cannot
import the application's enum.

### 2. Where the reason's text comes from

A table in the consumer maps each `IndexOutcome` to the wire string, or to nothing
for the two successes, and a test fails if an outcome is missing from it.

**Rejected: the enum member's name in lower case.** Renaming a member would change
the wire, and `EMPTY` is `empty_document`. **Rejected: a `FailureReason` enum in
the domain.** It repeats four members of `IndexOutcome`. **Rejected: an exhaustive
`match`**, which `mypy` would check: coverage counts its impossible fall-through as
a branch never taken, and the floor is 100.

### 3. What a failed publish does

The entry is not acknowledged, the error's class is logged, the other entries are
still handled, and a `--once` run exits 1. There is no retry inside the run: the
next run finds the document indexed and publishes without embedding again.

**Rejected: retrying after 1, 2 and 4 s.** A second retry mechanism for what the
pending entry already does. **Rejected: stopping the run.** One bad publish would
block every document. **Rejected: acknowledging anyway.** The document would stay
`pending` for ever.

### 4. `XADD` and `XACK` as two commands

**Rejected: both in one `MULTI` transaction.** It removes the repeated report,
which is harmless, and has not been tried against Upstash.

### 5. Entries that cannot be read

No report for a malformed payload, an unknown `event_type`, an unknown
`schema_version` or a trimmed entry, as today. Where the entry is acknowledged,
its document stays `pending`.

**Rejected: reporting it as failed when a `document_id` can be picked out.** It
would trust a payload the contract refused, and `failed` is terminal. It would
also need a new reason.

### 6. How the command gets the publisher

Not in this change: `main` receives the reporter with the two model ports, so run
as a command it still refuses to consume. The pull request that wires the
embedding provider and Qdrant also builds `RedisIndexingReporter` from the same
Redis client. There is no new setting and no flag to turn reporting off.

**Rejected: an optional reporter.** A consumer could then acknowledge without
reporting. **Rejected: wiring it now.** There is nothing to run it with.

### 7. Provider selection

Which embedding provider the command builds, and from which variable, belongs to
the wiring proposal, not to the publisher. Recommendation for it:
`EMBEDDING_PROVIDER`, `cloudflare` or `ollama`, required, with no default.

**Rejected: guessing from which credentials are set.** A leftover variable would
silently switch the index.

## Tests

Against a real Redis: each outcome's event and fields; the report is in the
stream before the entry is acknowledged; a failed publish leaves it pending and a
later run reports it without fetching again; unreadable entries report nothing.

## Not included

Wiring the command, any schedule, and the `ARCHITECTURE.md` pair of pull requests
(contracts ADR 0011). Ingestion's consumer is a step of its scheduled relay
workflow, read on its `main`; whether those runs succeed has not been checked
here.
