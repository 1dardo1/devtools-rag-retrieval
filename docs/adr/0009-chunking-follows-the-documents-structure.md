# 9. Chunking follows the document's structure and never cuts a code block

- **Status:** Accepted
- **Last revised:** 2026-12-31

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

- A fence opens with three or more backticks or tildes, and closes with the same
  character, at least as many, and nothing else on the line. A backtick fence
  whose line has another backtick is inline code. An unclosed fence runs to the
  end of the document, or of what holds it.
- Quotes and list items are tracked as CommonMark describes them, up to 32 deep,
  lazy continuation lines included. A fence ends when the quote or list item
  holding it ends. Its closing line is indented at most three columns inside them.
- No fence opens inside an HTML block that has an explicit end: a comment, `<pre>`,
  `<script>`, `<style>`, `<textarea>`, `<?`, `<!` or CDATA.
- **A fence indented four or more is still a fence**, unlike in CommonMark, so that
  fences under MkDocs admonitions and tabs stay whole. It may follow quote and
  list markers. It closes with the same number of `>`, at most three columns past
  its opening marker, and ends at a line indented less than four.
- An ATX heading (`#`) starts a new chunk. Neighbouring blocks are packed up to
  1,500 characters, heading path included. A paragraph right before a code block
  moves with it when both fit.
- Prose longer than the limit is cut at line ends. A code block is never cut.
- There is no overlap. A chunk starts with its heading path, such as
  `Models > Validators`, in place of the heading lines. Each title in the path is
  cut to 100 characters, because the path is repeated in every chunk: uncapped,
  an 80 KB document gave 229 MB of chunks.

The same text always gives the same chunks, so positions stay stable when a
document is indexed again. 1,500 is a guess, to be revisited with Phase 11.

## Consequences

**Positive.** Examples stay whole, and there is no new dependency.

**Negative: chunks are uneven, and some exceed the limit**: a long code block, or
a single line of prose longer than it. An embedding model may truncate or refuse
one. ADR 0007 settles that: it is truncated and logged.

**Negative: only Markdown is protected.** Code marked only by indentation,
reStructuredText and HTML are not, and `===` or `---` underlined headings are read
as prose. Collecting the corpus has to convert to Markdown.

**Negative: we own the edge cases.** The reading is compared with
`markdown-it-py` on random documents, outside the project's dependencies, and
differs on purpose in these:

- HTML blocks that end at a blank line, such as `<div>` or a component tag, are
  not recognised. A fence right under such a tag is read as a fence, which is what
  MDX and MkDocs authors mean. CommonMark reads it as HTML, so there a fence with
  a blank line can be cut.
- A marker indented four or more that is meant as plain text keeps the lines
  indented four or more after it together.
- Tabs are read as jumping to the next fourth column of the line, also after a
  quote or list marker.

**Negative: a chunk's text is not an exact slice of the document.**
