---
name: verification-before-completion
description: Use before saying that anything in devtools-rag-retrieval is done, fixed, green or passing, and before every commit, push, pull request or report to Carlos. Names the command that proves each claim, says which commands do not exist yet because the toolchain scaffold is still to come, and how to report a check that was not run.
---

# Evidence before claims

**No claim of success without the output of the command that proves it, run in
this turn, on the code as it stands now.** A run from before the last edit proves
nothing about the code after it.

## The gate

1. **Name the command** that would prove the claim (table below).
2. **Run it**, complete, not a subset.
3. **Read the output**: exit code, counts, warnings.
4. **Say what it showed.** If it did not prove the claim, report the real state.
5. **If it cannot run, say so** and name what would settle it.

## What proves what in this repository

**The toolchain does not exist yet.** `docs/proposals/toolchain-scaffold.md`
plans it: these commands exist only once its third pull request has merged.
Until then, the only checks for a change are `git diff` and reading it, and a
report must say exactly that.

| Claim | Proved by, once the scaffold exists | Not proved by |
|---|---|---|
| The lockfile is in step | `uv sync --locked --all-groups` | `uv sync` without `--locked` |
| Lint is clean | `uv run ruff check` | an editor |
| Formatting is clean | `uv run ruff format --check .` | `ruff check` |
| Types are clean | `uv run mypy` | tests passing |
| Tests pass and coverage holds | `uv run coverage run -m pytest`, then `uv run coverage report` against the floor `pyproject.toml` sets | `pytest` alone |
| CI is green | `gh api repos/1dardo1/devtools-rag-retrieval/commits/<head sha>/check-runs` on the **current** head | an earlier head |
| The contracts package is the one pinned | the tag in `[tool.uv.sources]` and `uv.lock` (never `v0.2.0`) | an import that happens to work |
| A subagent finished its task | `git diff` of its branch and the checks above, run by you | its report |

## Traps specific to this container

- **Python 3.14.0rc2 cannot import Pydantic**, so `rag_contracts` cannot be
  imported on it. Install a final 3.14 with `uvx uv@0.12.10 python install 3.14`
  and point `UV_PYTHON` at it.
- **There is no Docker daemon.** Anything that needs a Qdrant or Redis container
  cannot run here. Report it as "not run here; CI decides".
- **No test may call a paid API** (an LLM or a hosted embedding model). A green
  suite that spent money, or that passed because a provider happened to answer,
  proves nothing reproducible.

## Red flags: stop and verify

- "should pass", "probably", "looks right", "seems fine";
- "Done", "Fixed", "All green" before the command ran in this turn;
- quoting a subagent's report as your own result;
- a retrieval quality claim ("answers are better") without the evaluation that
  `docs/ARCHITECTURE.md` Phase 11 defines. Until it exists, say that it does not.

## Source

Adapted for this repository from `verification-before-completion` in
[obra/superpowers](https://github.com/obra/superpowers) at commit `22f0b46`,
under the MIT licence in `LICENSE` beside this file
(Copyright (c) 2025 Jesse Vincent).
