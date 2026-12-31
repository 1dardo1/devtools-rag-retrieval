# 12. One Qdrant collection, searched by meaning and by BM25 merged with RRF

- **Status:** Accepted
- **Last revised:** 2026-12-31

## Context

ADR 0008 chooses the cluster and leaves the index open. `docs/ARCHITECTURE.md`
Phase 9 asks for hybrid search, and ADR 0005 asks the store to say whether a
document is indexed with every chunk written. Carlos approved
`docs/proposals/phase-9-vector-store.md` on 2026-12-29, which has the detail.
Provider facts come from Qdrant's pages consulted that day.

## Options considered

- **Client.** `qdrant-client`, synchronous (ADR 0003). Rejected: REST calls with
  `urllib`, which means writing filters, fusion and errors by hand.
- **Layout.** One Qdrant collection for everything. Rejected: one per document
  collection (more overhead on a small node), and creating it by hand (a deleted
  free cluster could not rebuild itself).
- **Keywords.** BM25 on the full-text index. Rejected: sparse vectors with
  `qdrant/bm25`, BM25 computed by us with FastEmbed, and dense search only.
- **Merging.** Reciprocal Rank Fusion with equal weights. Rejected: DBSF and
  weighted RRF, which need an evaluation set to tune.
- **Filters.** Only the collection. Rejected: library and version filters, which
  change the domain before there is a query endpoint.
- **Completeness.** Count the document's points. Rejected: a marker point or a
  second collection, and trusting one large upsert to be all or nothing.
- **Tuning.** None: default HNSW, no quantization. Rejected until measured
  (principle 10).
- **Keeping the cluster.** A read on each consumer run. Rejected: reactivating it
  by hand, and a separate scheduled job.

## Decision

- One collection, named with the embedding provider (`chunks-cloudflare-bge-m3`),
  with a dense vector of 1,024 values, cosine.
- Keyword indexes on `collection_id` (`is_tenant`) and `document_id`, and a text
  index on `text` scored with BM25 (word tokenizer, lowercase, English stemmer and
  stopwords), created before any data. The consumer creates what is missing at
  start and fails if the vector size differs.
- A point id is a UUIDv5 of `(document_id, position)`. Every payload carries the
  metadata, `content_hash` and `chunk_count`. `store` deletes the document's
  points and upserts in batches of 64 with `wait=true`. `contains` is true only if
  their number equals `chunk_count`.
- A search prefetches 20 candidates by meaning and 20 by BM25 (a guess), both
  filtered by `collection_id`, with BM25 statistics computed per collection, and
  returns the first `limit` after RRF.
- Each consumer run makes one cheap read.
- The query API creates nothing. A search of a collection that does not exist yet
  finds nothing, so the answer is that the corpus does not cover the question, and
  a warning is logged. **Rejected: the API creating it**, which would make its
  start depend on the cluster and give the read path a write.

## Consequences

**Positive.** Exact identifiers are found, a crash half way through a write is
repaired by the redelivery, and an empty cluster rebuilds its own schema.

**Negative: `qdrant-client` brings `grpcio`, `numpy`, `httpx` and more**, whose
memory use on Render is not measured.

**Negative: documents' collections are separated only by a filter.**

**Negative: BM25 on the full-text index is a young feature** (Qdrant 1.20), and
gives little to a question in Spanish beyond code names.

**Negative: the score is a rank score**, so it cannot say that the corpus does not
cover a question.

**Negative: versions of a library can mix in one answer**, `contains` costs two
requests, and a search during a replacement can see part of a document.

**Verified:** the free cluster accepts the BM25 index and its queries, and the corpus
fits, 982 passages.

**Unverified:** how a suspended cluster looks to a client; request size limits; and
that a read counts as use.
