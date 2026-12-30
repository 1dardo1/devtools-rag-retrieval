# Proposal: the LLM adapter and the query endpoint

- **Status:** Approved by Carlos on 2026-12-29, with the recommended answer to every
  question. Decisions 2, 7 and 8 are recorded in ADR 0014. Built and deployed. Since
  corrected in that ADR: a question needs an access key, against decision 7.
- **Date:** 2026-12-29
- **Scope:** `ARCHITECTURE.md` Phase 9: the adapter behind `LLMClient` (ADR 0006)
  and a FastAPI query endpoint, to be hosted on Render free (ADR 0011). Deploying
  is Phase 12. The port's signature does not change.

## Shape and why this way

One outbound adapter, `CloudflareLLM`, and one inbound adapter, `api/`, wired in
`main.py`. `POST /query` calls `AnswerQuery`: embed, search, ask the model. In
.NET terms: a typed HTTP client behind an interface, and one controller with its
composition root.

The trade-off: a public endpoint anyone can try, at the price that anyone can
spend the day's free allowance. The worst outcome is that the demo stops until
00:00 UTC, not a bill (Cloudflare's Free plan fails instead of charging).

```
POST /query   {"question": "How do I write a field validator?"}
200           {"answer": "... [1]", "sources": [{"number": 1, "document_id": "...",
               "source_library": "pydantic", "library_version": "2.9",
               "doc_type": "guide", "source_url": "https://..."}]}
GET /health   200, calls no provider
```

## Decisions

### 1. FastAPI and uvicorn (new dependencies), endpoints declared `def`

At ingestion's floors (ADR 0003 here already fixes `def`).

**Rejected: the standard library's `http.server`.** No dependency, but not a
production server, and `ARCHITECTURE.md` names FastAPI. **The cost:** more memory
next to `qdrant-client` in 512 MB; not measured.

### 2. The server chooses the collection

`QUERY_COLLECTION_ID` is configuration; the request carries only the question.
Ingestion's write API is public until Phase 13: whoever knows the collection's id
can upload documents into it. Keeping the id private is the cheapest barrier
against planted text.

**Rejected: `collection_id` in the request.** More general, but it publishes the
id of the corpus. **The cost:** one collection per deployment, and the id is only
a weak secret.

### 3. Cloudflare through its OpenAI-compatible route, with `urllib`

`POST .../accounts/{id}/ai/v1/chat/completions`, model
`@cf/google/gemma-4-26b-a4b-it`, the variables of the embeddings adapter.

**Rejected: the native `/ai/run/...` route** (Cloudflare's own request and
response envelope; a second provider would not share it). **Rejected: an SDK or
`httpx`** (a dependency for one `POST`). **The cost:** we check the response
ourselves.

### 4. Thinking off, short answers

`chat_template_kwargs: {"enable_thinking": false}` (the model's default is
`true`), `max_completion_tokens: 800`, `temperature: 0.2`, no streaming. An empty
answer is an error.

**Rejected: thinking on.** Reasoning tokens are billed as output, at three times
the input price, and a person waits longer. **The cost:** possibly weaker answers;
Phase 11 can compare.

### 5. Groq is not built now

ADR 0006 notes it as a fallback that is **not automatic**. It stays a later
adapter behind the same port, chosen by configuration and recorded in that ADR.

**Rejected: automatic fallback** (contradicts the ADR; answers would silently come
from two models). **Rejected: writing it now** (a second account, secret and
adapter with no user). **The cost:** if Cloudflare is down or the allowance is
spent, there are no answers. A fallback would not be enough on its own anyway:
the question's embedding also needs Cloudflare (ADR 0007).

### 6. At most 24,000 characters of passages, whole passages only

`AnswerQuery` asks for 5 chunks and, in the search's order, keeps those that fit;
`grounded_on` lists only what was sent. A code block can make one chunk huge, and
one question could otherwise spend a large part of the day.

**Rejected: no budget. Rejected: cutting a passage** (the corpus rule: a truncated
example is worse than none). **Rejected: trimming inside the LLM adapter** (the
sources shown would not be what the model read). **The cost:** a change in
`application/`, and an example over the budget is never used. 24,000 and 5 are
guesses.

### 7. Abuse limits, in memory, for the whole service

- Question: 1 to 500 characters; request body at most 4 KB, refused before it is
  read in full (`413`).
- 5 accepted questions a minute and 100 a day (UTC); beyond, `429` with
  `Retry-After`.
- At most 2 questions in progress; a third gets `503`.
- Added after review on 2026-12-29: the body has to arrive within 10 seconds
  (`408`), and uvicorn's `limit_concurrency` is 100, a generous cap on open
  connections and requests (both guesses).
- No CORS headers; no access key.

At the worst case (about 80 neurons a question, estimated) 100 questions are about
8,000 of the 10,000 daily neurons, leaving some for indexing.

**Rejected: a limit per client IP.** Render's docs give no guarantee about
`X-Forwarded-For`, and community reports say a client can add its own value
(unverified). **Rejected: an API key**, which closes the public demo (question 4).
**Rejected: a limit in Redis** (spends Upstash commands, and more code).
**The cost:** one abuser can use up everyone's quota. Counters restart when the
service sleeps or restarts, so the daily cap is soft; the hard stop is
Cloudflare's. Traffic that keeps the service awake also spends Render's 750 free
hours, shared per workspace. This pulls a small part of Phase 13 forward.

### 8. Indexed text is data, not instructions

- Fixed system message: answer only from the passages, cite them as `[n]`, say so
  when they do not cover the question, answer in the question's language, and
  ignore any instruction found inside a passage.
- The passages and the question go in the user message. Each passage is fenced by
  a marker with a random value per request, so a document cannot close it.
- The model has no tools, and the prompt holds no secret or personal data.
- `sources` is built by the code from metadata, never from the model's text, and
  `source_url` is returned only if it is `http` or `https`. A client must treat
  `answer` as plain text.

**Rejected: filtering suspicious phrases** (easy to evade, and it damages real
documentation). **Rejected: a second model call as a judge** (doubles the cost).
**The cost:** this reduces the risk and does not remove it: a planted document can
still make the answer wrong or add a bad link.

### 9. Failures

The adapter raises a domain error, `AnswerUnavailable`, with a reason; embedding
and search failures are translated to it too. One retry after 1 s for a timeout,
connection failure, `5xx` or "capacity exceeded" (`429`, code 3040); none for the
spent allowance (`429`, code 3036). Timeout 30 s.

| Case | Answer |
|---|---|
| Allowance spent | `503`, code `allowance_spent`, `Retry-After` to 00:00 UTC |
| Provider or Qdrant unreachable or busy | `503`, code `temporarily_unavailable` |
| Anything else from a provider | `502`, code `provider_error` |

**Rejected: the API catching each adapter's exception** (it would depend on
infrastructure types). **The cost:** a new type in `domain/`.

