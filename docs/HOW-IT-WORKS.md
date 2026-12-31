# How it works

For a reader new to RAG. It follows three things through the service: a page being
indexed, a question being asked, and a file somebody uploads. Each step says what
happens and why; the links lead to the full reasons.

## The idea

A language model answers from what it learned in training. It does not know which
version of a library you use, and it can invent an answer that sounds right.
**Retrieval-augmented generation** (RAG) changes the question put to it: first find
the few pieces of documentation that deal with the question, then ask the model to
answer from those alone and to say which ones it used.

Finding them is the hard part. Four words help:

- A **passage** (or chunk) is a piece of a page, small enough to be about one thing.
- An **embedding** is a list of 1,024 numbers that stands for the meaning of a text.
  Two texts about the same thing get similar numbers, even in different languages.
- A **vector store** holds embeddings and finds those closest to a given one. Here it
  is Qdrant.
- The **corpus** is the set of pages indexed.

## When a page is indexed

The ingestion service stores a page and announces it on a Redis stream, a list of
messages that keeps each one until it is trimmed. The **consumer** reads that stream.

```mermaid
sequenceDiagram
    participant S as Redis stream
    participant C as Consumer
    participant I as Ingestion
    participant E as Embedding model
    participant Q as Qdrant
    S->>C: DocumentIngested
    C->>Q: Is it indexed already?
    C->>I: Fetch the content
    I-->>C: Bytes
    Note over C: Check the hash, cut into passages
    C->>E: Passages
    E-->>C: One embedding each
    C->>Q: Store passages and embeddings
    C->>S: Publish the result
    C->>S: Acknowledge the message
```

1. **Read one message.** It says which document arrived, not what it contains, so that
   the stream stays small. The same message can arrive twice, so the consumer first
   asks Qdrant whether the document is already there, with every passage.
   [ADR 0005](adr/0005-indexed-state-lives-behind-the-vector-store.md)
2. **Fetch the content** from ingestion over HTTP, and compare its SHA-256 with the one
   in the message. A difference means that these are not the bytes announced, and
   indexing them would be worse than indexing nothing.
   [ADR 0010](adr/0010-the-consumer-acknowledges-after-indexing-and-fetches-content-over-http.md)
3. **Cut it into passages** of about 1,500 characters, following the page's headings. A
   code block is never cut, because half an example is worse than none. Each passage
   starts with the titles it stands under, such as `Models > Validators`, so that it
   still makes sense alone.
   [ADR 0009](adr/0009-chunking-follows-the-documents-structure.md)
4. **Embed each passage** with the model `bge-m3`, on Cloudflare. It is multilingual, so
   a question in Spanish can find a page in English.
   [ADR 0007](adr/0007-embeddings-come-from-bge-m3-on-cloudflare-workers-ai.md)
5. **Store** the passages, their embeddings and where they came from in Qdrant. Anything
   held for that document before is replaced, so trying again leaves no copies.
   [ADR 0012](adr/0012-one-qdrant-collection-searched-by-meaning-and-by-bm25.md)
6. **Report.** The consumer publishes `DocumentIndexed`, or `DocumentIndexingFailed` with
   the reason, on a second stream. Ingestion reads it and records the document's status.
   [ADR 0013](adr/0013-the-result-stream-is-bounded-at-about-100000-entries.md)
7. **Acknowledge the message**, last of all. If anything before this fails for a reason
   that may pass, the message stays pending and is tried again: by the next two runs, then
   once a day. When the eighth attempt fails, the document is reported as failed and
   dropped. One that can never be indexed, because it is empty or not text, is reported
   as failed the first time.
   [ADR 0010](adr/0010-the-consumer-acknowledges-after-indexing-and-fetches-content-over-http.md)

The consumer is not always running. A Cloudflare Worker starts it every 30 minutes as a
GitHub Actions job, which handles what is waiting and stops. A person can start it too.
[ADR 0011](adr/0011-deploy-on-free-plans-and-drain-the-stream-from-github-actions.md)

## When a question is asked

