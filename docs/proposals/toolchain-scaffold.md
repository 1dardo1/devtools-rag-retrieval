# Proposal: the retrieval repository's toolchain scaffold

- **Status:** Done. Its five pull requests are merged. Carlos approved the third,
  fourth and fifth on 2026-11-27; decisions 1 to 6 are recorded in ADR 0002. The text
  below describes the repository before them.
- **Scope:** what the scaffold contains, how it differs from the ingestion
  service's toolchain, how it consumes `rag_contracts`, and in which pull
  requests it lands. `ARCHITECTURE.md` §5 Phase 0 gives the reason it comes
  first: "every later phase depends on this toolchain being enforced from commit
  one. Adding strict typing later means fixing hundreds of errors at once."
- **Sources.** Every claim about existing tooling cites a file. Ingestion's
  configuration is quoted from `devtools-rag-contracts/docs/TOOLCHAIN-REFERENCE.md`
  ("the reference" below), a snapshot of ingestion `main` on 2026-10-28, and was
  re-checked against ingestion's `pyproject.toml` and `uv.lock` on 2026-11-26.
  The best precedent is contracts ADR 0006. ADR numbers without a repository are
  contracts'. Anything labelled **guess** was not measured.
- **Once approved,** the decisions marked *ADR* become records in `docs/adr/`,
  and the rest become the pull requests in §9.

## What is being built

The repository today holds `LICENSE` and a one-line `README.md`. The scaffold
makes it an installable Python package, `rag_retrieval`, with a locked
dependency set, lint, strict types, a test suite, a coverage floor and one CI
job, so that Phase 8 (the retrieval domain) lands in a repository that already
verifies it. **The package holds no domain, no adapter and no runtime
dependency.** It is the same shape contracts ADR 0006 gave the contracts package
before its first schema.

## Decisions

### 1. Follow ingestion's toolchain, and record the differences (ADR)

Python 3.14, `uv`, `hatchling`, `ruff`, `mypy --strict` and `pytest` with
`coverage`, at the versions ingestion locks. Ingestion `CLAUDE.md` and contracts
`CLAUDE.md` both say the toolchain follows ingestion's unless an ADR says
otherwise, so the retrieval ADR is written as contracts ADR 0006 was: it names
only the differences, and everything it does not name follows ingestion ADRs
0002 to 0006, 0008 and 0024 (the reference, §1 to §9).

**Rejected: choosing the tools afresh.** Two repositories under two linters are
two standards, and the gap shows up as a review comment in one and not the other
(contracts ADR 0006, "Versions of the development tools").

### 2. What the scaffold contains

| File | Content | Source |
|---|---|---|
| `pyproject.toml` | Distribution `devtools-rag-retrieval`, `requires-python = ">=3.14"`, **no runtime dependencies**, a `dev` group, hatchling with `packages = ["src/rag_retrieval"]`, and the ruff, mypy, pytest and coverage tables | Reference §3 to §8 |
| `.python-version` | `3.14` | Reference §1 |
| `uv.lock` | Committed; fixes the development tools | Contracts ADR 0006; ingestion ADR 0008 |
| `src/rag_retrieval/__init__.py` | A docstring, and nothing else | Ingestion `tests/unit/test_package_imports.py` requires one |
| `src/rag_retrieval/py.typed` | Empty marker | Decision 3 |
| `tests/unit/test_package_imports.py` | The trivial test: the package imports and documents itself | Ingestion's first test; Phase 0's "one trivial test" |
| `.gitignore`, `.gitattributes` | Ingestion's lists, unchanged | Reference §10 |
| `.github/workflows/ci.yml` | One job, `Lint, types, tests` | Decision 6 |
| `.github/pull_request_template.md` | A copy of ingestion's | Reference §11 |
| `CLAUDE.md` | Written for this repository, in the shape of the other two | Decision 7 |
| `docs/COLLABORATION.md`, `docs/ARCHITECTURE.md` | Copies, with the header | Decision 8 |
| `docs/adr/0001-*.md`, `docs/adr/0002-*.md` | Decision 9 | Contracts ADR 0001 |