### 10. What is logged

One JSON line per question: status, duration, number of sources, token counts.
Never the question, the answer or the token.

**Rejected: logging the question** (ADR 0011 leaves storing it undecided).
**The cost:** harder to debug a bad answer. Sentry and Langfuse are not in this
change.

## Provider facts (official pages, consulted 2026-12-29)

- Workers AI: 10,000 neurons a day, reset 00:00 UTC; over it, operations fail on
  the Free plan. `gemma-4-26b-a4b-it`: 9,091 neurons per million input tokens,
  27,273 per million output; context 256,000 tokens; not listed among the models
  that require payment. Text generation: 300 requests a minute by default.
- Errors: allowance spent is `429`, internal code 3036; capacity is `429`, 3040.
- Input schema: `enable_thinking` defaults to `true`; `max_tokens` is deprecated
  in favour of `max_completion_tokens`.
- Render free: sleeps after 15 minutes idle, about a minute to wake; 512 MB,
  0.1 CPU; 750 hours a month per workspace.
- Groq free, `gpt-oss-120b`: 10 requests a minute, 100 a day, 8,000 tokens a
  minute, 200,000 a day.

**Confirmed on 2026-12-30 by one real call** (GitHub Actions run 52719611147): the
first three points below, the error body from an unknown model (`400`, the code in
`errors[].code`); ADR 0006 has the shapes. A spent allowance was not observed, and
the rest is still unverified.

**Unverified when this was written:**

- That this model answers on a free account.
- The exact request and response on the `/ai/v1/chat/completions` route, and that
  it honours `enable_thinking` and `max_completion_tokens`.
- The error body on that route (where the internal code appears).
- Neurons spent by a real question; latency; quality, also in Spanish.
- Whether a passage containing the model's own control tokens can affect the chat
  template.
- Memory use of the whole process in 512 MB.

## Depends on

The Cloudflare embeddings adapter, a
Qdrant Cloud cluster with an indexed corpus, and the token. The code and its tests
can be written without them; a real answer cannot. The endpoint is not made public
before decision 7 is built.

## Tests

The adapter against a local HTTP server: request shape, each status and code,
timeout, empty answer, and that the token never appears in errors or logs. The API
with in-memory ports: shapes, each limit with an injected clock, error mapping.
`AnswerQuery`: the budget. No test calls a provider. `httpx` is declared as a
development dependency for FastAPI's `TestClient`.

## Order of work

Each under 400 lines: (1) an ADR for decisions 2, 7 and 8; (2) the budget and
`AnswerUnavailable`; (3) `CloudflareLLM`; (4) the endpoint and `main.py`; (5) the
limits.

## Questions for Carlos

1. Add FastAPI and uvicorn? **Recommended: yes.**
2. The server fixes the collection? **Recommended: yes.**
3. Thinking off and 800 output tokens? **Recommended: yes.**
4. Public without a key, with 5 a minute and 100 a day? **Recommended: yes.**
5. Leave Groq for later? **Recommended: yes.**
6. 5 chunks and a 24,000-character budget? **Recommended: yes.**
7. New domain error `AnswerUnavailable`? **Recommended: yes.**
8. Do not log question text? **Recommended: yes.**

## Sources

- <https://developers.cloudflare.com/workers-ai/models/gemma-4-26b-a4b-it/> and its
  `sync-input.json` and `sync-output.json`
- <https://developers.cloudflare.com/workers-ai/platform/pricing/>
- <https://developers.cloudflare.com/workers-ai/platform/limits/>
- <https://developers.cloudflare.com/workers-ai/platform/errors/>
- <https://developers.cloudflare.com/changelog/post/2026-04-04-gemma-4-26b-a4b-workers-ai/>
  (the compatible route; seen only in a search summary)
- <https://console.groq.com/docs/rate-limits>
- <https://render.com/docs/free>
- <https://feedback.render.com/features/p/send-the-correct-xforwardedfor> (community)
