# 7. Embeddings come from bge-m3 on Cloudflare Workers AI

- **Status:** Accepted
- **Last revised:** 2026-12-29

## Context

`EmbeddingProvider` needs a model. The corpus is in English and questions may be
in Spanish, so the model has to be multilingual, and it has to cost nothing.
Changing it means reindexing everything. Facts below come from official pages
consulted on 2026-12-29; this system has measured none of them.

## Options considered

- **Cloudflare `bge-m3`.** Chosen.
- **Qdrant Cloud Inference, `multilingual-e5-small`.** Rejected: the free cluster
  offers only an unspecified subset of the models.
- **FastEmbed, run locally, `paraphrase-multilingual-MiniLM`.** Rejected: whether it
  fits in Render's free 512 MB has not been measured.
- **Voyage `voyage-4-lite`.** Rejected: without a card, training on the content
  cannot be turned off, and the limits without one are unconfirmed.
- **`bge-small-en`.** Rejected: English only.

## Decision

The hosted `EmbeddingProvider` adapter calls `bge-m3` on Cloudflare Workers AI, on
the Free plan of ADR 0006. Vectors have 1,024 dimensions.

If answering moves to the fallback of ADR 0006, embeddings stay here, so nothing
is reindexed. The local implementation that `docs/ARCHITECTURE.md` Phase 9 also
names is not chosen by this record.

## Consequences

**Positive.** One provider and one free allowance serve both models, and Spanish
questions can be asked over English text.

**Negative: indexing competes with questions for the 10,000 neurons a day.**
Indexing 10 million tokens is estimated at about 10,750 neurons, a little more
than one day, so a full reindex can leave no allowance for answering.

**Negative: the stored vectors are tied to this model.** If Cloudflare withdraws
it or its free plan, the corpus has to be embedded again elsewhere.

**Unverified:**

- Retrieval quality on this corpus and in Spanish is unmeasured.
- What `bge-m3` does with a chunk over its input limit, truncating or refusing, has
  not been checked. Code blocks are never split, so the adapter's proposal has to
  settle it.