**Tool versions.** `ruff` 0.16.5, `mypy` 2.3.1, `pytest` 9.1.1 and `coverage`
7.16.1, the versions both `uv.lock` files resolve today. Declared floors are
ingestion's: `coverage>=7.16.1`, `mypy>=2.3.1`, `pytest>=8.4.2`, `ruff>=0.16.5`.
The dev group is these four and nothing else: no `httpx2` (it serves Starlette's
`TestClient`, and there is no app), no `testcontainers` (no container yet).

**Rejected: whatever `uv lock` resolves.** It gave `ruff` 0.17.3 on 2026-10-28
(contracts ADR 0006). Upgrading a tool is a deliberate change in all three
repositories.

**Dependencies, as approval requests (`COLLABORATION.md` §4).** The scaffold
adds four, all dev-only: `coverage`, `mypy`, `pytest`, `ruff`. Carlos approves
the list in the first toolchain pull request. Every other dependency, including
`devtools-rag-contracts` (decision 5), waits for the phase that imports it.

### 3. Differences from ingestion, one by one (ADR)

Each row is a line of ingestion's toolchain that this scaffold does not copy.

| Ingestion has | Retrieval's scaffold | Why |
|---|---|---|
| `alembic`, `psycopg`, `migrate.yml`, `alembic.ini` | None | Retrieval has no relational store (`ARCHITECTURE.md` §3: "PostgreSQL (ingestion only)") |
| `fastapi`, `uvicorn`, `pydantic-settings`, `httpx2` | None yet | There is no app until Phase 9 ("FastAPI query endpoint"); declare what you import (ingestion `pyproject.toml`, comment) |
| `testcontainers[postgres]`, the `integration` marker, `-m "not integration"` | None yet | No container exists. A marker no test uses is a promise nobody checked. The scaffold keeps `addopts = "--strict-markers"` so a typo is still an error; the marker is declared by the first test that needs it (**guess:** Phase 9, the Qdrant and Redis adapters) |
| `Dockerfile`, `compose.yaml`, `render.yaml`, `image` and `compose` jobs, `.dockerignore` | None | Containerisation is Phase 10, deployment Phase 12 |
| `qdrant-client`, a Redis client, an embedding library, an LLM client | None | They belong to the phases that write the adapters (Phases 8 and 9). **Qdrant and the Redis consumer are not in the scaffold** |
| `D107` ignored | Not ignored | Ingestion's reason is domain exceptions with one-line `__init__`s; retrieval has none yet (contracts ADR 0006 made the same call) |
| `ARG001`/`ARG002` ignored in tests | Not ignored yet | Ingestion's reason is `Protocol` fakes. Retrieval will have them (`Chunker`, `EmbeddingProvider`, `VectorStore`, `LLMClient`, `ARCHITECTURE.md` Phase 8), so **the pull request that adds the first fake adds the exemption**, with the reason, rather than the scaffold adding it ahead of need |
| `coverage` floor 99, measured with Docker | Floor **100** | See decision 4 |
| A hand-patched `uv.lock` | Not needed at the scaffold | See decision 5 |

`D105`, and `S101` and `D` in `tests/**`, are kept with ingestion's reasons
(reference §4). `ruff` stays at 23 rule families, `mypy` at `strict = true` over
`src` and `tests` with `mypy_path = "src"` and the four error codes (reference
§4, §5).

**Kept on purpose:** `requires-python = ">=3.14"`, the hatchling `packages` line
(the reference §3 trap: it would otherwise look for `src/devtools_rag_retrieval`),
`license = { file = "LICENSE" }` (trap 3; this repository has one) and `uv` 0.12.10.

