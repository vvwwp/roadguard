.DEFAULT_GOAL := test

.PHONY: install lint format-check test compose-config m0-live

install:
	uv sync --extra dev

lint:
	uv run ruff check src tests
	uv run mypy src/roadguard

format-check:
	uv run ruff format --check src tests

test:
	TMPDIR=/tmp uv run pytest

compose-config:
	docker compose config

m0-live:
	TMPDIR=/tmp ROADGUARD_LIVE=1 uv run pytest tests/integration/test_live_m0.py -q
