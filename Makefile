.DEFAULT_GOAL := test

.PHONY: install lint format-check test compose-config m0-live db-migrate m1-integration m1-real m2-integration m2-real m3-integration m4-integration m5-integration m6-integration mvp-up mvp-smoke mvp-down mvp-logs m6-up m6-smoke m6-down m6-logs m7-artifacts m7-verify m7-ci m8-artifacts m8-verify m8-ci m9-artifacts m9-verify m9-ci browser-install browser-smoke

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

mvp-up:
	docker compose up --build -d
	@echo "RoadGuard MVP is available at http://localhost:$${ROADGUARD_WEB_PORT:-8080}"

mvp-smoke: mvp-up
	@for attempt in $$(seq 1 30); do \
		if response=$$(curl --fail --silent "http://localhost:$${ROADGUARD_WEB_PORT:-8080}/health" 2>/dev/null); then \
			printf '%s\n' "$$response"; \
			break; \
		fi; \
		if [ "$$attempt" -eq 30 ]; then \
			echo "RoadGuard did not become ready after 60 seconds" >&2; \
			exit 1; \
		fi; \
		sleep 2; \
	done
	curl --fail --silent --show-error --write-out "\n" "http://localhost:$${ROADGUARD_WEB_PORT:-8080}/api/runs?limit=1"

mvp-down:
	docker compose down

mvp-logs:
	docker compose logs -f api web seed

m6-up: mvp-up

m6-smoke: mvp-smoke

m6-down: mvp-down

m6-logs: mvp-logs

m7-artifacts:
	uv run python scripts/build_m7_release.py build
	uv run python scripts/export_openapi.py

m7-verify:
	uv run python scripts/build_m7_release.py verify
	uv run python scripts/export_openapi.py --check

m7-ci:
	uv run ruff check src tests scripts
	uv run ruff format --check src tests scripts
	uv run mypy src/roadguard
	TMPDIR=/tmp ROADGUARD_DB_TEST=1 uv run pytest -q
	uv run python scripts/build_m7_release.py verify
	uv run python scripts/export_openapi.py --check
	npm ci --prefix web
	npm run build --prefix web
	docker compose config -q

m8-artifacts:
	uv run python scripts/build_m8_evidence.py build
	uv run python scripts/export_openapi.py

m8-verify:
	uv run python scripts/build_m8_evidence.py verify
	uv run python scripts/export_openapi.py --check

m8-ci:
	uv run ruff check src tests scripts
	uv run ruff format --check src tests scripts
	uv run mypy src/roadguard
	TMPDIR=/tmp ROADGUARD_DB_TEST=1 uv run pytest -q
	uv run python scripts/build_m8_evidence.py verify
	uv run python scripts/export_openapi.py --check
	npm ci --prefix web
	npm run build --prefix web
	docker compose config -q

m9-artifacts:
	uv run python scripts/build_m9_evidence.py build

m9-verify:
	uv run python scripts/build_m8_evidence.py verify
	uv run python scripts/build_m9_evidence.py verify
	uv run python scripts/export_openapi.py --check

m9-ci: m8-ci m9-verify

browser-install:
	npm exec --prefix web -- playwright install --with-deps chromium

browser-smoke:
	TMPDIR=/tmp scripts/browser_smoke.sh
