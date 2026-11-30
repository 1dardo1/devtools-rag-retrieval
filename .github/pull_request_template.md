## What
<!-- One paragraph. What this change does. -->

## Why
<!-- The problem being solved. Not a restatement of "what". -->

## Decisions made
<!-- Each decision, the alternative rejected, and why. -->
-

## What I did NOT do
<!-- Scope explicitly left out. Note whether it needs a follow-up. -->

## How to verify
<!-- Concrete commands or steps the reviewer can run. -->
```bash
```

## Questions for the reviewer
<!-- Anything genuinely uncertain. If nothing, say so. Do not invent filler. -->

---
- [ ] `ruff check` clean (once the toolchain exists)
- [ ] `mypy --strict` clean (once the toolchain exists)
- [ ] Tests green, and no test calls a paid API
- [ ] No domain file imports infrastructure, Qdrant, an embedding or LLM library
- [ ] Event shapes come from `rag_contracts`, never restated here
- [ ] Everything in English
- [ ] Diff under 400 lines
