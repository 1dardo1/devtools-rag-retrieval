"""The vector store, against a real Qdrant server, and its connection's rules."""

import threading
import warnings
from collections.abc import Iterator, Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import uuid4, uuid5

import pytest
from qdrant_client import QdrantClient, models

from rag_retrieval.domain.entities import Chunk, IndexedDocument
from rag_retrieval.domain.errors import AnswerUnavailable, UnavailableReason
from rag_retrieval.domain.ports import VectorStore
from rag_retrieval.domain.values import (
    CollectionId,
    ContentHash,
    DocumentId,
    DocumentMetadata,
    Embedding,
    Query,
)
from rag_retrieval.infrastructure.qdrant_store import (
    QdrantVectorStore,
    VectorStoreError,
    connect_qdrant,
)

METADATA = DocumentMetadata("pydantic", "guide", "2.9", "https://example.org/a")


def embedding(x: float, y: float = 0.0) -> Embedding:
    return Embedding((x, y) + (0.0,) * 1022)


@pytest.fixture
def client(qdrant_url: str) -> Iterator[QdrantClient]:
    connection = connect_qdrant(qdrant_url, None)
    yield connection
    connection.close()


@pytest.fixture
def name(client: QdrantClient) -> Iterator[str]:
    collection = f"test-{uuid4()}"
    yield collection
    client.delete_collection(collection)


@pytest.fixture
def store(client: QdrantClient, name: str) -> QdrantVectorStore:
    held = QdrantVectorStore(client, name)
    held.ensure_collection()
    return held


def put(
    store: QdrantVectorStore,
    texts: Sequence[str],
    collection: CollectionId,
    vectors: Sequence[Embedding] | None = None,
    document_id: DocumentId | None = None,
    metadata: DocumentMetadata = METADATA,
) -> DocumentId:
    document_id = document_id or DocumentId(uuid4())
    chunks = [Chunk(document_id, at, text) for at, text in enumerate(texts)]
    document = IndexedDocument(
        document_id, collection, ContentHash("0" * 64), metadata, len(chunks)
    )
    store.store(document, chunks, vectors or [embedding(1.0)] * len(chunks))
    return document_id


def found(
    store: VectorStore, question: str, collection: CollectionId, limit: int = 10
) -> list[str]:
    hits = store.search(Query(question, collection), embedding(1.0), limit)
    return [hit.chunk.text for hit in hits]


def texts_held(client: QdrantClient, name: str) -> set[str]:
    points, _ = client.scroll(name, limit=1000)
    return {str(point.payload["text"]) for point in points if point.payload}


@pytest.mark.integration
def test_a_document_is_contained_once_it_is_stored(store: QdrantVectorStore) -> None:
    document_id = DocumentId(uuid4())
    assert not store.contains(document_id)

    put(store, ["a", "b"], CollectionId(uuid4()), document_id=document_id)

    assert store.contains(document_id)


@pytest.mark.integration
def test_a_partly_written_document_is_not_contained(
    store: QdrantVectorStore, client: QdrantClient, name: str
) -> None:
    document_id = put(store, ["a", "b", "c"], CollectionId(uuid4()))
    one = client.scroll(name, limit=1)[0][0].id

    client.delete(name, models.PointIdsList(points=[one]), wait=True)

    assert not store.contains(document_id)


@pytest.mark.integration
def test_storing_again_replaces_every_chunk(
    store: QdrantVectorStore, client: QdrantClient, name: str
) -> None:
    collection = CollectionId(uuid4())
    document_id = put(store, ["one", "two", "three"], collection)

    put(store, ["new"], collection, document_id=document_id)

    assert texts_held(client, name) == {"new"}
    assert store.contains(document_id)


@pytest.mark.integration
def test_more_chunks_than_one_upsert_holds_are_all_written(
    store: QdrantVectorStore, client: QdrantClient, name: str
) -> None:
    document_id = put(store, [f"chunk {n}" for n in range(150)], CollectionId(uuid4()))

    assert client.count(name).count == 150
    assert store.contains(document_id)


@pytest.mark.integration
@pytest.mark.parametrize(
    "metadata", [METADATA, DocumentMetadata("uv", "reference", None, None)]
)
@pytest.mark.integration
def test_a_point_carries_its_chunk_and_the_documents_metadata(
    store: QdrantVectorStore,
    client: QdrantClient,
    name: str,
    metadata: DocumentMetadata,
) -> None:
    collection = CollectionId(uuid4())
    document_id = put(store, ["text"], collection, metadata=metadata)

    [point] = client.scroll(name)[0]

    assert point.payload == {
        "document_id": str(document_id.value),
        "collection_id": str(collection.value),
        "position": 0,
        "text": "text",
        "source_library": metadata.source_library,
        "doc_type": metadata.doc_type,
        "library_version": metadata.library_version,
        "source_url": metadata.source_url,
        "content_hash": "0" * 64,
        "chunk_count": 1,
    }


