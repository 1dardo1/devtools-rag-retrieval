# 4. The domain defines its own types

- **Status:** Accepted
- **Last revised:** 2026-12-29

## Context

`DocumentIngested` in `rag_contracts` already describes a document and its
metadata. The domain may import only the standard library
(`docs/ARCHITECTURE.md` principle 2).

## Options considered

- **Use the contracts' Pydantic models in the domain.** It saves a translation.
  Rejected: the domain would import Pydantic and a wire schema, so a change on the
  wire would reach the use cases.
- **Standard-library types of the domain's own.** Chosen.

## Decision

`rag_retrieval.domain` defines its value objects and entities itself. The Phase 9
consumer translates the event into them. They are internal types, not a second
definition of the event (principle 6). `doc_type` stays open text (contracts ADR
0007).

## Consequences

**Positive.** A wire change stops at the consumer, and
`test_the_domain_imports_nothing_external` holds the rule.

**Negative: there is a translation to write and keep in step**, and a new event
field does not reach the domain until someone adds it in both places.
