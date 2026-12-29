# devtools-rag-retrieval
Retrieval and answering service for a RAG system over developer documentation. Idempotent event consumer, hybrid search on Qdrant, and quantitative evaluation with Ragas.

**Status:** Phase 9 has started. The indexing adapters and the query API exist,
nothing is deployed, and the consumer's command still refuses to consume. The
ingestion service and the event contract live in `devtools-rag-ingestion` and
`devtools-rag-contracts`.

## The query API

```
POST /query   {"question": "How do I write a field validator?"}
200           {"answer": "... [1]", "sources": [{"number": 1, "document_id": "...",
               "source_library": "pydantic", "library_version": "2.9",
               "doc_type": "guide", "source_url": "https://..."}]}
GET  /health  200, calls no provider
```

`answer` is plain text. An error is `{"code": "...", "detail": "..."}`:

| Status | Code | Meaning |
|---|---|---|
| 408 | `request_timeout` | The body did not arrive within 10 seconds |
| 413 | `request_too_large` | The body is over 4 KB |
| 422 | `invalid_request` | Not a question of 1 to 500 characters |
| 429 | `too_many_questions` | 5 a minute or 100 a day; see `Retry-After` |
| 500 | `internal_error` | A defect |
| 502 | `provider_error` | A provider could not do its part |
| 503 | `allowance_spent` | The free allowance is spent until 00:00 UTC |
| 503 | `temporarily_unavailable` | A provider is unreachable or busy |
| 503 | `busy` | 2 questions are already being answered |

Past about 100 open connections the server answers a plain-text `503`. The limits
are for the whole service and held in memory (ADR 0014).

### Running it

It needs a Qdrant and an Ollama with the `bge-m3` model, and a Cloudflare account
for the answers. **No call to Cloudflare has been made yet**, and the hosted
embeddings are not built, so only `EMBEDDING_PROVIDER=ollama` works.

| Variable | What it is |
|---|---|
| `QUERY_COLLECTION_ID` | The one collection questions are asked of |
| `EMBEDDING_PROVIDER` | `ollama` |
| `OLLAMA_URL` | Where Ollama listens |
| `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN` | For the model |
| `QDRANT_URL`, `QDRANT_API_KEY` | The key only for a cluster |

```
uv sync --locked
uv run python -m rag_retrieval.main --port 8000
```
