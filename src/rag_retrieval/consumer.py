"""The consumer's command: `python -m rag_retrieval.consumer [--once]`.

The composition root. It wires Redis, the content fetch and the chunker. No
adapter for `EmbeddingProvider`, `VectorStore` or `IndexingReporter` is wired,
so whoever calls `main` supplies them, and run as a command it refuses to
consume.

Exit status: 0 the stream was drained, 1 Redis failed or `--once` left an entry
pending, so that a scheduled run shows as failed, 2 bad configuration.
"""

import argparse
import logging
import sys
from collections.abc import Sequence

from pydantic import ValidationError
from redis.exceptions import RedisError

from rag_retrieval.application.index_document import IndexDocument
from rag_retrieval.config import Settings
from rag_retrieval.domain.ports import (
    EmbeddingProvider,
    IndexingReporter,
    VectorStore,
)
from rag_retrieval.infrastructure.ingestion_content import HttpDocumentContentSource
from rag_retrieval.infrastructure.markdown_chunker import MarkdownChunker
from rag_retrieval.infrastructure.stream_consumer import StreamConsumer, connect
from rag_retrieval.observability import configure

_log = logging.getLogger("rag_retrieval.consumer")


def main(
    argv: Sequence[str] | None = None,
    ports: tuple[EmbeddingProvider, VectorStore, IndexingReporter] | None = None,
) -> int:
    """Run the consumer and return the process's exit status."""
    parser = argparse.ArgumentParser(prog="python -m rag_retrieval.consumer")
    parser.add_argument("--once", action="store_true", help="drain the stream and exit")
    once: bool = parser.parse_args(argv).once
    configure()
    try:
        settings = Settings()  # type: ignore[call-arg]
    except ValidationError as error:
        # The names only: the error's text repeats the values.
        names = [str(item["loc"][0]).upper() for item in error.errors()]
        _log.error("missing or invalid settings", extra={"settings": names})
        return 2
    if ports is None:
        _log.error("no embedding provider or vector store is wired yet")
        return 2
    embeddings, store, reporter = ports
    try:
        content = HttpDocumentContentSource(settings.ingestion_base_url)
        client = connect(settings.redis_url.get_secret_value())
    except ValueError:
        _log.error("REDIS_URL or INGESTION_BASE_URL is not a usable URL")
        return 2
    index = IndexDocument(content, MarkdownChunker(), embeddings, store)
    with client:
        consumer = StreamConsumer(client, index, reporter)
        if not once:
            consumer.run_forever()
            return 0
        try:
            left_pending = consumer.run_once()
        except RedisError as error:
            _log.error("redis failed", extra={"error": type(error).__name__})
            return 1
    return 1 if left_pending else 0


if __name__ == "__main__":
    sys.exit(main())
