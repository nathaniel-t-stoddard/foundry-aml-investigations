# syntax=docker/dockerfile:1.7
# Backend image: Ontology emulator API, the local Foundry pipeline runner and the seeder.
# Built from the repository root (it needs foundry/ and data/generators/ as well as backend/).

FROM ghcr.io/astral-sh/uv:0.13.15 AS uv

FROM python:3.12-slim AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
# Dependencies first (cached until the lockfile changes), then the workspace sources.
COPY pyproject.toml uv.lock ./
COPY backend/pyproject.toml backend/
COPY foundry/foundry-local/pyproject.toml foundry/foundry-local/
COPY foundry/transforms-python/pyproject.toml foundry/transforms-python/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-workspace --package aml-api
COPY foundry/foundry-local foundry/foundry-local
COPY foundry/transforms-python foundry/transforms-python
COPY foundry/ontology foundry/ontology
COPY data/generators data/generators
COPY backend backend
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package aml-api \
 && find /app -name tests -type d -prune -exec rm -rf {} + \
 && rm -rf /app/backend/fixtures/golden/*.md

FROM python:3.12-slim
# Pick up Debian security fixes released after the base image was built.
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin app \
 && mkdir -p /app/data/foundry /app/data/raw && chown -R app:app /app
WORKDIR /app
COPY --from=build --chown=app:app /app /app
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER app
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --retries=5 \
  CMD python -c "import urllib.request,sys; urllib.request.urlopen('http://localhost:8000/health', timeout=2)" || exit 1
CMD ["uvicorn", "app.main:app", "--app-dir", "/app/backend", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