**Why Python 3.14 is not open for debate here.** `rag_contracts` declares
`requires-python = ">=3.14"` (`devtools-rag-contracts/pyproject.toml`), so a
retrieval service on an older interpreter cannot install it. Moving would take a
contracts release first. **Guess, and a risk to note now:** Phase 9 names "hosted
and local" embedding implementations, and a local model library may lag 3.14
wheels. Nobody has checked. That is a question for the Phase 9 proposal, which
can still choose a hosted implementation; the scaffold does not need the answer.

### 4. Coverage: `coverage run -m pytest`, floor 100 (ADR)

The same command as ingestion (ingestion ADR 0024): `coverage` directly,
branches measured, the floor is what CI measured rounded down. Over a package
with no statements that is 100, the number contracts started at.

**Consequence, stated so it is not a surprise:** a floor of 100 holds today
because there is nothing to miss. The first real module either keeps it or
lowers it in a pull request that says why, never with a `pragma`. Trap 5 applies
from then on: the floor is compared unrounded, so a floor equal to the displayed
number can fail.

**Rejected: copying ingestion's 99** (another suite's measurement), and **no floor
until there is code** (the floor is cheapest to set when it cannot fail).

**There is no integration half yet**, so a local report is the number CI
enforces (contracts `CLAUDE.md` says the same of its repository). Trap 6, the
Docker-dependent gap, arrives with the first container test, and that pull
request must say how a local report is read then.

### 5. Consuming `rag_contracts`: a pinned Git dependency, in its own pull request, never `v0.2.0` (needs approval, ADR)

The dependency is declared as ingestion declares it (ingestion `pyproject.toml`
and its ADR 0026), at the tag contracts ADR 0008 asks services to pin by:

```toml
dependencies = ["devtools-rag-contracts"]

[tool.uv.sources]
devtools-rag-contracts = { git = "https://github.com/1dardo1/devtools-rag-contracts", tag = "v0.3.0" }
```

**`v0.3.0` and never `v0.2.0`.** `v0.2.0` has no `py.typed`, so `mypy --strict`
refuses the import, and its `source_url` pattern is stricter than ingestion's
rule (contracts `CLAUDE.md`, "Current phase"; contracts ADR 0006).

**It is not part of the first toolchain pull request.** It is a separate pull
request after CI is green, for two reasons.

1. **Contracts ADR 0006 rejected "Pydantic now"** for a package that did not yet
   import it: "a dependency nothing imports, and a second concern in this
   change". The same rule applies. The scaffold's own question is whether the
   toolchain works; the dependency's question is whether the Git pin resolves,
   type-checks and installs on a clean runner.
2. **The Git dependency is where this toolchain is least proven.** It needs
   `git` on the runner (`ubuntu-latest` has it; ingestion's `Dockerfile` needed
   it added to the build stage, reference trap 3 and ingestion `CLAUDE.md`), it
   needs `py.typed` to be honoured, and it drags in `pydantic`, whose range
   (`>=2.13.5,<3`, `devtools-rag-contracts/pyproject.toml`) retrieval's own
   declaration must admit. Isolating it means a failure has one possible cause.

That pull request adds one test importing `DocumentIngested` from
`rag_contracts.events`, which satisfies "declare what you import" and is the
only thing retrieval is known to need from the package (the event it consumes,
`ARCHITECTURE.md` §2 and §5 Phase 9). It adds no schema, no copy of a field and
no consumer: principle 6 forbids copying an event schema into a service
(`ARCHITECTURE.md` §4).

**The lockfile.** Ingestion's note about hand-patching `uv.lock` is **specific
to its dependency set**: a full relock drops `greenlet` wheels that SQLAlchemy
never requests on s390x and riscv64, and `greenlet` arrives via `alembic` and
SQLAlchemy (reference §12, trap 2). Retrieval has neither, so **the scaffold's
first lockfile is a plain `uv lock`, and the problem is not expected there. This
is a guess**: whether a future dependency, Qdrant's client or an embedding
runtime, triggers the same kind of pruning is unknown. The rule to carry over is
ingestion's: when a pull request changes the lockfile, read the diff, and if
lines unrelated to the change moved, add only the new package's lines by hand
and check with `uv sync --locked`. The contracts-dependency pull request is the
first test of it.

