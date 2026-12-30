# Proposal: chunking that never splits a fenced code block

- **Status:** Accepted by Carlos on 2026-12-29, with the recommended answer to all
  three questions. Recorded in ADR 0009. Built, and in use.
- **Date:** 2026-12-29
- **Scope:** `ARCHITECTURE.md` Phase 9: the adapter behind `Chunker.split(text)`.
  The port does not change.

## Shape

The adapter reads Markdown line by line into **blocks** (heading, fenced code,
paragraph or list), then packs neighbouring blocks into chunks up to a size. It is
deterministic: the same text gives the same chunks, so positions stay stable when a
document is indexed again.

The pattern is **structure-aware chunking**, the adapter being a **strategy** behind
an interface, in C# or Java terms. It keeps examples whole and readable. The price:
chunk sizes are uneven, and it understands one format.

## Decisions

### 1. Markdown only

The port receives text and no format, and ingestion stores none.

**Rejected: also parsing reStructuredText or HTML.** Two more parsers before there
is a corpus. **The cost:** code written any other way is not protected. pytest's
documentation is, as far as I know, reStructuredText, so collecting the corpus must
convert it to Markdown. Examples that a page only includes from another file must be
inlined then too. Neither point is checked against collected files.

### 2. A small scanner of our own, in the standard library

- A fence opens with three or more backticks or tildes, at **any indentation** and
  after any `>` quote markers, so that fences in lists and admonitions count.
- It closes with the same character, at least as many, and nothing else on the line.
- An unclosed fence runs to the end of the document.
- Code marked only by indentation is not protected.

**Rejected: `markdown-it-py`.** It follows CommonMark exactly, but it is a permanent
dependency for one rule. **Rejected: a framework's text splitter** (LangChain and
others): a large dependency whose guarantee we would still have to test.
**The cost:** we own the edge cases. Accepting any indentation means a lone fence
marker shown inside indented code would swallow the rest of the document.

### 3. Splitting by structure

A heading always starts a new chunk. Within a section, blocks are added until the
next would pass the limit. A paragraph right before a code block moves with it when
both fit, so the sentence introducing an example stays with it.

**Rejected: fixed-size windows.** They cut through code. **Rejected: splitting where
embeddings change meaning.** It costs model calls and is not deterministic across
models.

### 4. Size: 1,500 characters, a guess

The limit is a constructor argument. A paragraph or table longer than it is cut at
line ends. **A code block is never cut**, so its chunk can exceed the limit.

**Rejected: counting tokens.** It needs the tokenizer of a model not yet chosen.
**Rejected: cutting long code at blank lines.** It breaks the corpus rule.
**The cost:** an embedding model may truncate or refuse a very large block. The
embedding proposal must settle that: a refusal would leave the entry retrying.

### 5. No overlap

**Rejected: repeating the end of one chunk at the start of the next.** It adds
embedding cost and near-duplicate results, and must not cut a fence. Phase 11 can
measure whether it helps.

### 6. Each chunk starts with its heading path

For example `Models > Validators`, as the first line of the text. An example then
keeps its subject when retrieved alone.

**Rejected: a new field on `Chunk`.** A domain change, and the embedder and the LLM
would have to join it back. **Rejected: no headings.** **The cost:** stored text is
not an exact slice of the document.

## Tests

Every fenced block of the input is whole inside exactly one chunk, checked over
nested, tilde, quoted, indented and unclosed fences. No line of content is lost or
reordered. Blank text gives nothing. Two runs give the same result.

## Order of work, once approved

The ADR for the chunking strategy, then one pull request: the adapter and its tests.

## Questions for Carlos

1. Markdown only, converting other formats when the corpus is collected?
   **Recommended: yes.**
2. Our own scanner and no new dependency? **Recommended: yes.**
3. 1,500 characters, no overlap, and a code block whole even when larger?
   **Recommended: yes, and revisit with Phase 11's measurements.**
