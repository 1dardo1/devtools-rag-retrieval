---
name: new-adr
description: Record an architecture decision for devtools-rag-retrieval. Use whenever an approved decision is expensive to reverse — the vector store and its index, the chunking strategy, the embedding model, the LLM provider, the consumer's idempotency, the evaluation method — or when an existing ADR has stopped matching the code. Decides whether a record is needed, whether it belongs here or in the contracts repository, whether to correct one in place, and delegates the draft to the adr-writer subagent.
---

# Recording a decision

## 1. Does it need an ADR at all?

Write one when the decision is expensive to reverse (`docs/COLLABORATION.md`
section 8). Principle 9 of `docs/ARCHITECTURE.md` names the ones this service
will certainly need: the vector store, the chunking strategy and the embedding
model. The LLM provider, the hybrid search, the consumer's idempotency key and
the evaluation method are the same kind of decision.

A decision that one commit can undo does not need one. Record the reasoning in
the pull request's "Decisions made" section instead.

## 2. Here, or in the contracts repository?

**System-wide decisions belong in `devtools-rag-contracts/docs/adr/`**: anything
ingestion would also have to obey, above all the shape of an event, and any new
event retrieval publishes. If the decision is one of those, stop and say so.

## 3. Is there a place to write it?

`docs/adr/` and ADR 0001 (how decisions are recorded here) arrive with the
toolchain scaffold (`docs/proposals/toolchain-scaffold.md`, decision 9). Until
they exist, do not create a record. Say that the decision is waiting for them.

## 4. New record, or a correction?

Records are corrected in place, never superseded (`docs/COLLABORATION.md`
section 8). If the decision changes or contradicts an existing record, edit that
record and update its `Last revised` date. Search `docs/adr/` before assuming
nothing exists.

## 5. Has Carlos approved the decision itself?

The ADR records a decision; it does not make one. If the approval, the rejected
alternatives and the reason for rejecting them are not in the conversation,
propose first (`docs/COLLABORATION.md` section 3) and stop.

## 6. Delegate the draft

Hand it to the `adr-writer` subagent with:
- the decision, in one sentence;
- every option considered, and why each rejected one was rejected;
- the costs Carlos accepted;
- where the facts came from, and which of them are guesses (benchmarks,
  provider limits and model behaviour are guesses until measured);
- the existing ADR to correct, if any.

## 7. Check what comes back

Before showing it to Carlos, confirm that it has at least one rejected option
with its reason, at least one real downside, the next sequential number, and
that it is in English.
