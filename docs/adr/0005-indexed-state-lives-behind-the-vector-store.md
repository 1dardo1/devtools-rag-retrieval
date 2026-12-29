# 5. Indexed state lives behind the vector store

- **Status:** Accepted
- **Last revised:** 2026-12-29

## Context

Delivery is at-least-once, so indexing must be idempotent (principle 7), and
`document_id` is what identifies a repeat.

## Options considered

- **A separate `IndexedDocumentRepository`.** Rejected: this service has no
  relational store, and a second one could disagree with the index after a crash.
- **Ask `VectorStore`.** Chosen.

## Decision

`VectorStore` answers `contains(document_id)`, true only once every chunk is
written. `store` replaces every chunk held for the document. A chunk is identified
by `(document_id, position)`. The ports are not written yet.

## Consequences

**Positive.** There is one record of what is indexed, and a retry is safe.

**Negative: every vector store adapter has to provide that guarantee**, and how is
a Phase 9 decision that is not yet proved against any store.