@pytest.mark.integration
def test_nothing_of_another_collection_is_returned(store: QdrantVectorStore) -> None:
    mine, theirs = CollectionId(uuid4()), CollectionId(uuid4())
    put(store, ["mine about model_validate"], mine)
    put(store, ["theirs about model_validate"], theirs)

    assert found(store, "model_validate", mine) == ["mine about model_validate"]
    assert found(store, "model_validate", CollectionId(uuid4())) == []


@pytest.mark.integration
def test_an_exact_identifier_is_found_that_meaning_alone_misses(
    store: QdrantVectorStore,
) -> None:
    collection = CollectionId(uuid4())
    near = [f"prose number {n}" for n in range(30)]
    put(store, near, collection, [embedding(1.0, n / 100) for n in range(30)])
    # The farthest of all by meaning: outside the dense search's 20 candidates.
    put(store, ["call model_validate here"], collection, [embedding(-1.0)])

    assert "call model_validate here" in found(store, "model_validate", collection)
    assert "call model_validate here" not in found(store, "zzz", collection, 31)[:20]


@pytest.mark.integration
def test_the_best_match_on_both_counts_comes_first_and_the_limit_holds(
    store: QdrantVectorStore,
) -> None:
    collection = CollectionId(uuid4())
    put(
        store,
        ["validators", "serializers", "fields"],
        collection,
        [embedding(1.0), embedding(0.5, 0.5), embedding(0.0, 1.0)],
    )

    assert found(store, "validators", collection, 2) == ["validators", "serializers"]


@pytest.mark.integration
@pytest.mark.parametrize(
    "metadata", [METADATA, DocumentMetadata("uv", "reference", None, None)]
)
def test_a_hit_carries_its_chunk_metadata_and_score(
    store: QdrantVectorStore, metadata: DocumentMetadata
) -> None:
    collection = CollectionId(uuid4())
    document_id = put(store, ["text"], collection, metadata=metadata)

    [hit] = store.search(Query("text", collection), embedding(1.0), 5)

    assert hit.chunk == Chunk(document_id, 0, "text")
    assert hit.metadata == metadata
    assert hit.score > 0


@pytest.mark.integration
def test_vectors_and_chunks_that_do_not_match_delete_nothing(
    store: QdrantVectorStore, client: QdrantClient, name: str
) -> None:
    collection = CollectionId(uuid4())
    document_id = put(store, ["kept"], collection)

    with pytest.raises(ValueError, match="zip"):
        put(store, ["a", "b"], collection, [embedding(1.0)], document_id)

    assert texts_held(client, name) == {"kept"}


@pytest.mark.integration
def test_setup_creates_the_indexes_and_can_run_twice(
    store: QdrantVectorStore, client: QdrantClient, name: str
) -> None:
    store.ensure_collection()

    schema = client.get_collection(name).payload_schema
    assert set(schema) == {"collection_id", "document_id", "text"}
    params = schema["collection_id"].params
    assert isinstance(params, models.KeywordIndexParams)
    assert params.is_tenant


@pytest.mark.integration
def test_setup_creates_an_index_that_is_missing(
    store: QdrantVectorStore, client: QdrantClient, name: str
) -> None:
    client.delete_payload_index(name, "text", wait=True)

    store.ensure_collection()

    assert "text" in client.get_collection(name).payload_schema


@pytest.mark.integration
@pytest.mark.parametrize(
    "vectors",
    [
        {"dense": models.VectorParams(size=4, distance=models.Distance.COSINE)},
        models.VectorParams(size=1024, distance=models.Distance.COSINE),
    ],
    ids=["another size", "unnamed vector"],
)
@pytest.mark.integration
def test_setup_refuses_a_collection_with_other_vectors(
    client: QdrantClient,
    name: str,
    vectors: models.VectorParams | dict[str, models.VectorParams],
) -> None:
    client.create_collection(name, vectors_config=vectors)

    with pytest.raises(VectorStoreError):
        QdrantVectorStore(client, name).ensure_collection()


