# 16. The corpus is loaded and measured by programs outside the service

- **Status:** Accepted
- **Last revised:** 2026-12-31

## Context

The service answers only from what is indexed, and nothing filled the index.
Phase 11 of `docs/ARCHITECTURE.md` asks for the quality of the answers to be
measured, with Ragas among the tools. Carlos approved on 2026-12-30 loading about
40 pages of the six libraries and measuring retrieval, faithfulness, latency and
consumption with a command run by hand.

## Options considered

For the pages:

- **The rendered pages, converted to Markdown.** Chosen: code examples arrive
  whole, which ADR 0009 needs.
- **The sources in each project's repository.** Rejected: FastAPI's Markdown only
  points at its code, and pytest writes reStructuredText, which the chunker does
  not read.
- **The versions the three repositories lock.** Rejected: every expected answer
  would have to be checked again.
- **Whole documentation sites.** Rejected: more conversion problems and noise.

For the loader:

- **A program in this repository, outside `src/`.** Chosen.
- **A program in ingestion.** Rejected: ingestion does not care what documents
  are about.
- **An allow-list of collections in the consumer instead of a write key.**
  Rejected: it leaves ingestion's database and stream open to anyone.

For the measure:

- **hit@5 and MRR in our code; Ragas faithfulness judged by the model that
  answers.** Chosen.
- **A judge at Groq.** Rejected: another account and key.
- **Only our own measures.** Rejected: Phase 11 names Ragas.

## Decision

`tools/load_corpus.py` fetches the pages of `tools/corpus.json`, converts them
and submits them through **ingestion's write API** (`POST /collections` and
`POST /collections/{id}/documents`), with the write key in `X-API-Key`. It is not
the retrieval service: the service still calls ingestion for one thing only,
`GET /documents/{document_id}/content`, and holds no write key. The program
imports nothing from `rag_retrieval`.

Each uploaded document carries, under its title, its source address, the
copyright notice, a link to the licence and a line saying it was modified. The
notice is added after the text is hashed.

The manifest records each library's version and licence and the SHA-256 of each
page's converted text. The text is not committed. A page whose text changed is
left out unless asked for. **Qdrant's pages are left out unless asked for**: no
licence for its documentation was found on 2026-12-30, and ingestion serves what
it stores to anyone.

`evaluation/run.py` asks each question of `evaluation/questions.json` through
`AnswerQuery`, not the public API, which limits the rate. It reports hit@5 and
MRR by `source_url`, Ragas faithfulness for the answerable questions, the other
answers to be marked by hand, latency, tokens and estimated neurons. Ragas is
given our own model class, so no other client or account is used; its usage
reporting is turned off. It is in its own dependency group, so the image does not
hold it.

Both run from GitHub Actions, by hand, from `main`, with the environment
`consumer`. The first load, on 2026-12-30 (run 52734941539), uploaded 34 pages.
Asked "what is Pydantic", the system could not say: the pages were all details.
So an introduction page of each library but Qdrant was added the same day,
approved by Carlos. Rejected: letting the model answer from what it knows, which
leaves the answer without a source. Redis has its Streams introduction only.

**The evaluation ran the same day** (run 52770804696): the right page was among the
passages for all 27 answerable questions, which says more of the questions than of
the system. Carlos then approved twelve harder ones: basic, in Spanish, misspelt,
and needing two pages, which count as found only with both. The report counts each
kind apart. Rejected: tuning the search first, since no change could have shown.
With them (run 52774155892) it found 37 of 39: it missed one misspelt question and
one that needs two pages. The README has the figures.

## Consequences

**Positive.** The corpus can be rebuilt from the manifest, a second run adds
nothing, and every change to the service can be measured the same way, at no
cost in money.

**Negative: the numbers flatter the system.** The corpus is small and was chosen
from the pages the questions came from.

**Negative: a model judges its own answers**, which is less trustworthy than an
independent judge. It does not always return what Ragas asks for: in one of the
two runs of 2026-12-31 it gave no score for one answer (ADR 0018).

**Negative: no person has verified the expected answers one by one.** An AI
agent checked them against the documentation, and Carlos accepted them on
2026-12-30 without verifying each himself. Those of the twelve harder questions
were written and checked by an AI agent alone, and no person has verified the six
added later (ADR 0018).

**Negative: the corpus drifts.** The sites serve their latest version, so a later
load can find changed pages. Taking their new text adds a second document beside
the old one, since ingestion has no way to delete. The recorded version then
needs checking by hand.

**Negative: the notice is text in the index.** It can take room in a chunk and
match a question. The MIT notices link to the permission text rather than carry
it.

**Negative: Qdrant, one of the six libraries, is not in the corpus.** Its
questions, 11 to 15, were replaced by questions on the other libraries, so the
measure says nothing about it.

**Negative: the converter is ours to maintain.** A site that changes its HTML
breaks it, which shows as a changed or refused page.

**Negative: one environment holds more secrets.** The loader's write key sits
beside the consumer's secrets, and the three workflows can read them all.

**Negative: a run spends a good part of the day's free allowance**, which the
public endpoint shares.
