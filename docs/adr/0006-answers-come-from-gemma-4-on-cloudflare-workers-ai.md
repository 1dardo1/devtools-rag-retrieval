# 6. Answers come from gemma-4 on Cloudflare Workers AI's free plan

- **Status:** Accepted
- **Last revised:** 2026-12-30

## Context

`AnswerQuery` needs a model behind the `LLMClient` port. Carlos's condition is
that the project costs nothing: no purchases and no paid use. Provider facts below
come from a comparison of official pages consulted on 2026-12-29. This system has
measured none of them.

## Options considered

- **Cloudflare Workers AI, Free plan, `gemma-4-26b-a4b-it`.** Chosen.
- **Groq, Free plan, `gpt-oss-120b`.** Rejected as first choice: its limits (100
  requests and 200,000 tokens a day) leave about 44 questions a day against about
  200, and the Phase 11 evaluation barely fits. It is the noted fallback.
- **Cloudflare `gpt-oss-20b` or `gpt-oss-120b`.** Rejected: the same daily
  allowance gives about 115 or 62 questions a day.
- **OpenRouter `:free` models.** Rejected: 50 requests a day, and the list of free
  models changes.
- **Google Gemini.** Rejected: its terms require the paid tier for an application
  offered to users in the EEA, Switzerland or the United Kingdom.
- **A model on Render's free instance (512 MB, 0.1 CPU).** Rejected: no useful LLM
  fits.
- **Paid APIs.** Rejected: the zero-cost condition.

## Decision

The `LLMClient` adapter calls Cloudflare Workers AI on the Free plan with
`gemma-4-26b-a4b-it`. Changing provider or model is a change of adapter behind the
port and a correction of this record. The fallback is not automatic.

## Consequences

**Positive.** On the Free plan a request over the allowance fails instead of being
charged. Cloudflare's product page says no card is required, and its data usage
page says content is not used for training. Embeddings use the same provider
(ADR 0007).

**Negative: the allowance is 10,000 neurons a day**, shared by questions,
evaluation and embeddings. Past it, the service cannot answer until it renews. The
figure of about 200 questions a day assumes 4,000 input and 500 output tokens
each, which is a guess; reasoning tokens could lower it.

**Negative: Cloudflare can change or withdraw a free service at any time.**
Questions and retrieved passages are sent to it.

**Verified by one real call** (GitHub Actions run 52719611147, 2026-12-30): the
model answers on the free account at `POST /v1/chat/completions`, in OpenAI's
shape (`choices[0].message.content`, `finish_reason` `stop`,
`usage.prompt_tokens` and `completion_tokens`), with no reasoning text when
`enable_thinking` is false. An unknown model answers `400` with the internal code
in `errors[].code`.

**Unverified:**

- The refusal of a spent allowance (`429`, code 3036) and of no capacity (3040)
  were not observed; both come from Cloudflare's errors page.
- The quality of this model on this corpus, and on questions in Spanish, is
  unmeasured.
- No prohibition of a public demo or of use from the EEA was found, but not every
  Cloudflare document was reviewed.
