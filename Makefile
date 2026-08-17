.DEFAULT_GOAL := test

.PHONY: install lint format-check test compose-config m0-live db-migrate m1-integration m1-real m2-integration m2-real m3-integration m4-integration m5-integration m6-integration m6-up m6-smoke m6-down m6-logs

install:
	uv sync --all-extras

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

db-migrate:
	uv run alembic upgrade head

m1-integration:
	TMPDIR=/tmp ROADGUARD_DB_TEST=1 uv run pytest tests/integration/test_m1_postgis.py -q

m1-real:
	TMPDIR=/tmp ROADGUARD_DB_TEST=1 ROADGUARD_M1_REAL_RUN=$${ROADGUARD_M1_REAL_RUN:-.roadguard/runs/heidelberg-2024-2025-m0-final2/normalized} uv run pytest tests/integration/test_m1_postgis.py -q

m2-integration:
	TMPDIR=/tmp ROADGUARD_DB_TEST=1 uv run pytest tests/integration/test_m2_postgis.py -q

m2-real:
	uv run alembic upgrade head
	TMPDIR=/tmp uv run python scripts/run_m2_real.py

m3-integration:
	TMPDIR=/tmp ROADGUARD_DB_TEST=1 uv run pytest tests/integration/test_m3_postgis.py -q

m4-integration:
	TMPDIR=/tmp ROADGUARD_DB_TEST=1 uv run pytest tests/integration/test_m4_postgis.py -q

m5-integration:
	TMPDIR=/tmp uv run pytest tests/unit/test_fault_injector.py tests/integration/test_m5_evaluation.py -q

m6-integration:
	TMPDIR=/tmp uv run pytest tests/unit/test_api_validation.py -q
	TMPDIR=/tmp ROADGUARD_DB_TEST=1 uv run pytest tests/integration/test_m6_api.py -q

m6-up:
	docker compose up --build -d
	@echo "RoadGuard M6 is available at http://localhost:$${ROADGUARD_WEB_PORT:-8080}"

m6-smoke: m6-up
	curl --fail --silent --show-error --write-out "\n" "http://localhost:$${ROADGUARD_WEB_PORT:-8080}/health"
	curl --fail --silent --show-error --write-out "\n" "http://localhost:$${ROADGUARD_WEB_PORT:-8080}/api/runs?limit=1"

m6-down:
	docker compose down

m6-logs:
	docker compose logs -f api web seed
