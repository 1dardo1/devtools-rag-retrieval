# Proposal: the Phase 8 domain, ports and use cases

- **Status:** Proposed. Nothing is approved and nothing here is code.
- **Date:** 2026-12-29
- **Scope:** `ARCHITECTURE.md` Phase 8: the entities `Chunk`, `IndexedDocument` and
  `Query`, the ports, and the use cases `IndexDocument` and `AnswerQuery`, tested
  with in-memory doubles. **Done when** `AnswerQuery` runs end to end against fakes.
- **Not in scope:** any adapter, model, vector store, LLM provider or chunking
  algorithm (Phase 9), and the result events (a contracts ADR, later).

## Why this comes first

The use cases say what the service does. The ports say what it needs from outside,
in its own words. Writing both against fakes settles the shape while changing it is
free, and before choosing anything that costs money or memory.

**The pattern** is hexagonal architecture (ports and adapters) with dependency
inversion. In C# or Java terms: each `Protocol` is an interface, each use case is an
application service that receives its interfaces through the constructor, and each
fake is a hand-written test implementation.

## Domain

| Type | Kind | Holds |
|---|---|---|
| `DocumentId`, `CollectionId` | value objects | a UUID |
| `ContentHash` | value object | 64 lowercase hex digits |
| `DocumentMetadata` | value object | `source_library`, `doc_type`, `library_version`, `source_url` |
| `Chunk` | entity | `document_id`, `position` (from 0), `text` |
| `IndexedDocument` | entity | the ids, the hash, the metadata, the chunk count |
| `Query` | value object | the question and the collection, both required |
| `RetrievedChunk` | value object | a `Chunk`, its document's metadata, a score |
| `Answer` | value object | the text and the chunks it was grounded on |
| `Embedding` | value object | a non-empty tuple of floats |

The domain defines its own types and does not import `rag_contracts`: the Phase 9
consumer translates `DocumentIngested` into the command below. `doc_type` is a
string, never a closed enum, as contracts ADR 0007 requires.

A chunk is identified by `(document_id, position)`, so indexing the same document
again overwrites instead of duplicating.

## Ports

```python
class DocumentContentSource(Protocol):
    def fetch(self, document_id: DocumentId) -> bytes | None: ...


class Chunker(Protocol):
    def split(self, text: str) -> Sequence[str]: ...


class EmbeddingProvider(Protocol):
    def embed_passages(self, texts: Sequence[str]) -> Sequence[Embedding]: ...
    def embed_question(self, question: str) -> Embedding: ...


class VectorStore(Protocol):
    def contains(self, document_id: DocumentId) -> bool: ...
    def store(
        self,
        document: IndexedDocument,
        chunks: Sequence[Chunk],
        embeddings: Sequence[Embedding],
    ) -> None: ...
    def search(
        self, query: Query, embedding: Embedding, limit: int
    ) -> Sequence[RetrievedChunk]: ...


class LLMClient(Protocol):
    def answer(self, question: str, passages: Sequence[RetrievedChunk]) -> str: ...
```

`DocumentContentSource` is not in the roadmap's list of four. It is needed because
the content is fetched over HTTP (contracts ADR 0010). `embed_question` is separate
because some embedding models treat questions and passages differently. `search`
receives the whole `Query` so that a hybrid search can use the words as well as the
vector.

## Use cases

**`IndexDocument`**, given the ids, the hash and the metadata:

1. If `contains(document_id)`, return `ALREADY_INDEXED`. Nothing is fetched.
2. Fetch the bytes. None: return `CONTENT_NOT_FOUND`.
3. SHA-256 of the bytes differs from the hash: return `HASH_MISMATCH`.
4. Decode as UTF-8. Failure: return `NOT_TEXT`.
5. Split. No chunks: return `EMPTY`.
6. Embed, then `store`. Return `INDEXED`.

Permanent failures are returned as outcomes, so the consumer can acknowledge and
report them. Temporary failures (a timeout, a `5xx`, a store that is down) are
exceptions, so the entry is not acknowledged and is delivered again.

`contains` must be true only after every chunk is written. How an adapter
guarantees that is a Phase 9 decision, and the port's docstring states the rule.

**`AnswerQuery`**: embed the question, `search`, and ask the LLM. **If the search
returns nothing, the LLM is not called** and the answer says that the corpus does
not cover it. This costs nothing and cannot invent.

## Decisions to approve

### 1. Ports and use cases are synchronous (recommended)

The same as ingestion (its ADR 0007). The consumer processes one event at a time,
and FastAPI runs a `def` endpoint in a threadpool.

**Rejected: `async def`.** It serves many slow LLM calls with fewer threads and
makes token streaming natural. It also spreads to every port, fake and test, for a
load nobody has measured. **This is the decision most expensive to revisit**, so if
streaming answers matter to you, say so now.

### 2. No `Clock` port yet

Nothing in Phase 8 reads the time.

**Rejected: adding it for an `indexed_at` field.** No rule reads it. A port with no
caller is a guess.

### 3. `DocumentContentSource` as its own port

**Rejected: passing the bytes into `IndexDocument`.** The check in step 1 would
happen after the download, or move into the consumer, where no domain test holds it.

### 4. Indexed state lives behind `VectorStore`

**Rejected: a separate `IndexedDocumentRepository`.** This service has no relational
store, and a second one could disagree with the index after a crash.

### 5. The LLM port takes a question and passages, not a prompt

**Rejected: `complete(prompt: str)`.** It is more general and puts prompt wording in
the use case. The cost of the choice: comparing prompts in Phase 11 means varying
the adapter.

## Tests

In-memory fakes for the five ports. Every outcome of `IndexDocument`; a second run
of the same document fetches nothing; `AnswerQuery` end to end; no LLM call when
nothing is retrieved; a guard that `domain/` imports only the standard library.

## Order of work, once approved

Three pull requests, each under 400 lines: the domain types, then the ports with
`IndexDocument`, then `AnswerQuery`.

## Questions

1. Synchronous ports, knowing that streaming answers would be harder later?
2. Is one collection per question right, or should a question search all of them?
3. Should filtering by `source_library` and `library_version` be in `Query` now, or
   wait for the Phase 9 Qdrant proposal? The proposal leaves it out.
