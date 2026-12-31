# 2. The toolchain is ingestion's, and only the differences are recorded

- **Status:** Accepted
- **Last revised:** 2026-12-31

## Context

This repository had no toolchain. `docs/proposals/toolchain-scaffold.md`
planned one, and Carlos approved its third, fourth and fifth pull requests on
2026-11-27: the four development dependencies, the CI workflow, and the pinned
contracts dependency. This record holds the proposal's decisions 1 to 4 and 6,
and, since the fifth pull request, decision 5 (below).

Ingestion's `CLAUDE.md` and contracts' `CLAUDE.md` both say the toolchain follows
ingestion's unless an ADR says otherwise. Contracts ADR 0006 is the precedent: it
names only the differences.

## Options considered

- **Choose the tools afresh.** Rejected: two repositories under two linters are
  two standards, and the gap shows up as a review comment in one and not the
  other.
- **Copy ingestion's toolchain whole**, PostgreSQL, Alembic, FastAPI, Docker and
  the integration marker included. Rejected: this repository has none of what
  those serve, and a dependency nothing imports is a liability.
- **Lock whatever `uv lock` resolves.** Rejected: on 2026-11-27 it resolved
  `ruff` 0.17.6 and `pytest` 9.2.0, so retrieval would have checked code under
  rules the other two repositories do not apply.
- **Ingestion's toolchain, minus what has nothing to serve, at its locked
  versions.** Chosen.

## Decision

Everything not named below follows ingestion ADRs 0002 to 0006, 0008 and 0024:
Python 3.14, `uv`, hatchling, the same 23 `ruff` rule families, `mypy --strict`
over `src`, `tests`, `tools` and `evaluation`, `pytest` with `--strict-markers`, and
`coverage run -m pytest` with branches measured.

### Versions

The development group began as `coverage`, `mypy`, `pytest` and `ruff`, with
ingestion's floors. `testcontainers` (ADRs 0010 and 0012) and `httpx`, for FastAPI's
`TestClient`, came later, and `ragas` has a group of its own (ADR 0016). `uv.lock`
fixes the first four at the versions ingestion locks: `ruff` 0.16.5, `mypy` 2.3.1, `pytest`
9.1.1, `coverage` 7.16.1, and the same versions for their transitive dependencies.
One exception: `ast-serialize`, which `mypy` pulls in, is 0.13.1 here and in
contracts but 0.8.0 in ingestion. `uv` itself is pinned to 0.12.10.

### What is not copied from ingestion

| Ingestion has | Here | Why |
|---|---|---|
| `alembic`, `psycopg`, migrations | Nothing | No relational store (`docs/ARCHITECTURE.md` §3) |
| `httpx2` | `httpx` | `fastapi`, `uvicorn` and `pydantic-settings` arrived with Phase 9, at ingestion's floors |
| `testcontainers` with PostgreSQL and Redis | With Redis and Qdrant | What the adapters here talk to. The `integration` marker is the same |
| Compose with PostgreSQL, Redis and a relay | Compose with the app and Qdrant | What this service runs with. Its image and `render.yaml` follow ingestion's |
| `D107` ignored | Not ignored | The domain's exceptions document their `__init__`, so no exemption was needed. `ARG001`/`ARG002` are ignored in tests, as in ingestion, since the first `Protocol` fakes |
| Coverage floor 99 | Floor 100 | Below |

### Python 3.14 is not open

`rag_contracts` declares `requires-python = ">=3.14"`, so this service cannot run
anything older without a contracts release first.

### The contracts package is a Git dependency pinned by tag

`rag_contracts` is declared as `dependencies = ["devtools-rag-contracts"]` and
sourced in `[tool.uv.sources]` from
`https://github.com/1dardo1/devtools-rag-contracts` at **tag `v0.4.0`**, which has
the indexing result events (first pinned at `v0.3.0`), the way ingestion declares
it (its ADR 0026) and the way contracts ADR 0008 says a service pins it. **Never
`v0.2.0`**: it has no `py.typed`, so `mypy --strict` refuses the import. Moving to
a newer release is a change of the tag, in a pull request of its own.

It arrived in its own pull request, after CI, so that a failure had one possible
cause. `tests/unit/test_contracts_dependency.py` imports `DocumentIngested` from
`rag_contracts.events` and checks that the distribution is installed and ships
`py.typed`. Nothing here restates a field of the event (principle 6).

`ubuntu-latest` has `git`, which `uv` needs for a Git dependency, so the CI
workflow did not change. Pydantic (`2.14.4` today) is a transitive dependency
through contracts, whose range is `>=2.13.5,<3`; retrieval declares no Pydantic
of its own, although it now imports it. The lockfile gained only the new packages'
lines: `devtools-rag-contracts`, `pydantic`, `pydantic-core`, `annotated-types`
and `typing-inspection`. Nothing already locked moved.

**Rejected: pinning a branch or a commit, or copying the schema in.** A branch
moves and a commit cannot be read (contracts ADR 0008); a copy defeats the split.

### Coverage floor 100

Over a package with no statements, 100 was what the suite reached. The floor is
the measured number rounded down, as ingestion ADR 0024 set, and it is still 100.
The integration tests need Docker, so without it a local report falls short and
only CI's number counts.

### CI: `Lint, types, tests`, two container jobs and no package step

The checks are one job, like the other two repositories (ingestion ADR 0008). It runs on pushes
to `main` and every pull request, reads the repository only, and pins every
action to a commit. It installs with `uv sync --locked --all-groups`, then runs
lint, format, types, the tests under `coverage`, and two coverage reports. Every
check after the first runs even if an earlier one failed.

There is no package step, unlike contracts, which is a library its consumers
build from source. Retrieval is a service, and the job `Image builds and starts`
is what proves the build: it starts the container with dummy settings and asks
`/health`. A third job, `Compose starts the stack`, does the same through
`compose.yaml`. Neither calls a provider, so neither shows that a question can be
answered.

Whether the job is a required check is set in the `main` ruleset in GitHub, not
here, and only after the job has run once.

## Consequences

**Positive.** The three repositories check code under one standard, at one set
of versions, so a review comment means the same thing in each.

**Negative: a floor of 100 leaves no margin.** It was set when there was nothing to
miss. A module keeps it or lowers it in a pull request that says why. Since
the floor is compared unrounded, a floor equal to the displayed number can fail.

**Negative: the image job imports only what starting the API imports.** A module
the build leaves out that only the consumer uses would pass it.

**Negative: pinning to ingestion's versions makes upgrades a three-repository
change.** A tool upgrade is a deliberate pull request in each, paired by hand.

**Negative: `ast-serialize` already differs between ingestion and contracts.**
Pinning to "ingestion's versions" is therefore only true for the tools and most
of their dependencies.
