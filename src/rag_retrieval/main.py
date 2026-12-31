"""The query API's command: `python -m rag_retrieval.main [--host H] [--port P]`.

The composition root. It wires the embeddings `EMBEDDING_PROVIDER` names, Qdrant
and Cloudflare's model into `AnswerQuery` and serves it.

Exit status: 0 the server stopped, 2 bad configuration.
"""

import argparse
import logging
import sys
from collections.abc import Callable, Sequence

import uvicorn
from fastapi import FastAPI
from pydantic import ValidationError

from rag_retrieval.api.app import create_app
from rag_retrieval.api.uploads import Uploads
from rag_retrieval.application.answer_query import AnswerQuery
from rag_retrieval.application.describe_corpus import DescribeCorpus
from rag_retrieval.application.upload_document import UploadDocument
from rag_retrieval.config import (
    CloudflareSettings,
    OllamaSettings,
    QdrantSettings,
    QuerySettings,
)
from rag_retrieval.domain.ports import EmbeddingProvider, LLMClient
from rag_retrieval.domain.values import CollectionId
from rag_retrieval.infrastructure.cloudflare_embeddings import CloudflareEmbeddings
from rag_retrieval.infrastructure.cloudflare_llm import CloudflareLLM
from rag_retrieval.infrastructure.markdown_chunker import MarkdownChunker
from rag_retrieval.infrastructure.memory_store import MemoryVectorStore
from rag_retrieval.infrastructure.ollama_embeddings import OllamaEmbeddings
from rag_retrieval.infrastructure.qdrant_store import (
    QdrantVectorStore,
    connect_qdrant,
    index_name,
)
from rag_retrieval.infrastructure.question_rewriter import (
    REWRITE_SECONDS,
    ModelQuestionRewriter,
)
from rag_retrieval.infrastructure.uploaded_file import UploadedFileReader
from rag_retrieval.observability import configure

# How many passages a question is answered from. A guess.
_PASSAGES = 5
# Open connections and requests at once, far above real use (ADR 0014).
_LIMIT_CONCURRENCY = 100

_log = logging.getLogger("rag_retrieval.main")


def main(
    argv: Sequence[str] | None = None,
    serve: Callable[..., None] | None = None,
) -> int:
    """Serve the query API and return the process's exit status."""
    parser = argparse.ArgumentParser(prog="python -m rag_retrieval.main")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    arguments = parser.parse_args(argv)
    configure()
    try:
        app = _build()
    except ValidationError as error:
        # The names only: the error's text repeats the values.
        names = [str(item["loc"][0]).upper() for item in error.errors()]
        _log.error("missing or invalid settings", extra={"settings": names})
        return 2
    except ValueError:
        _log.error("a URL, account id or key in the settings is not usable")
        return 2
    # `log_config=None` leaves uvicorn's records to our JSON handler. No access
    # log: it holds the client's address.
    (serve or uvicorn.run)(
        app,
        host=arguments.host,
        port=arguments.port,
        log_config=None,
        access_log=False,
        limit_concurrency=_LIMIT_CONCURRENCY,
    )
    return 0


def _build() -> FastAPI:
    """Wire the adapters."""
    query = QuerySettings()  # type: ignore[call-arg]
    cloudflare = CloudflareSettings()  # type: ignore[call-arg]
    account = cloudflare.cloudflare_account_id
    token = cloudflare.cloudflare_api_token.get_secret_value()
    embeddings: EmbeddingProvider
    if query.embedding_provider == "cloudflare":
        embeddings = CloudflareEmbeddings(account, token)
    else:
        embeddings = OllamaEmbeddings(OllamaSettings().ollama_url)  # type: ignore[call-arg]
    llm = CloudflareLLM(account, token)
    api_key = query.query_api_key
    if api_key is None:
        _log.warning("QUERY_API_KEY is not set: anyone can ask")
    qdrant = QdrantSettings()  # type: ignore[call-arg]
    key = qdrant.qdrant_api_key
    client = connect_qdrant(
        qdrant.qdrant_url, None if key is None else key.get_secret_value()
    )
    # One index per embedding provider (ADR 0012).
    store = QdrantVectorStore(client, index_name(query.embedding_provider))
    rewriter = None
    if query.rewrite_questions:
        quick = CloudflareLLM(account, token, timeout=REWRITE_SECONDS, retries=False)
        rewriter = ModelQuestionRewriter(quick.complete)
    answer_query = AnswerQuery(embeddings, store, llm, _PASSAGES, rewriter=rewriter)
    guest_key = query.query_guest_key
    return create_app(
        answer_query,
        CollectionId(query.query_collection_id),
        api_key=None if api_key is None else api_key.get_secret_value(),
        guest_key=None if guest_key is None else guest_key.get_secret_value(),
        describe_corpus=DescribeCorpus(store),
        # Without a key anyone could spend the allowance on documents (ADR 0017).
        uploads=None if api_key is None else _uploads(embeddings, llm),
        probe_allowance=lambda: embeddings.embed_question("ping"),
    )


def _uploads(embeddings: EmbeddingProvider, llm: LLMClient) -> Uploads:
    """Wire what answers about uploaded documents, apart from the corpus."""
    held = MemoryVectorStore()
    return Uploads(
        UploadDocument(UploadedFileReader(), MarkdownChunker(), embeddings, held),
        AnswerQuery(embeddings, held, llm, _PASSAGES),
        held,
    )


if __name__ == "__main__":
    sys.exit(main())
