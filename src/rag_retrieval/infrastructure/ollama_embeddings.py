"""`bge-m3` in a local Ollama, for development only (ADR 0007)."""

import time
from collections.abc import Callable

from rag_retrieval.infrastructure.http_embeddings import (
    TIMEOUT_SECONDS,
    HttpEmbeddings,
)


class OllamaEmbeddings(HttpEmbeddings):
    """An `EmbeddingProvider` over Ollama's `/api/embed`."""

    def __init__(
        self,
        base_url: str,
        timeout: float = TIMEOUT_SECONDS,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Take where Ollama listens."""
        super().__init__(base_url.rstrip("/") + "/api/embed", {}, timeout, sleep)

    def _request_body(self, texts: list[str]) -> dict[str, object]:
        return {"model": "bge-m3", "input": texts, "truncate": True}

    def _vectors(self, answer: dict[str, object]) -> object:
        return answer.get("embeddings")
