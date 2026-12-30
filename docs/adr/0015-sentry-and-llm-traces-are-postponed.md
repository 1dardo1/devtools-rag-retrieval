# 15. Sentry and LLM traces are postponed

- **Status:** Accepted
- **Last revised:** 2026-12-30

## Context

`docs/ARCHITECTURE.md` asks for Sentry error tracking in Phase 10 and for tracing
with LangSmith or Phoenix in Phase 11, and ADR 0011 chose Sentry and Langfuse.
Neither is built. Neither is needed for the system to work or to be shown, and
each is another account, another key and data leaving the service. Carlos
approved leaving them for later on 2026-12-30.

## Options considered

- **Set them up now.** Rejected: more accounts and keys before anything has run
  end to end.
- **Drop them for good.** Rejected: the architecture asks for both, and ADR 0011
  already says which to use.
- **Postpone both.** Chosen.

## Decision

Neither Sentry nor LLM tracing is added for now. No SDK, setting or key for them
is in the code. Errors are read from the JSON logs on Render and from failed
workflow runs, which GitHub notifies. ADR 0011's choice of providers stands for
when they are added. `docs/ARCHITECTURE.md`, identical in all three
repositories, is not edited: this record is where this service differs from it.

## Consequences

**Positive.** Nothing to sign up for, no key to protect, and no question or
passage leaves the service for a third party beyond the providers that answer.

**Negative: an error in the query API is seen only by someone who reads Render's
logs.** Nothing sends an alert, and Render's free plan keeps them a short time
(how long is not checked here).

**Negative: a bad answer cannot be traced afterwards.** The passages and the
prompt behind it are not recorded.

**Negative: Phases 10 and 11 are not complete as the architecture words them.**
