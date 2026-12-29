# 3. Ports and use cases are synchronous

- **Status:** Accepted
- **Last revised:** 2026-12-29

## Context

Phase 8 writes the ports and use cases (`docs/proposals/phase-8-domain.md`).
Ingestion's are synchronous (ingestion ADR 0007).

## Options considered

- **`async def`.** It serves many slow LLM calls with fewer threads and makes
  token streaming natural. Rejected: it spreads to every port, fake and test, for
  a load nobody has measured.
- **Synchronous.** Chosen.

## Decision

Ports and use cases are declared `def`. The consumer handles one event at a time,
and FastAPI runs a `def` endpoint in a threadpool.

## Consequences

**Positive.** Fakes and tests are plain code, and both services read the same way.

**Negative: streaming answers will be harder**, and each slow LLM call holds a
thread. This is expensive to revisit: signatures, fakes and callers change together.
