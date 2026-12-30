# Proposal: the Qdrant adapter

- **Status:** Approved by Carlos on 2026-12-29, with the recommended answer to every
  question. Recorded in ADR 0012. Built, and in use on a free cluster.
- **Date:** 2026-12-29
- **Scope:** `ARCHITECTURE.md` Phase 9: the adapter behind `VectorStore` on a free
  cluster (ADR 0008): index, filters, hybrid search. The port and the domain do not
  change.

## Shape and why this way

**Qdrant** is a database that finds the stored vectors closest to a question's
vector. Each stored item (a **point**) has an id, a vector and a **payload** (our
fields: text, ids, metadata). **Hybrid search** runs two searches, by meaning
(dense vector) and by exact words (**BM25**), and merges them, so that
`model_validate` is found even when meaning alone misses it.

In C# or Java terms the adapter is a repository implementation. The pattern for
merging is **Reciprocal Rank Fusion**: it combines positions in the two lists, not
their incomparable scores. The trade-off: better recall on identifiers, more
configuration to own, and a dependency on a recent Qdrant feature.

## Decisions

### 1. `qdrant-client`, synchronous (new dependency)

**Rejected: REST calls with `urllib`.** No dependency, but we would hand-write
filters, fusion and errors. **The cost:** it brings `grpcio`, `numpy`, `httpx` and
others; their memory use on Render is not measured.

### 2. One Qdrant collection for everything

A dense vector (1,024, cosine) per point. Keyword payload indexes on
`collection_id` (marked `is_tenant`) and `document_id`, and a text index on `text`,
created **before** any data. The consumer creates what is missing at start, and
fails if the existing vector size differs. The name includes the embedding provider,
for example `chunks-cloudflare-bge-m3`.

**Rejected: one Qdrant collection per document collection.** More overhead on a
small free node. **Rejected: creating it by hand.** A deleted free cluster could
not rebuild itself. **The cost:** separation depends on the filter being right.

### 3. BM25 on Qdrant's full-text index

A text index on `text` with scoring `bm25`, word tokenizer, lowercase, English
stemmer and stopwords. Available as of Qdrant 1.20.

**Rejected: sparse vectors with the `qdrant/bm25` model.** Qdrant's own page now
recommends the full-text index instead. **Rejected: BM25 computed by us with
FastEmbed** (another dependency). **Rejected: dense only.** Phase 9 asks for hybrid.
**The cost:** a young feature. The corpus is English, so a question in Spanish gets
little from BM25 beyond code names; the dense search carries it.

### 4. Search: two prefetches merged with RRF

Each prefetch takes 20 candidates (a guess), both filtered by the query's
`collection_id`; the merged top `limit` is returned. Default RRF, equal weights.
BM25 word statistics are computed per `collection_id` (the `idf` parameter).

**Rejected: DBSF** (merges normalised scores) **and weighted RRF.** Qdrant advises
plain RRF without an evaluation set; Phase 11 provides one. **The cost:** the score
is a rank score, so it cannot say "the corpus does not cover this": a non-empty
collection almost always returns something.

### 5. Filters: only the collection, for now

`Query` carries no library or version (Phase 8, accepted).

**Rejected: adding them now.** It changes the domain and the API before there is a
query endpoint. The metadata is already stored, so adding the filter later needs a
payload index, not reindexing. **The cost:** versions of a library can mix in one
answer.

### 6. How `store` and `contains` keep ADR 0005

A point id is a UUIDv5 of `(document_id, position)`. Every payload carries the
document's metadata, `content_hash` and `chunk_count`. `store` deletes all points of
the document, then upserts in batches of 64 with `wait=true`. `contains` is true
only if the number of points of that document equals `chunk_count`. A crash half
way leaves the count short, so the redelivery writes it again.

**Rejected: a marker point or a second collection** (one more thing to disagree).
**Rejected: trusting one large upsert to be all or nothing**, which Qdrant's pages
do not promise. **The cost:** two requests per `contains`, and a search during a
replacement can see part of a document.

### 7. No quantization, default HNSW

**HNSW** is the graph Qdrant searches; **quantization** shrinks vectors at some
loss of accuracy. **Rejected: tuning either now** (principle 10: measure first).
**The cost:** more memory used than necessary.

### 8. Keeping the free cluster awake

Each consumer run makes one cheap read, even with an empty stream.

**Rejected: letting it be suspended** and reactivating by hand in the console: the
demo breaks after a quiet week. **Rejected: a separate scheduled job.** **The
cost:** it relies on a read counting as use, which is **unverified**, and it keeps
a free resource alive on purpose. The scheduled job does not run
against production until the consumer publishes results (ADR 0011), so until then
nothing does this.

## Provider facts (official pages, consulted 2026-12-29)

- Free cluster: 1 node, 0.5 vCPU, 1 GB RAM, 4 GB disk; about 1 million vectors of
  768 dimensions. A payment card is required and is not charged.
- Suspended after 1 week unused; deleted after 4 weeks if not reactivated (console,
  CLI or Cloud API).
- Qdrant Cloud enables strict mode on new collections: filtering on a field without
  an index is refused.

**Unverified:**

- That a new free cluster runs Qdrant 1.20 or later. Check first; if not, use the
  sparse-vector route of decision 3.
- How many 1,024-dimension chunks with text fit (arithmetic from the figure above
  suggests several hundred thousand, far more than this corpus should need).
- How a suspended cluster looks to a client.
- Request size limits.

## Tests

Against a real `qdrant/qdrant` container, pinned to the cluster's version, with
`testcontainers` and the `integration` marker: `contains` before, after and after a
partial write; replacement with fewer chunks; no result from another collection; an
exact identifier found; setup run twice. **Rejected: the client's in-memory mode**
as the proof, since it is not the server. A local run without Docker then no longer
gives CI's coverage number. No test touches the cloud cluster.

## Order of work

An ADR for the index and hybrid search (principle 9); the adapter's setup, `store`
and `contains`; then `search`. Each under 400 lines. Creating the cluster and saving
`QDRANT_URL` and `QDRANT_API_KEY` is yours, before anything is deployed.

## Questions for Carlos

1. Add `qdrant-client`? **Recommended: yes.**
2. BM25 on the full-text index, merged with plain RRF? **Recommended: yes.**
3. No library or version filter yet? **Recommended: yes.**
4. A read on each consumer run to keep the cluster awake? **Recommended: yes.**

## Sources

- <https://qdrant.tech/documentation/cloud/create-cluster/>
- <https://qdrant.tech/documentation/cloud-pricing-payments/>
- <https://qdrant.tech/documentation/cloud/configure-cluster/>
- <https://qdrant.tech/documentation/search/text-search/full-text-search/>
- <https://qdrant.tech/documentation/manage-data/indexing/>
- <https://qdrant.tech/documentation/manage-data/multitenancy/>
- <https://qdrant.tech/documentation/search/hybrid-queries/>
- <https://qdrant.tech/documentation/inference/inference-bm25/>
