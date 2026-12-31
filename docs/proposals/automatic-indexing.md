# Proposal: index new documents without a person

- **Status:** Approved by Carlos on 2026-12-31, the three questions as recommended. **Built,
  and running since 2026-12-31** (ADRs 0010 and 0011). Upstash refused one command the
  limit was first built with, so ADR 0010 describes it as it is now.
- **Date:** 2026-12-31
- **Scope:** the consumer's retries, one more thing for the Cloudflare trigger to start,
  and one check in ingestion's watchdog. No new service, dependency or contracts
  release.

## Why

A document uploaded to ingestion reaches the stream within about 30 minutes, by itself.
Then it waits until a person runs the `Consumer` workflow. ADR 0011 left out a schedule
because the consumer has no limit on attempts: an entry that can never be stored is
fetched and embedded again on every run. The largest document ingestion accepts would
spend an estimated 1,400 of the day's 10,000 free neurons each time, which the public
page shares.

So the order is: first the limit, then the schedule.

## Shape and why this way

Redis already counts how many times each pending entry has been delivered, and when the
last time was. `XPENDING` returns both. I checked on a local Redis 7.0 that reading a
pending entry again adds one to its count. So the limit needs nothing stored anywhere.

The trade-off: a document can now be given up on, in exchange for being able to run
without anyone watching.

## Decisions

### 1. Three quick attempts, then one a day, then give up at the eighth

A failure is one of two kinds, and the consumer cannot always tell which: something is
down, and it passes; or this document will never work. Quick attempts deal with short
cuts. Daily ones outlast an outage of about five days and the day's allowance, which
starts again at 00:00 UTC. Eight attempts at the largest document cost about 11,000
neurons in all, and at most about 4,200 in one day.

An entry that is waiting for its next day is skipped, and does not make the run fail.

**Rejected: a plain limit of N attempts.** With a run every 30 minutes, five attempts are
spent in two and a half hours, and any longer outage would lose documents.
**Rejected: a limit by age alone.** It would allow about 48 attempts a day.
**The cost:** a document that fails three times during a short outage waits a day, unless
a person runs the workflow with the option of decision 4.

### 2. Giving up is reported and shown

The consumer publishes `DocumentIndexingFailed` with the reason `gave_up`, acknowledges
the entry, logs it and ends the run as failed, so GitHub sends an email. Ingestion then
says `failed` instead of `pending` for ever. The reason is an open text by design
(contracts ADR 0012), so the contracts package does not change.

**Rejected: a second stream for failed entries.** Nothing would read it, as ADR 0010
already said. **The cost:** `failed` is final in ingestion. To try again, the document is
uploaded again and gets a new id.

An entry with an unknown `schema_version` is never given up on: it waits for a newer
consumer and spends nothing. It is tried once a day. The same goes for a document that is
already dealt with and whose result could not be published, and for any while the index
does not answer.

### 3. A spent allowance stops the run

Today, when Cloudflare says that the day's allowance is spent, the consumer goes on to
the next entry, which is refused too, and each one loses an attempt. Instead the run ends
there, as failed.

**Rejected: not counting that attempt.** Redis counts deliveries, not reasons, so it
would need a count of our own. **The cost:** the entry it stopped at does lose one, and
several runs can fail, each with its email, before midnight.

### 4. The Cloudflare trigger starts it, every 30 minutes, ten minutes after the relay

At minutes 16 and 46. A new document is searchable in 10 to 40 minutes, plus the runs.
The Worker already exists and works: since 2026-12-30 it has started every relay run.
The workflow can still be run by hand, with a new option, **Try the waiting ones now**,
that ignores the daily wait.

- **Rejected: GitHub's own schedule.** It created 3 of the relay's first 121 runs.
- **Rejected: the relay starts the consumer when it sends something.** It would run only
  when needed, but ingestion would then know about retrieval, which the architecture
  forbids, and hold a token for it.
- **Rejected: the consumer inside the query API, on Render.** It sleeps after 15 quiet
  minutes, and shares 512 MB with the page.

**The cost:** the trigger's token would be able to start and cancel workflows in this
repository as well, `Evaluate` included, which spends the allowance. It still reads no
secret and changes no code. An empty run takes about 40 seconds of GitHub's time, which
is free in a public repository, and about 4 Redis commands: some 6,000 a month of
500,000. ADR 0011 says why this use of GitHub Actions is a grey area; this doubles it.

### 5. The watchdog also checks the consumer

Ingestion's daily watchdog opens an issue if no consumer run has succeeded for 2 hours,
as it does for the relay. GitHub shows the runs of a public repository to anyone, so it
needs no new permission.

**Rejected: a second watchdog here.** Another workflow and another schedule, for one
request. **The cost:** a run that fails because of one bad document counts as silence if
two hours pass without a good one. Decision 1 makes that rare.

## What Carlos would do

About ten minutes, once the code is merged: in GitHub, add `devtools-rag-retrieval` to
the repositories of the existing token; in Cloudflare, paste the new code and add a
second cron line. The runbook will have each step.

## What I am least sure of

- **The numbers 3, 8 and one a day** are judgement. No document has ever failed for good,
  so there is nothing to measure them with.
- **That Upstash counts deliveries as Redis does.** I have not checked it there, and
  the limit depends on it. The runbook of the second pull request will have a check to
  paste in Upstash's console, before anything runs by itself.
- **A big upload.** The 39 pages of today were indexed without trouble, but nothing stops
  a large load from spending the page's allowance for the day. Only the holder of the
  write key can cause it.

## Pull requests

1. The limit, the early stop, the option and the reason, here, with ADRs 0010 and 0011
   corrected.
2. In ingestion: the Worker starts both workflows, the watchdog's check and the runbook.
3. After Carlos's ten minutes and one automatic run seen: the documents say so.

## Questions for Carlos (answered on 2026-12-31: yes to the three)

1. Three quick attempts, one a day, and giving up at the eighth? **Recommended: yes.**
2. Every 30 minutes, from the Cloudflare trigger you already have? **Recommended: yes.**
3. The daily watchdog warns you if it stops? **Recommended: yes.**
