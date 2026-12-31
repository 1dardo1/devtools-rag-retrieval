# 11. Deploy on free plans and drain the stream from GitHub Actions

- **Status:** Accepted
- **Last revised:** 2026-12-31

## Context

The service needs somewhere to answer queries and somewhere to consume the
stream, and the project must cost nothing. A server that sleeps does not read a
queue. Provider facts below come from official pages consulted on 2026-12-29 for
a comparison of free services. None had been tried here then; the query API now runs on
Render, and the consumer from GitHub Actions. Carlos approved this on
2026-12-29, and running the consumer by hand, with
no schedule for now, on 2026-12-30. On 2026-12-31 Carlos approved starting it every 30
minutes (`docs/proposals/automatic-indexing.md`).

## Options considered

- **Render free for the query API and a scheduled GitHub Actions job for the
  consumer.** Chosen.
- **An Oracle Always Free virtual machine** running both continuously. Rejected:
  it asks for a card and a phone, can reclaim idle machines, may have no capacity,
  and has to be administered.
- **Hugging Face Spaces.** Rejected: a new Docker or Gradio Space needs a paid
  plan.
- **Cloud Run; Northflank.** Rejected: they require a billing account or a payment
  method, and Cloud Run charges past its allowance.
- **Koyeb.** Rejected: its free plan could not be confirmed.
- **How often: every 15 minutes.** Rejected: GitHub does not keep to it. On
  ingestion's relay, scheduled at that interval, three scheduled runs were seen
  between 20:10 UTC on 29 December and 08:33 UTC on 30 December.
- **The relay starts the consumer when it sends something.** Rejected: ingestion would
  know about retrieval.
- **The consumer inside the query API.** Rejected: it sleeps after 15 quiet minutes and
  shares 512 MB with the page.
- **Errors: GlitchTip's free plan.** Rejected: 1,000 events a month against
  Sentry's 5,000.
- **Traces: LangSmith.** Rejected for now: 5,000 traces a month, and an
  end-of-year condition on its page whose meaning is unclear. **Arize AX Free**
  was the alternative (25,000 spans a month, 15 days).

## Decision

- **Query API:** a Render free web service.
- **Consumer:** a GitHub Actions workflow, `consumer.yml`, that runs it with
  `--once`, drains the stream and exits. It runs from `main`
  only, in the environment `consumer`, and never two at once: the consumer's name
  is fixed (ADR 0010). The Cloudflare Worker that starts ingestion's
  relay (ingestion ADR 0027) starts this one too, at minutes 16 and 46, since 2026-12-31.
  It can still be started by hand.
- **Errors:** Sentry's free Developer plan, with `send_default_pii` off.
- **LLM traces:** Langfuse Cloud's Hobby plan. `docs/ARCHITECTURE.md` Phase 11
  names LangSmith or Phoenix. This record differs from it, and the file, identical
  in all three repositories, is not edited here.

Following the consumer proposal, the job was not to run against the production
stream until the consumer could publish result events. It now does (ADR 0013).

## Consequences

**Positive.** Nothing is paid, and ingestion's relay already runs this way.

**Negative: GitHub's terms make this use of Actions a grey area.** They say
runners are not for activity unrelated to the project's production, testing,
deployment or publication, nor to offer a service. Reading that draining our own
queue is allowed is an interpretation, and GitHub could stop the job.

**Negative: the Worker's token can start and cancel any workflow of this repository**,
`Evaluate` included, which spends the allowance. And if Cloudflare stops, nothing is
indexed until a person starts a run; ingestion's daily watchdog says so.

**Negative: every document on the stream is embedded, including any uploaded to
ingestion before it asked for a write key**, and the free allowance is what that
spends.

**Negative: a document that cannot be stored is embedded up to eight times.** If the
store fails after the embedding, the entry is tried again, up to the limit of ADR 0010.
The largest document ingestion accepts, 5 MiB, would cost about 1,400 neurons each time
(an estimate: four characters a token, at `bge-m3`'s published price), of 10,000 a day:
at most three times in one day, unless a person asks for more, and about 11,000 in all.

**Negative: the repository has to be public for frequent runs.** A private one has
about 2,000 free minutes a month.

**Negative: the API sleeps after 15 minutes without traffic** and takes about a
minute to wake. It has 512 MB, and the 750 free hours a month are per workspace,
shared with ingestion if both are in the same one.

**Negative: errors and traces leave the service.** No personal data or secrets may
go in them. The text of a question is not logged
(`docs/proposals/phase-9-query.md`, decision 10); whether traces will store it is
not decided. Langfuse's Hobby plan shows 30 days and allows 50,000 units a month,
and Sentry keeps 30 days. Neither is added yet (ADR 0015).

**Unverified:** whether Render's free service needs a card, what Sentry does past
its quota, and the command cost on Upstash (an estimate of about 10,000 a month at
15-minute runs; hourly runs are fewer).
