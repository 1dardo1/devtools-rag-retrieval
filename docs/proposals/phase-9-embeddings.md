# Proposal: the embedding adapters

- **Status:** Approved by Carlos on 2026-12-29, with the recommended answer to every
  question. Recorded in ADR 0007. Both adapters are built. Cloudflare's is in use;
  Ollama's has never been run against Ollama, and the two were not compared.
- **Date:** 2026-12-29
- **Scope:** `ARCHITECTURE.md` Phase 9: a hosted and a local adapter behind
  `EmbeddingProvider` (ADR 0007). The port and the domain do not change.

## Shape and why this way

Two outbound adapters, `CloudflareEmbeddings` and `OllamaEmbeddings`, both running
`bge-m3` (1,024 dimensions, MIT licence, no instruction needed for questions).
Configuration picks one. In C# or Java terms: two implementations of one interface,
chosen in the composition root (the **strategy** pattern).

**Cloudflare Workers AI** runs the model on Cloudflare's machines; we send text over
HTTPS and get vectors. **Ollama** is a free program that runs models on your own
computer and serves them over a local HTTP API.

The trade-off: development and experiments cost no daily allowance, at the price of
a second adapter and vectors that must not be mixed (decision 3).

## Decisions

### 1. The local runtime is Ollama

The model is a 1.2 GB download. No Python dependency is added.

**Rejected: `sentence-transformers` or FlagEmbedding.** They bring PyTorch into the
service. **Rejected: FastEmbed**, whose Python model list does not include
`bge-m3`. **The cost:** Ollama is installed and started by hand. It is for
development only; the model cannot run in Render's free 512 MB.

### 2. Plain HTTP with `urllib`

As the content fetch does (ADR 0010).

**Rejected: the Cloudflare SDK, an OpenAI-compatible client or `httpx`.** A
dependency for one `POST`. **The cost:** we parse and check the responses.

### 3. One provider per index, never mixed

`EMBEDDING_PROVIDER` is `cloudflare` or `ollama`, and the Qdrant collection name
includes it. There is no automatic fallback from one to the other. Each adapter
checks that it got one vector per text, each of 1,024 values.

**Rejected: treating the two as interchangeable.** Same model name does not prove
same vectors (weights format and pooling may differ); this is not measured.
**The cost:** changing provider means indexing again.

### 4. A text over the model's limit is truncated

Chunks aim at 1,500 characters, but a code block is never cut (ADR 0009). The
adapters ask for truncation (`truncate_inputs: true` on Cloudflare,
`truncate: true` on Ollama) and log a warning for a text over 20,000 characters
(a guess). The stored text stays whole, so keyword search still sees all of it.

**Rejected: let the provider refuse it.** The stream entry would be retried for
ever (ADR 0010). **Rejected: cut the block in the chunker.** It breaks the corpus
rule. **Rejected: skip the chunk.** The document would be indexed with a hole.
**The cost:** the vector of a huge block describes only its beginning, silently
apart from the log.

### 5. Batches of 32 texts

Cloudflare's schema allows at most 100 per request. A batch that fails raises, and
nothing is stored.

**Rejected: one request per chunk** (slow, many requests). **Rejected: 100**, which
leaves no room when several code blocks are large. **The cost:** a retried document
spends the allowance again for the batches that had succeeded.

### 6. Retries

For passages, a timeout, a connection failure, `429` or `5xx` is retried after 1, 2
and 4 s, then raised, as ADR 0010 does. For a question, one retry after 1 s, because
a person is waiting. Any other `4xx` raises at once. A spent daily allowance raises:
the entry stays pending and is tried again on a later run.

**Rejected: no retry.** A blip costs a whole run. **Rejected: switching to Ollama
on failure** (decision 3). **The cost:** while the allowance is spent, each run
fetches and chunks the document again for nothing until 00:00 UTC.

### 7. Configuration

`EMBEDDING_PROVIDER`, `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN` (a secret,
never logged) and `OLLAMA_URL`, through `pydantic-settings` (already approved).

**Rejected: an account id or token in the code or a committed file.**

## Provider facts (official pages, consulted 2026-12-29)

- 10,000 neurons a day, reset at 00:00 UTC; on the Free plan, further operations
  fail. `bge-m3` costs 1,075 neurons per million input tokens.
- Default limit for text embeddings: 3,000 requests a minute.
- Model page: context window 60,000 tokens; `truncate_inputs` defaults to `false`.
- Estimate, not measured: at about 400 tokens a chunk, some 20,000 chunks a day if
  nothing else is asked.

**Confirmed on 2026-12-30 by one real call** (GitHub Actions run 52719611147): the
first two points below; ADR 0007 has the shapes. The rest is still unverified.

**Unverified when this was written:**

- The request shape. The model page's examples and batch schema send
  `{"text": [...]}`; its synchronous schema lists only `query` and `contexts`.
- The synchronous response shape; the published schema shows only the async one.
- The token limit of one input (the model's own is 8,192).
- The status code and body of a spent allowance.
- How much memory and time Ollama needs on your computer.

## Tests

Each adapter against a local HTTP server, as the content fetch: order, batching,
wrong count or size, each status, a timeout, and that the token never appears in
errors or logs. No test calls Cloudflare and CI downloads no model. One manual check,
recorded in the pull request: the same ten texts through both, comparing vectors.

## Order of work

An ADR (or a correction of ADR 0007) for the local choice and truncation; then the
Cloudflare adapter; then the Ollama one. Each under 400 lines.

## Questions for Carlos

1. Ollama for the local adapter? **Recommended: yes.**
2. Truncate over-long texts and log it? **Recommended: yes.**
3. Keep the two providers' indexes apart? **Recommended: yes.**

## Sources

- <https://developers.cloudflare.com/workers-ai/models/bge-m3/>
- <https://developers.cloudflare.com/workers-ai/platform/pricing/>
- <https://developers.cloudflare.com/workers-ai/platform/limits/>
- <https://ollama.com/library/bge-m3>, <https://docs.ollama.com/api/embed>
- <https://huggingface.co/BAAI/bge-m3>
- <https://qdrant.github.io/fastembed/examples/Supported_Models/>