@pytest.mark.parametrize("url", ["hunter2", "file:///tmp", ""])
def test_a_url_that_is_not_http_is_refused(url: str) -> None:
    with pytest.raises(ValueError, match="http"):
        connect_qdrant(url, None)


@pytest.mark.parametrize(
    "url",
    [
        "http://qdrant.example:6333",
        "http://10.0.0.5:6333",
        "http://localhost.example:6333",
    ],
)
def test_an_api_key_is_not_sent_in_clear_to_another_machine(url: str) -> None:
    with pytest.raises(ValueError, match="https") as raised:
        connect_qdrant(url, "hunter2")

    assert "hunter2" not in str(raised.value)


@pytest.mark.parametrize(
    ("url", "api_key"),
    [
        ("https://qdrant.example:6333", "key"),
        ("http://localhost:6333", "key"),
        ("http://127.0.0.1:6333", "key"),
        ("http://[::1]:6333", "key"),
        ("http://qdrant.example:6333", None),
    ],
)
def test_an_api_key_travels_over_https_or_stays_on_this_machine(
    url: str, api_key: str | None
) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # The client warns about plain http.
        connect_qdrant(url, api_key).close()


@pytest.mark.parametrize("api_key", ["hunter2\nx", "hunter 2", "hunter2\u00e9", " "])
def test_an_api_key_that_cannot_be_a_header_is_refused_without_repeating_it(
    api_key: str,
) -> None:
    with pytest.raises(ValueError, match="API key") as raised:
        connect_qdrant("https://qdrant.example", api_key)

    assert "hunter" not in str(raised.value)


def test_blank_space_around_an_api_key_is_dropped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    given: list[object] = []
    monkeypatch.setattr(
        "rag_retrieval.infrastructure.qdrant_store.QdrantClient",
        lambda **kwargs: given.append(kwargs["api_key"]),
    )

    connect_qdrant("https://qdrant.example", " key\n")

    assert given == ["key"]


@pytest.mark.integration
def test_an_empty_index_finds_nothing(store: QdrantVectorStore) -> None:
    assert found(store, "text", CollectionId(uuid4())) == []


@pytest.mark.integration
def test_an_index_the_consumer_has_not_created_yet_finds_nothing(
    client: QdrantClient, name: str
) -> None:
    assert found(QdrantVectorStore(client, name), "text", CollectionId(uuid4())) == []
    assert not client.collection_exists(name)


class _NothingHere(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        self.send_error(404)

    def do_GET(self) -> None:
        self.send_error(404)

    def log_message(self, *args: object) -> None:
        pass


def test_a_404_that_is_not_about_a_missing_index_is_an_error() -> None:
    """A wrong URL must not look like an empty corpus."""
    with ThreadingHTTPServer(("127.0.0.1", 0), _NothingHere) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        client = connect_qdrant(f"http://127.0.0.1:{server.server_port}", None)
        store = QdrantVectorStore(client, "chunks")
        with pytest.raises(AnswerUnavailable) as raised:
            found(store, "text", CollectionId(uuid4()))
        client.close()
        server.shutdown()

    assert raised.value.reason is UnavailableReason.PROVIDER_ERROR


@pytest.mark.integration
def test_the_documents_of_a_collection_are_listed_once_each(
    store: QdrantVectorStore,
    client: QdrantClient,
    name: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("rag_retrieval.infrastructure.qdrant_store._SCROLL_SIZE", 2)
    mine, other = CollectionId(uuid4()), CollectionId(uuid4())
    cut_short = put(store, ["a", "b", "c", "lost"], mine)
    client.delete(name, [str(uuid5(cut_short.value, "3"))], wait=True)
    put(store, ["d"], mine)
    put(store, ["e"], other)

    documents = store.documents(mine)

    assert sorted(document.chunk_count for document in documents) == [1, 3]
    assert {document.collection_id for document in documents} == {mine}
    assert {document.metadata for document in documents} == {METADATA}


@pytest.mark.integration
def test_an_index_that_does_not_exist_holds_no_documents(client: QdrantClient) -> None:
    store = QdrantVectorStore(client, f"missing-{uuid4()}")

    assert store.documents(CollectionId(uuid4())) == []


def test_a_cluster_that_is_away_cannot_list_its_documents() -> None:
    store = QdrantVectorStore(connect_qdrant("http://127.0.0.1:1", None), "any")

    with pytest.raises(AnswerUnavailable) as failed:
        store.documents(CollectionId(uuid4()))

    assert failed.value.reason is UnavailableReason.TEMPORARILY_UNAVAILABLE
