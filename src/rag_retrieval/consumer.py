"""The consumer's command: `python -m rag_retrieval.consumer [--once]`.

`--once --retry-waiting` also tries the entries waiting for their next day.

The composition root. It wires Redis, the content fetch, the chunker,
Cloudflare's embeddings, the Qdrant index of that provider and the publisher of
the results.

Exit status: 0 the stream was drained, 1 Redis or the vector store failed or
an entry failed with `--once`, so that a scheduled run shows as failed, 2 bad
configuration. An entry that waits for its next day fails nothing (ADR 0010).
"""

import argparse
import logging
import sys
from collections.abc import Sequence

from pydantic import ValidationError
from pydantic_settings import BaseSettings
from redis.exceptions import RedisError

from rag_retrieval.application.index_document import IndexDocument
from rag_retrieval.config import CloudflareSettings, QdrantSettings, Settings
from rag_retrieval.domain.ports import (
    EmbeddingProvider,
    IndexingReporter,
    VectorStore,
)
from rag_retrieval.infrastructure.cloudflare_embeddings import CloudflareEmbeddings
from rag_retrieval.infrastructure.ingestion_content import HttpDocumentContentSource
from rag_retrieval.infrastructure.markdown_chunker import MarkdownChunker
from rag_retrieval.infrastructure.qdrant_store import (
    QdrantVectorStore,
    connect_qdrant,
    index_name,
)
from rag_retrieval.infrastructure.stream_consumer import StreamConsumer, connect
from rag_retrieval.infrastructure.stream_reporter import RedisIndexingReporter
from rag_retrieval.observability import configure

_log = logging.getLogger("rag_retrieval.consumer")


def _model_adapters() -> tuple[EmbeddingProvider, VectorStore]:
    """Cloudflare's embeddings and their index, created if it is missing.

    Reading the index on every run is what keeps a free cluster in use (ADR 0012).
    """
    cloudflare = CloudflareSettings()  # type: ignore[call-arg]
    qdrant = QdrantSettings()  # type: ignore[call-arg]
    embeddings = CloudflareEmbeddings(
        cloudflare.cloudflare_account_id,
        cloudflare.cloudflare_api_token.get_secret_value(),
    )
    key = qdrant.qdrant_api_key
    store = QdrantVectorStore(
        connect_qdrant(
            qdrant.qdrant_url, None if key is None else key.get_secret_value()
        ),
        index_name("cloudflare"),
    )
    store.ensure_collection()
    return embeddings, store


def _missing(needed: Sequence[type[BaseSettings]]) -> list[str]:
    """Name every setting that is missing or invalid, never its value."""
    names: list[str] = []
    for settings in needed:
        try:
            settings()
        except ValidationError as error:
            # The names only: the error's text repeats the values.
            names += [str(item["loc"][0]).upper() for item in error.errors()]
    return names


def main(
    argv: Sequence[str] | None = None,
    ports: tuple[EmbeddingProvider, VectorStore, IndexingReporter] | None = None,
) -> int:
    """Run the consumer and return the process's exit status."""
    parser = argparse.ArgumentParser(prog="python -m rag_retrieval.consumer")
    parser.add_argument("--once", action="store_true", help="drain the stream and exit")
    parser.add_argument(
        "--retry-waiting",
        action="store_true",
        help="with --once, also try the entries waiting for their next day",
    )
    arguments = parser.parse_args(argv)
    once: bool = arguments.once
    retry_waiting: bool = arguments.retry_waiting
    if retry_waiting and not once:
        parser.error("--retry-waiting needs --once")
    configure()
    needed: list[type[BaseSettings]] = [Settings]
    if ports is None:
        needed += [CloudflareSettings, QdrantSettings]
    if names := _missing(needed):
        _log.error("missing or invalid settings", extra={"settings": names})
        return 2
    try:
        settings = Settings()  # type: ignore[call-arg]
        content = HttpDocumentContentSource(settings.ingestion_base_url)
        client = connect(settings.redis_url.get_secret_value())
        if ports is None:
            embeddings, store = _model_adapters()
            ports = embeddings, store, RedisIndexingReporter(client)
    except ValueError:
        _log.error("a URL, account id or key in the settings is not usable")
        return 2
    except Exception as error:
        # The vector store's: only the class, its text can carry the URL.
        _log.error("vector store failed", extra={"error": type(error).__name__})
        return 1
    embeddings, store, reporter = ports
    index = IndexDocument(content, MarkdownChunker(), embeddings, store)
    with client:
        consumer = StreamConsumer(client, index, reporter)
        if not once:
            consumer.run_forever()
            return 0
        try:
            failed = consumer.run_once(retry_waiting=retry_waiting)
        except RedisError as error:
            _log.error("redis failed", extra={"error": type(error).__name__})
            return 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
