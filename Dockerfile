FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
COPY alembic.ini ./
COPY config ./config
COPY migrations ./migrations
COPY scripts ./scripts
COPY src ./src
COPY tests/fixtures/golden ./tests/fixtures/golden

RUN pip install --no-cache-dir uv \
    && uv sync --frozen --all-extras

ENV PATH="/app/.venv/bin:$PATH"
