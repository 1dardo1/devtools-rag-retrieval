# 17. Uploaded documents live in memory until midnight

- **Status:** Accepted
- **Last revised:** 2026-12-30

## Context

Whoever visits the page, mainly a recruiter with the guest key, should be able to
upload a document and ask about it. It is somebody else's file, so it must not
stay, and the page must say so where it is uploaded. Render's free plan gives 512 MB
of memory, no disk that lasts, and stops the service after 15 idle minutes. Carlos
approved this on 2026-12-30.

## Options considered

- **In this service's memory.** Chosen: deleting is forgetting, and there is
  nothing to clean up after a failure.
- **Through ingestion, like the corpus.** Rejected: it has no way to delete, and
  the text would stay in PostgreSQL.
- **In Qdrant, deleted by a scheduled job.** Rejected: if the job does not run, the
  document stays, and a mistake in a filter mixes it with the corpus.
- **In the visitor's browser only.** Rejected: nothing to search with there.

## Decision

- `POST /uploads` takes the file as the body, at most 2 MB, with either key. The
  name is not sent. Without `QUERY_API_KEY` the route does not exist.
- It is cut by the same chunker, embedded by the same model and held by
  `MemoryVectorStore`, behind a port of its own (`TemporaryStore`), in a collection of its own. The
  search is by meaning alone.
- The answer gives a random id (UUID 4). A question that carries it is about that
  document only. Whoever has the id and a key can ask, and it is never logged.
- The hour is fixed when the upload starts: a timer deletes the document at the next
  00:00 UTC, and every read checks the hour too. One still being read at midnight
  is not kept.
- A PDF is read by `pypdf` (BSD-3-Clause) in a process of its own, with 20 seconds,
  300 MB and an empty environment. Rejected: **reading it in the service**, where
  a PDF made for it could hold up or end the process.
- At most 200,000 characters, 400 passages, one upload at a time, and 10 a day, 5 of
  them by guests. One refused for what it is does not count, up to 50 attempts a day.
- Text without line ends is cut every 4,000 characters. A piece with a code block is
  cut only past 20,000, more than the embedding model reads: the one exception to
  never splitting code.
- A body over 4 KB is kept in memory only for a request with a right key, and two at a time.
- The page says, by the button, that the file is kept in memory only, when it is
  deleted, that its text goes to Cloudflare, and not to upload personal or
  confidential information.

## Consequences

**Positive.** No stored copy of a visitor's file here, and the corpus cannot be
mixed with it.

**Negative: a document can disappear within the hour**, when the service sleeps
or is deployed. The page then says to upload it again.

**Negative: its text reaches Cloudflare**, under Cloudflare's terms, not ours.

**Negative: a scanned PDF cannot be used.** Reading pictures needs another model.

**Negative: one process only.** A second instance would not know the document.

**Negative: a document can hold instructions for the model.** They reach only its
uploader's own answers, and the model has no tools (ADR 0014).

**Guesses, unmeasured:** every limit above.