**Rejected: pinning a branch or a commit, or copying the schema in.** Contracts
ADR 0008 (a branch moves, a commit cannot be read) and `ARCHITECTURE.md` §4
principle 6.

**Release order.** ADR 0008 rolls an incompatible change out consumers first, so
retrieval must accept both versions before ingestion switches. That is a reason
for an enforced CI before this repository holds any consumer code.

### 6. CI: one job, `Lint, types, tests`, no package step (needs approval, ADR)

The `checks` job as the reference §9 gives it and contracts' `ci.yml` has it:
triggers on `push` to `main` and every `pull_request`, `permissions: contents:
read`, the `concurrency` group, `astral-sh/setup-uv` pinned to a commit with
`version: "0.12.10"`, `uv sync --locked --all-groups`, then `ruff check`,
`ruff format --check .`, `mypy`, `coverage run -m pytest` and the two
`coverage report` steps, `!cancelled()` on every check after the first (trap 4:
independent checks use it, sequences do not). Actions are pinned to the commits
the other two repositories use (read from their files, not checked against GitHub).

**This touches CI, so it is an approval request (`COLLABORATION.md` §4).** The
workflow file is the whole request, and it is its own pull request (§9).

**Differences from the other two repositories' CI:**

- **No `image`, `compose` or `migrate` workflow.** Nothing to build or migrate.
- **No package step.** Contracts has one because it is a library its consumers
  build from source (contracts ADR 0006). Retrieval is a service. Ingestion has
  none and relies on its `image` job, which installs the built distribution; the
  gap that step closes (an editable install cannot see a module the build leaves
  out) is real for retrieval too. **Recommendation: accept the gap until Phase 10
  adds an image job, which closes it the way it does for ingestion**, and say so
  in the ADR. If Carlos would rather close it now, contracts' step is about 25
  lines of YAML.

**Rejected: several jobs.** Each would pay the `uv` setup for seconds of work
(ingestion ADR 0008).

**Required status check.** Whether `Lint, types, tests` is required is set in the
`main` ruleset in GitHub's interface, not in the repository (ingestion `CLAUDE.md`;
contracts `CLAUDE.md`). It can only be required after the job has run once, so
**Carlos sets the ruleset after the CI pull request's first run, and I cannot
verify its state from here.** Until then nothing technical stops a push to
`main`; `COLLABORATION.md` §3 step 4 is the only rule.

### 7. `CLAUDE.md` first, and no agent tooling yet

A `CLAUDE.md` in the shape of the other two: read-first list, what the repository
is and is not, what is fixed and where, rules specific to this repository, a
"Current phase" section, and the "keep this section current" line. It is the
first thing a new session reads, so it lands in the first pull request.

Its "is not" list is the point: **retrieval must not call ingestion's HTTP API
or read its database** (ingestion `CLAUDE.md` states the mirror image).

> **Corrected 2026-12-12 (`COLLABORATION.md` §8).** Contracts ADR 0010 narrows
> the first half. Retrieval may call **exactly one route** on ingestion,
> `GET /documents/{document_id}/content`, to fetch a document's bytes, and
> nothing else. It still never reads ingestion's database, and it still defines
> no event shapes. The route does not exist in ingestion yet, so nothing calls
> it today. The text above is what was proposed on 2026-11-26.

It adopts
ingestion's rules that `ARCHITECTURE.md` §4 makes system-wide: ports are
`Protocol`, the domain imports nothing external. It does **not** assert
ingestion's "synchronous ports" rule: ingestion ADR 0007 decided that for a
threadpool-backed write path, and whether it carries over to a query path is a
Phase 8 question (**guess:** it may).

