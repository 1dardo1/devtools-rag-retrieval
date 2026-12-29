# devtools-rag-retrieval
Retrieval and answering service for a RAG system over developer documentation. Idempotent event consumer, hybrid search on Qdrant, and quantitative evaluation with Ragas.

**Status:** Phase 9 has started: the chunker, the content fetch, the stream
consumer and the writing half of the Qdrant store exist. There is no search and no
embedding adapter yet, and the consumer's command refuses to consume, so there is
nothing to run. The ingestion service and the event contract live in
`devtools-rag-ingestion` and `devtools-rag-contracts`.
