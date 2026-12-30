# Proposal: the Phase 8 domain, ports and use cases

- **Status:** Accepted by Carlos on 2026-12-29, with its recommendations:
  synchronous ports and use cases, one collection per question, and no library or
  version filter in `Query` yet. Built, and recorded in ADRs 0003 to 0005. The ports
  have grown since: `domain/ports.py` is the current list.
- **Date:** 2026-12-29
- **Scope:** `ARCHITECTURE.md` Phase 8: the entities `Chunk`, `IndexedDocument` and
  `Query`, the ports, and the use cases `IndexDocument` and `AnswerQuery`, tested
  with in-memory doubles. **Done when** `AnswerQuery` runs end to end against fakes.
- **Not in scope:** any adapter, model, vector store, LLM provider or chunking
  algorithm (Phase 9), and the result events (a contracts ADR, later).

## What is being built, and why this way

The Phase 8 domain types, five ports and two use cases, with their tests. The use cases say what the service does. The ports say what it needs from outside,
in its own words. Writing both against fakes settles the shape while changing it is
free, and before choosing anything that costs money or memory.

**The pattern** is hexagonal architecture (ports and adapters) with dependency
inversion. In C# or Java terms: each `Protocol` is an interface, each use case is an
application service that receives its interfaces through the constructor, and each
fake is a hand-written test implementation.

**The trade-off:** more types and interfaces before anything useful runs. It makes
swapping the model or the vector store a change to one adapter. It makes hard
whatever a port did not foresee, such as streaming or filtering, because the
signature, its fake and its callers then change together.

## Files

All new unless marked:

- `src/rag_retrieval/domain/`: `__init__.py`, `values.py`, `entities.py`,
  `ports.py`.
- `src/rag_retrieval/application/`: `__init__.py`, `index_document.py`,
  `answer_query.py`.
- `tests/unit/domain/` and `tests/unit/application/` (fakes and tests).
- Modified: `pyproject.toml`, only if a fake or constructor trips `ARG001`,
  `ARG002` or `D107` (retrieval ADR 0002 leaves those exemptions to the pull
  request that first needs them); `CLAUDE.md`, "Current phase".
- New: `docs/adr/` records for the decisions below that are expensive to reverse.

No dependency is added.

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

`library_version` and `source_url` are optional. The domain defines its own types
and does not import `rag_contracts` (decision 6). `doc_type` is a string, never a
closed enum, as contracts ADR 0007 requires, and `source_url` is text that may not
be a usable URL. `ARCHITECTURE.md` lists `Query` among the entities; it is a value
object here because nothing gives it an identity.

A chunk is identified by `(document_id, position)`, so indexing the same document
again does not duplicate it.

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

The port docstrings state the rules a signature cannot:

- `split` never splits a fenced code block, and returns nothing for blank text.
- `embed_passages` returns one embedding per text, in the same order.
- `store` replaces every chunk already held for that document, so a retry after a
  partial write leaves no leftover chunks.
- `contains` is true only after every chunk is written. How an adapter guarantees
  that is a Phase 9 decision.
- `search` returns only chunks of the query's collection, best first.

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

Publishing the result event (contracts ADR 0011) and acknowledging the entry
belong to the Phase 9 consumer, in that order. `ALREADY_INDEXED` is a success and
is reported like `INDEXED`: a crash between `store` and the report leads there on
redelivery, and skipping it would leave the document `pending` for ever.

**`AnswerQuery`**: embed the question, `search`, and ask the LLM. The number of
chunks to ask for is passed to its constructor; the value is Phase 9's. **If the
search returns nothing, the LLM is not called** and the answer says that the corpus
does not cover it. This catches only an empty result. A vector search usually
returns the nearest chunks however far they are, so a score threshold is left to
Phases 9 and 11.

## Decisions to approve

Approving this proposal also approves creating the `domain/` layer and the port
signatures above (`COLLABORATION.md` section 4).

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

### 6. The domain defines its own types

**Rejected: using `rag_contracts.events.DocumentIngested` and its metadata model in
the domain.** It saves a translation, but makes the domain import Pydantic and a
wire schema (principle 2), so a change on the wire would reach the use cases.
These are internal types, not a second definition of the event.

### 7. Permanent failures are outcomes, temporary ones are exceptions

This adopts for the use case what ADR 0010 only recommends to Phase 9: a missing
document and a hash mismatch are not retried. A timeout, a `5xx` or a store that is
down raises, so the entry is not acknowledged and is delivered again. Backoff, and
what stops an entry that always fails from being retried for ever, are Phase 9's.

**Rejected: an exception for every failure.** The consumer would have to know which
exception classes are permanent, and forgetting one means an endless retry.

### 8. Documents are read as UTF-8 text

Ingestion stores no encoding or media type (ADR 0010), so the service must assume
one. Anything else is `NOT_TEXT`, a permanent failure.

**Rejected: guessing the encoding.** It needs a dependency or a heuristic, and a
wrong guess indexes garbage without any error.

## Tests

In-memory fakes for the five ports. Every outcome of `IndexDocument`; a second run
of the same document fetches nothing; `AnswerQuery` end to end; no LLM call when
nothing is retrieved; a guard that `domain/` imports only the standard library and
`rag_retrieval.domain`. The chunker's code block rule is tested in Phase 9, against
the real adapter.

## Order of work, once approved

The ADRs first, then three pull requests, each under 400 lines: the domain types,
then the ports with `IndexDocument`, then `AnswerQuery`.

## Questions, answered on 2026-12-29

1. **Synchronous ports**, knowing that streaming answers would be harder later
   (retrieval ADR 0003).
2. **One collection per question.**
3. **No `source_library` or `library_version` filter in `Query` yet.** It waits for
   the Phase 9 Qdrant proposal.
