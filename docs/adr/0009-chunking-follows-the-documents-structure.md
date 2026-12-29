# 9. Chunking follows the document's structure and never cuts a code block

- **Status:** Accepted
- **Last revised:** 2026-12-29

## Context

`Chunker.split(text)` cuts a document into the pieces that are embedded and
retrieved. The corpus is developer documentation, where a truncated example is
worse than no example. The port receives text and no format. Accepted in
`docs/proposals/phase-9-chunking.md`.

## Options considered

- **A small scanner of our own, packing blocks by structure.** Chosen.
- **`markdown-it-py`.** It follows CommonMark exactly. Rejected: a permanent
  dependency for one rule.
- **A framework's text splitter** (LangChain and others). Rejected: a large
  dependency whose guarantee we would still have to test.
- **Fixed-size windows.** Rejected: they cut through code.
- **Splitting where embeddings change meaning.** Rejected: it costs model calls
  and is not deterministic across models.
- **Counting tokens.** Rejected: the scanner would depend on a model's tokenizer.
- **Cutting long code at blank lines.** Rejected: it breaks the corpus rule.
- **Overlap between chunks.** Rejected: embedding cost and near-duplicate
  results. Phase 11 can measure whether it helps.
- **The heading path in a new field on `Chunk`, or no headings.** Rejected: the
  first changes the domain, the second loses the subject of an example.

## Decision

The adapter reads Markdown only, with the standard library.

- A fence opens with three or more backticks or tildes, at any indentation, after
  any `>` quote markers and, possibly, a list marker. A backtick fence whose line
  has another backtick is inline code, as in CommonMark.
- It closes with the same character, at least as many, at the same quote depth,
  and nothing else on the line. An unclosed fence runs to the end of the document.
- An ATX heading (`#`) starts a new chunk. Neighbouring blocks are packed up to
  1,500 characters, heading path included. A paragraph right before a code block
  moves with it when both fit.
- Prose longer than the limit is cut at line ends. A code block is never cut.
- There is no overlap. A chunk starts with its heading path, such as
  `Models > Validators`, in place of the heading lines.

The same text always gives the same chunks, so positions stay stable when a
document is indexed again. 1,500 is a guess, to be revisited with Phase 11.

## Consequences

**Positive.** Examples stay whole, and there is no new dependency.

**Negative: chunks are uneven, and some exceed the limit**: a long code block, or
a single line of prose longer than it. An embedding model may truncate or refuse
one. The embedding adapter's proposal must settle that.

**Negative: only Markdown is protected.** Code marked only by indentation,
reStructuredText and HTML are not, and `===` or `---` underlined headings are read
as prose. Collecting the corpus has to convert to Markdown.

**Negative: we own the edge cases.** For example, a lone fence marker inside
indented code swallows the rest of the document.

**Negative: a chunk's text is not an exact slice of the document.**
