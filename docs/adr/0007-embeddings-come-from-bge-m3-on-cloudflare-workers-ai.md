# 7. Embeddings come from bge-m3 on Cloudflare Workers AI

- **Status:** Accepted
- **Last revised:** 2026-12-31

## Context

`EmbeddingProvider` needs a model. The corpus is in English and questions may be
in Spanish, so the model has to be multilingual, and it has to cost nothing.
Changing it means reindexing everything. Facts below come from official pages
consulted on 2026-12-29; this system had measured none of them then.

## Options considered

- **Cloudflare `bge-m3`.** Chosen.
- **Qdrant Cloud Inference, `multilingual-e5-small`.** Rejected: the free cluster
  offers only an unspecified subset of the models.
- **FastEmbed, run locally, `paraphrase-multilingual-MiniLM`.** Rejected: whether it
  fits in Render's free 512 MB has not been measured.
- **Voyage `voyage-4-lite`.** Rejected: without a card, training on the content
  cannot be turned off, and the limits without one are unconfirmed.
- **`bge-small-en`.** Rejected: English only.

For the local adapter that `docs/ARCHITECTURE.md` Phase 9 also names:

- **Ollama.** Chosen: no Python dependency.
- **`sentence-transformers` or FlagEmbedding.** Rejected: they bring PyTorch.
- **FastEmbed.** Rejected: its Python model list does not include `bge-m3`.

For a text over the model's limit:

- **Truncate and log.** Chosen.
- **Let the provider refuse it.** Rejected: the entry would be retried for ever.
- **Cut the code block, or skip the chunk.** Rejected: the first breaks the corpus
  rule, the second indexes a document with a hole.

## Decision

The hosted `EmbeddingProvider` adapter calls `bge-m3` on Cloudflare Workers AI, on
the Free plan of ADR 0006. Vectors have 1,024 dimensions.

A second, local adapter runs the same model in Ollama, for development only.
`EMBEDDING_PROVIDER` picks one. The two are never mixed: each has its own index,
and there is no fallback from one to the other. Each adapter checks that it got one
vector of 1,024 values per text.

Both ask the model to truncate a text over its input limit, and log a warning for a
text over 20,000 characters (a guess). The stored text stays whole. Batches,
retries and settings are in `docs/proposals/phase-9-embeddings.md`, approved by
Carlos on 2026-12-29.

If answering moves to the fallback of ADR 0006, embeddings stay here, so nothing
is reindexed.

## Consequences

**Positive.** One provider and one free allowance serve both models, and Spanish
questions can be asked over English text.

**Negative: indexing competes with questions for the 10,000 neurons a day.**
Indexing 10 million tokens is estimated at about 10,750 neurons, a little more
than one day, so a full reindex can leave no allowance for answering.

**Negative: the stored vectors are tied to this model.** If Cloudflare withdraws
it or its free plan, the corpus has to be embedded again elsewhere.

**Negative: the vector of a huge code block describes only its beginning**, and
only the log says so.

**Negative: changing provider means indexing again**, and Ollama is installed and
started by hand.

**Verified by one real call** (GitHub Actions run 52719611147, 2026-12-30):
`POST /run/@cf/baai/bge-m3` with `{"text": [...], "truncate_inputs": true}`
answers `200` with one vector of 1,024 numbers per text in `result.data`, with
`cls` pooling and `success: true`.

**Measured by the evaluation of 2026-12-31** (ADR 0018), for the whole hybrid search:
the right pages were found for 42 of 45 questions, and for all 3 in Spanish, too few
to give a rate.

**Unverified:**

- A full batch of 32 texts: that call sent two. The consumer has since embedded 982
  passages in batches of up to 32, but how many each call held was not checked.
- The refusal of a spent allowance (`429`, code 3036, from Cloudflare's errors
  page). The adapter does not retry it.
- That `truncate_inputs` and Ollama's `truncate` shorten a long text as read.
- That the two runtimes give the same vectors.
