# devtools-rag-retrieval
Retrieval and answering service for a RAG system over developer documentation. Idempotent event consumer, hybrid search on Qdrant, and quantitative evaluation with Ragas.

**Status:** Phase 9 has started: the chunker, the content fetch, the stream
consumer, the Qdrant store and the Ollama embedding adapter exist. None of the
adapters is wired, and the consumer's command refuses to consume, so there is
nothing to run. The ingestion service and the event contract live in
`devtools-rag-ingestion` and `devtools-rag-contracts`.