**The `.claude/` directory (hooks, `boundary-reviewer`, `transaction-reviewer`,
`pre-pr-check`) is not in the scaffold.** Ingestion's hooks run `ruff`, `mypy`
and the unit tests, and refuse work on `main` (ingestion `CLAUDE.md`); they are
portable in principle, but `transaction-reviewer` and `new-migration` describe
PostgreSQL, which retrieval does not have. Agent tooling is configuration, so it
needs its own proposal after CI exists. Left to its own proposal (see "What this does NOT include").

**Rejected: copying `.claude/` wholesale.** Two of its three agents and one of its
three skills are about transactions and migrations.

### 8. The copies of `COLLABORATION.md` and `ARCHITECTURE.md` (ADR)

Copied from `devtools-rag-ingestion/docs/`, with an eight-line header as in the
contracts repository, and kept identical to the source after it. Today both
copies in contracts are identical to ingestion's after the header (checked on
2026-11-26 with the `diff` the header prescribes).

The header's check, for this repository (it assumes the three clones sit side by
side, as the contracts header does):

```bash
diff <(tail -n +9 docs/COLLABORATION.md) ../devtools-rag-ingestion/docs/COLLABORATION.md
diff <(tail -n +9 docs/ARCHITECTURE.md) ../devtools-rag-ingestion/docs/ARCHITECTURE.md
```

**Two things change in the header's wording, not in the body.** It says "both
repositories carry it", which becomes false with a third copy; and the
consequence is that a change to either file is now a change to **three**
repositories, in three pull requests (the contracts history already shows the
pairing, for example "docs: follow ingestion's ARCHITECTURE.md (ADR 0027)").
Updating the header in the other two copies is a change to those repositories,
so it is **not** part of this work; the retrieval header states the truth for
itself ("all three repositories carry it") and the question of editing the
other two is below.

**Rejected: linking to the ingestion copy instead of copying.** Contracts ADR
0001 rejected copying system-wide *records*, because the check multiplies. These
two files are the exception it names: the working agreement overrides an agent's
defaults and must be readable in the clone the agent is working in. A link that
only resolves with another repository checked out is the failure ingestion's
README had (ingestion `CLAUDE.md`, 7.3).

**Rejected: a shared Git submodule for the two files.** A fourth moving part and
a checkout step in CI, to solve drift the `diff` already detects.

### 9. Order across pull requests

Each one concern, each under 400 lines of diff (`COLLABORATION.md` §5). **Line
counts are estimates**: `COLLABORATION.md` is 172 lines in the contracts copy
and `ARCHITECTURE.md` 237, so together with their headers they exceed 400 in one
pull request, which is why they are split.

