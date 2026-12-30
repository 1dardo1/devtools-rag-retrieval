# The query API's image. Two stages, as ingestion's (its ADR 0019): `uv` and
# `git` are only in the first.
FROM python:3.14-slim AS build

# `uv` needs `git` for the contracts package, which is a Git dependency.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates git \
    && rm -rf /var/lib/apt/lists/*

# The version CI pins.
COPY --from=ghcr.io/astral-sh/uv:0.12.10 /uv /usr/local/bin/uv

ENV UV_LINK_MODE=copy
ENV UV_PYTHON_DOWNLOADS=never
ENV UV_PROJECT_ENVIRONMENT=/app/.venv

WORKDIR /app

# The dependencies first, so that a change to the code reuses their layer.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

# Every file `pyproject.toml` points at has to be here.
COPY README.md LICENSE ./
COPY src/ ./src/
RUN uv sync --locked --no-dev

FROM python:3.14-slim AS runtime

RUN useradd --system --no-create-home --shell /usr/sbin/nologin retrieval

ENV PATH=/app/.venv/bin:$PATH
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

COPY --from=build --chown=retrieval:retrieval /app /app

USER retrieval

EXPOSE 8000

# One process: the question limits are held in memory (ADR 0014).
CMD ["python", "-m", "rag_retrieval.main", "--host", "0.0.0.0", "--port", "8000"]