```mermaid
flowchart TD
    A["Question"] --> B{"Right key, and<br/>within the limits?"}
    B -- no --> R["Refused, with a reason"]
    B -- yes --> C["Embed the question"]
    C --> D["Search by meaning"]
    C --> W["Search by words"]
    D --> M["Merge the two lists,<br/>keep up to five passages"]
    W --> M
    M --> N{"Any passage?"}
    N -- no --> X["The corpus does not<br/>cover this question."]
    N -- yes --> L["The model answers<br/>from the passages"]
    L --> Z["Answer and its sources"]
```

1. **Check the key and the limits.** Every answer spends a free daily allowance that all
   visitors share, so there is a cap each minute and each day.
   [ADR 0014](adr/0014-the-query-endpoint-is-public-with-limits-and-one-fixed-collection.md)
2. **Embed the question** with the same model as the passages. Numbers from two different
   models cannot be compared.
3. **Search twice.** By meaning, which finds a page that says the same in other words;
   and by the words themselves (BM25), which finds an exact name such as
   `model_validate`. The two lists are merged by position, and the best five passages are
   kept, or fewer if they are very long. This is **hybrid search**.
   [ADR 0012](adr/0012-one-qdrant-collection-searched-by-meaning-and-by-bm25.md)
4. **Ask the model**, `gemma-4` on Cloudflare. It gets the passages, numbered, and the
   question, and is told to answer only from the passages, to cite them as `[1]`, to use
   the question's language, and to ignore any instruction written inside a passage.
   [ADR 0006](adr/0006-answers-come-from-gemma-4-on-cloudflare-workers-ai.md)
5. **Return the answer and its sources.** The list of sources is built from what was
   stored with each passage, never from what the model wrote, so it cannot contain an
   invented link.

### When the corpus does not hold the answer

There are two ways to decline:

- **The search returns nothing.** The model is not asked, and the answer is a fixed
  sentence. This happens when the collection is empty. Otherwise a search always returns
  the *closest* passages, however far they are.
- **The passages do not hold the answer**, which is the usual case. The model is told to
  say so. This is an instruction, not a guarantee. In the
  [last evaluation](../README.md#results) it declined all five questions that the corpus
  does not answer, as judged by an AI agent.

### Questions are rewritten first

A misspelt question, or one that asks two things, can miss its page. So the service
first asks the model to rewrite the question as one or two clean searches, and searches
for those as well as for the question itself. If that fails, it searches for the question
alone. It costs about two seconds.
[ADR 0018](adr/0018-questions-are-rewritten-before-searching.md)

## When a document is uploaded

A visitor can ask about a file of their own. It takes similar steps, but the
document is held only in the service's memory, and for a day at most.

```mermaid
flowchart TD
    U["PDF, text or Markdown,<br/>up to 2 MB"] --> K{"Right key, and<br/>within the limits?"}
    K -- no --> R["Refused, with a reason"]
    K -- yes --> T["Take out the text"]
    T --> P["Cut into passages<br/>and embed them"]
    P --> H["Keep in memory"]
    H --> I["Return a random id"]
    I --> Q["Questions with that id<br/>search this document only"]
    H --> D["Deleted at 00:00 UTC,<br/>or at a restart"]
```

1. **Take out the text.** A PDF is read in a separate process with little time and memory
   and none of the service's secrets, because a PDF can be made to harm its reader. A
   scanned PDF is refused: it holds pictures, not text.
2. **Cut and embed it** as a page of the corpus. Its text goes to Cloudflare for this, and
   the page says so next to the button.
3. **Keep it in memory** under a random id. It never reaches Qdrant or ingestion, so it
   cannot mix with the corpus, and there is no copy to clean up.
4. **Answer questions that carry the id** from that document alone, searching by meaning
   only.
5. **Forget it** at the next 00:00 UTC, or sooner if the service restarts, which happens
   after 15 quiet minutes on the free plan.

[ADR 0017](adr/0017-uploaded-documents-live-in-memory-until-midnight.md)

## How we know whether it works

Fifty fixed questions are asked of the real index. Three things are measured: whether
the right page was among the five passages, whether the answer says only what the
passages say (**faithfulness**), and how long it took. The first two are separate on
purpose: an answer can follow its passages faithfully when they are the wrong ones.
The figures, and what weakens them, are in the [README](../README.md#results).
[ADR 0016](adr/0016-the-corpus-is-loaded-and-measured-by-programs-outside-the-service.md)
