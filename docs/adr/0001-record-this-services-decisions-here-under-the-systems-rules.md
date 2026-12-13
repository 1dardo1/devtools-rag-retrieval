# 1. Record this service's decisions here, under the system's rules

- **Status:** Accepted
- **Last revised:** 2026-11-27

## Context

The retrieval service is about to make the decisions `docs/ARCHITECTURE.md`
section 4 principle 9 says need a record: the vector store, the chunking
strategy and the embedding model. The LLM provider, the consumer's idempotency
and the evaluation method are of the same kind. None is written down, and this
repository has had no `docs/adr/` until now.

Two records elsewhere already set the rules. Ingestion ADR 0001 defines what an
ADR is in this system: Nygard's format, at least one rejected alternative and
one negative consequence, and records corrected in place rather than
superseded. Contracts ADR 0001 defines where a record lives: a decision that
binds more than one repository goes in `devtools-rag-contracts/docs/adr/`, and a
decision only one service would have to undo goes in that service. It already
names "its vector store, its chunking" as a service's own.

## Options considered

- **Record retrieval's decisions in the contracts repository.** It holds the
  system-wide records already. Rejected: contracts ADR 0001 sends local decisions
  to the service, and the contracts package would become a second home for
  reasoning that only this service acts on.
- **Create `docs/adr/` only when the first real decision is made.** Rejected:
  that decision is the toolchain (scaffold pull request 3), and the `new-adr`
  skill and the `adr-writer` agent in `.claude/` need the directory and its
  numbering rule to exist first.
- **This service's own `docs/adr/`, under the two existing records.** Chosen.

## Decision

Records in this directory follow ingestion ADR 0001 exactly. Their split with
the contracts repository follows contracts ADR 0001.

### What belongs here

A decision that only this service would have to undo: the vector store and its
index, the chunking strategy, the embedding model, the LLM provider and its
prompts, the consumer's idempotency, the evaluation method, this service's own
HTTP API, its toolchain, its container and its deployment.

### What belongs in the contracts repository

The shape of any event, including any event this service publishes, and any
decision ingestion would also have to obey.

**A decision that changes both services**, such as how the consumer fetches a
document's content, is system-wide even when most of the code lives here.

### Numbering is per repository

This directory numbers from 0001 on its own. Records cite others as
**"ingestion ADR 0012"** or **"contracts ADR 0007"**, and this directory's as
**"retrieval ADR 0002"** whenever the context is ambiguous. The copied
`ARCHITECTURE.md` and `COLLABORATION.md` carry a header saying that unqualified
numbers in them are ingestion's.

### Records are corrected in place

When a decision changes, or a record turns out to state something untrue, the
record is edited through a pull request, and its **`Last revised`** date moves.
`docs/adr/` shows only decisions in force.

## Consequences

**Positive.** Retrieval's decisions have one place, under the same rules as the
other two repositories, and the agent tooling has somewhere to write.

**Negative: a reader now needs three directories.** Cross-references between
them are links between repositories, which resolve only on GitHub or with the
three clones side by side. Nothing in CI checks them.

**Negative: the line between local and system-wide is a judgement**, and the
first case was already disputed. How the consumer fetches content touches both
services. It was recorded in contracts as ADR 0010, because it is a boundary
between two services, while the route it names is described by ingestion's own
OpenAPI and belongs to ingestion (contracts ADR 0010 decision 4).

**Negative: this record depends on two others.** If ingestion ADR 0001 or
contracts ADR 0001 is corrected, this one may need correcting too, and nothing
links the three changes except review.