| # | Branch | Content | Approval needed |
|---|---|---|---|
| 1 | `docs/working-agreement` | `docs/COLLABORATION.md` copy, `.github/pull_request_template.md`, `CLAUDE.md`, README status | `CLAUDE.md` wording |
| 2 | `docs/architecture-and-adrs` | `docs/ARCHITECTURE.md` copy, ADR 0001 (how decisions are recorded here, as contracts ADR 0001 for this repository's own) | The ADR |
| 3 | `chore/toolchain-scaffold` | `pyproject.toml`, `.python-version`, `uv.lock`, `.gitignore`, `.gitattributes`, `src/rag_retrieval/` with `py.typed`, the trivial test, ADR 0002 (this proposal's decisions 1 to 4 and 6) | **Four dev dependencies** |
| 4 | `chore/ci` | `.github/workflows/ci.yml` | **Touches CI** |
| 5 | `chore/contracts-dependency` | The pinned Git dependency, one import test, lockfile lines | **A dependency** (Carlos approves the tag) |

After #4's first run, **Carlos sets the `main` ruleset** (decision 6).

**Why this order.** The working agreement first: every later pull request is
reviewed under it. The toolchain before CI, because `uv sync --locked` on a
repository with no lockfile fails for a reason that says nothing. CI before the
dependency, so the one risky change is the first a clean machine checks. If the
toolchain pull request passes 400 lines, `uv.lock` is the cause, and the pull
request says so rather than splitting generated output.

**Rejected: one pull request for the whole scaffold.** It carries three
approval requests that would be rubber-stamped together.

**Rejected: CI before the toolchain.** A first run with nothing to run tests
nothing. Ingestion's first red `image` run was informative because the job
tested something new (ingestion `CLAUDE.md`, ADR 0020).

### 10. The ADRs (ADR)

- **ADR 0001, how decisions are recorded here:** ingestion ADR 0001's rules apply
  unchanged; numbering is per repository; a decision binding more than one
  repository goes in contracts (contracts ADR 0001). Short: it points at two records.
- **ADR 0002, the retrieval toolchain:** decisions 1 to 4 and 6, written like
  contracts ADR 0006. Decision 5 is added by the pull request that adds the
  dependency.

## Alternatives for the scaffold as a whole

### Copy the ingestion repository wholesale and delete (rejected)

It looks fastest: `rag_ingestion` becomes `rag_retrieval` and Alembic, Docker and
the domain are deleted. Rejected because what the scaffold needs from ingestion
is a set of configuration blocks, and the reference already extracts them
verbatim (§3 to §9). The rest would arrive as residue: ingestion's ADRs, whose
numbers collide with this repository's numbering (contracts ADR 0001: numbering
is per repository), a `CLAUDE.md` describing an outbox, hooks and agents about
transactions, a lockfile whose 49 packages (reference §2) the first
`uv sync --locked` would have to be argued out of, and a git history that is
someone else's. A deletion pass is a diff of the whole repository, so nothing in it can be
reviewed (`COLLABORATION.md` §7, silent scope creep).

### A GitHub template repository shared by the three (rejected)

A template copies once and does not sync. The three repositories already differ
in exactly the places a template would fix (ingestion has Alembic and an image
job, contracts has a package step, retrieval will have Qdrant), so the shared
part is the tool configuration, which is roughly one `pyproject.toml` table
block and one CI job, and which must be *kept* in step, not merely started in
step. A template does nothing for that, and costs a fourth repository to
maintain. It also arrives after two of the three repositories exist, so it would
serve one use. **Guess:** if more services are expected, a template earns its
place; this system has three repositories by design (contracts ADR 0002).
The accepted cost is contracts ADR 0006's: tool upgrades are paired across
repositories, by hand, deliberately.

### A monorepo with shared tooling (rejected, and it is the strongest alternative)

One repository would remove the paired upgrades, the three-way copy of the
working agreement and the Git-tag pin for the shared package, and a `uv`
workspace is a plausible fit (**guess:** not evaluated here). Rejected for this
proposal because it reopens a decision that is already made and built:
contracts ADR 0002 chose three repositories, ingestion is public with CI, a
ruleset and a `v0.3.0` tag that it pins, and contracts ADR 0008's policy
(consumers first, pinned by tag) depends on the repositories releasing
independently. Note that `ARCHITECTURE.md` §2 says the split's justification is
"independent deployment and scaling, not repository count", so a monorepo would
not necessarily violate it; it would still move the working repositories and
rewrite two ADRs. If Carlos wants it, it is its own proposal, and it should
precede this one, because it would make most of this one unnecessary.

## What this does NOT include

- **Any domain code, port, use case or adapter.** Phase 8 is the retrieval
  domain; the scaffold's `src/rag_retrieval/` is one docstring and `py.typed`.
- **Qdrant, a Redis client, an embedding library, an LLM client, FastAPI,
  `pydantic-settings`, `testcontainers`.** Each arrives with the phase that
  imports it, as its own approval request.
- **The Redis Streams consumer, its consumer group or its idempotency design**
  (`ARCHITECTURE.md` §4 principle 7, Phase 9).
- **The two gaps `docs/EVENT-INVENTORY.md` names** (fetching a document's content
  and reporting indexing back). They are contracts proposals and block consuming
  anything, not scaffolding.
- **A `Dockerfile`, compose stack, `render.yaml` or deployment** (Phases 10 to 12),
  and with them the `image` job and the package step's replacement.
- **`.claude/` hooks, agents and skills**, and any `docs/ROADMAP.md`,
  `OPEN-DECISIONS.md` or `BUILD-PLAN.md` for retrieval.
- **Secrets, `.env.example`, environment variables and configuration.** There is
  nothing to configure yet; ingestion's secret guard test arrives with the first
  credential (ingestion ADR 0022).
- **Editing the headers of the other two repositories' copies.**
- **Setting the GitHub ruleset.** That is Carlos's, in GitHub's interface.

## Test plan

- **Pull request 3:** `uv sync --locked --all-groups`, `ruff check`,
  `ruff format --check .`, `mypy`, `coverage run -m pytest`, `coverage report`,
  all via `uv run`; then `uv build` and a look inside the wheel for
  `rag_retrieval/py.typed` (traps 3 and 7). There is no integration half, so the
  local report is complete.
- **Pull request 4:** its first CI run is the test, and the job's name must match
  what the ruleset requires.
- **Pull request 5:** `uv sync --locked` on a clean clone, `mypy` accepts the
  import (the `py.typed` check, contracts ADR 0006), and `git diff uv.lock`
  shows only the new packages.

## Why this way (teaching notes)

- **A scaffold is a walking skeleton.** Look up "walking skeleton" (Alistair
  Cockburn): the thinnest thing that exercises the whole build and check path
  end to end before there is behaviour to protect. The C# analogue is creating a
  solution with `Directory.Build.props` (analyzers on, warnings as errors) and
  one passing test before the first class.
- **`mypy --strict` from the first commit is a ratchet.** Turning on
  `<Nullable>enable</Nullable>` in a .NET project with 500 files is the same pain.
- **`uv.lock` is a lockfile, and `--locked` is a CI check on it.** The analogue
  is `packages.lock.json` with `RestoreLockedMode`, or Gradle's dependency
  locking: the build fails rather than re-resolving when the manifest and lock
  disagree.
- **A Git dependency pinned by tag is a package reference to a private feed
  without the feed.** It is how `devtools-rag-contracts` is `PackageReference`d
  without a NuGet server (contracts ADR 0008). What it makes easy: no
  publishing pipeline. What it makes hard: every consumer needs `git` at build
  time, and there is no index to search.
- **Copying configuration versus sharing it** is the trade-off behind the rejected
  template and monorepo. Copying decouples releases and lets repositories drift;
  sharing aligns them and couples their releases. This system chose independent
  releases (contracts ADR 0002, 0008), so it pays by pairing tool upgrades by hand.

## Questions for the reviewer

1. **Approve the five pull requests and their order (§9)?** In particular, is it
   acceptable that the contracts dependency waits for its own pull request after
   CI (decision 5), rather than being in the scaffold?
2. **Approve the four dev dependencies and the locked versions (§2)?** They are
   the versions both other lockfiles resolve today.
3. **Package step in CI now, or at Phase 10 (decision 6)?** My recommendation
   is Phase 10, accepting the editable-install gap until the image job. This is
   your decision because it touches CI.
4. **Coverage floor 100 over an empty package (decision 4)?** The alternative is
   no floor until Phase 8; I recommend 100.
5. **Header wording of the `ARCHITECTURE.md` and `COLLABORATION.md` copies.** The
   retrieval copy will say three repositories carry it. Should the contracts and
   ingestion headers be corrected too, in their own pull requests? Not done here.
6. **The ruleset on `main`.** Please set the required check after pull request 4
   runs. I cannot see GitHub's settings from this environment.
7. **Is the first ADR "how decisions are recorded" (0001) and the toolchain 0002,
   or just the toolchain as 0001?** I chose the former to match contracts
   (ADRs 0001 and 0006), at the cost of a short record that mostly points at two
   others.
8. **Monorepo.** Do you want this reconsidered before the scaffold? If yes, stop
   here; if no, it stays rejected.
