# 8. Vectors are stored in a Qdrant Cloud free cluster

- **Status:** Accepted
- **Last revised:** 2026-12-31

## Context

`VectorStore` needs a real store. `docs/ARCHITECTURE.md` names Qdrant, and the
project has to cost nothing. Facts below come from Qdrant's documentation and a
comparison of free services consulted on 2026-12-29; none had been tried here then.

## Options considered

- **Qdrant Cloud free cluster.** Chosen.
- **pgvector on PostgreSQL.** It is the way out if no card may be given. Rejected:
  Carlos accepts giving the card, and the architecture names Qdrant. pgvector has
  not been evaluated.
- **Self-hosted Qdrant.** Rejected: it needs a host. Oracle's Always Free asks for
  a card too and can reclaim idle machines, and on Carlos's computer the demo
  stops when it is switched off.

## Decision

The deployed `VectorStore` adapter uses a Qdrant Cloud free cluster.

This record chooses the provider only. The index, the filters and the hybrid
search are ADR 0012. The adapter has to provide the guarantee of ADR 0005.

## Consequences

**Positive.** Qdrant is managed for us at no charge, and the `VectorStore` port
keeps the choice to one adapter.

**Negative: creating the cluster requires a payment card.** Qdrant's
documentation says it is not charged. Carlos accepts this.

**Negative: the cluster is suspended after one week without use and deleted after
four weeks without being reactivated.** A deleted index has to be rebuilt, which
spends the embedding allowance of ADR 0007. ADR 0012 has each consumer run read
from it, but the consumer runs only by hand (ADR 0011), so nothing keeps the
cluster in use on its own.

**Verified:** the corpus, 39 pages in 982 passages of 1,024 dimensions, fits in the
free cluster.

**Unverified:** how suspension looks to a client, and how reactivation is done.
