# Reproduction guide

## Complete application

Requirements: Docker Engine 24+ and Docker Compose v2.

```bash
make mvp-smoke
```

The command builds and starts `db -> migrate -> seed -> api -> web`, waits for the entry point, and checks `/health` and `/api/runs`. Open <http://localhost:8080>.

For a clean stack with isolated ports and volumes:

```bash
COMPOSE_PROJECT_NAME=roadguard_rc2_clean \
ROADGUARD_WEB_PORT=18080 \
ROADGUARD_DB_PORT=15432 \
make mvp-smoke

COMPOSE_PROJECT_NAME=roadguard_rc2_clean \
ROADGUARD_WEB_PORT=18080 \
ROADGUARD_DB_PORT=15432 \
docker compose down --volumes
```

The second command removes only the named isolated Compose project and its volumes. The default stack can be stopped with `make mvp-down`; its database volume is retained.

## Development and CI path

```bash
uv sync --frozen --all-extras
npm ci --prefix web
uv run roadguard --version
docker compose up -d db
uv run alembic upgrade head
make m9-ci
```

`make m9-ci` covers Ruff, formatting, strict mypy, all unit/offline/PostGIS tests, M8/M9 golden and evidence verification, frozen OpenAPI, the TypeScript/Vite build, and Compose parsing. GitHub Actions runs the same offline/PostGIS path plus an isolated Chromium desktop/mobile smoke test. Tests do not request ohsome; package, browser, and container installation are the only network-dependent setup steps.

## Frozen release evidence

```bash
make m8-verify
make m9-verify
```

The verifiers check calibration and holdout issue identities, first/final gate history, disposition counts, bounded ratios, synthetic benchmark results, graph-sampling sensitivity, all report hashes, and the generated OpenAPI contract. They work from committed fixtures and reports and do not require raw OSM extracts.

`make m8-artifacts` is a maintainer rebuild command that requires private `.roadguard/` acquisition and pipeline outputs. It must not be used to fabricate partial evidence when those inputs are missing. `make m9-artifacts` rebuilds the offline graph-sensitivity matrix.

## Local GeoJSON adapter

`prepare-geojson` converts two local `LineString` FeatureCollections into immutable M0 snapshots without changing M1–M9 semantics:

```bash
uv run roadguard prepare-geojson \
  --baseline data/baseline.geojson \
  --candidate data/candidate.geojson \
  --out-dir .roadguard/runs/local-pair \
  --area heidelberg \
  --id-property road_id \
  --road-class-property road_class \
  --input-crs EPSG:4326

uv run roadguard normalize --run-dir .roadguard/runs/local-pair
uv run roadguard load --normalized-dir .roadguard/runs/local-pair/normalized
uv run roadguard run \
  --normalized-dir .roadguard/runs/local-pair/normalized \
  --out-dir .roadguard/pipeline/local-pair
```

The adapter requires a non-empty LineString FeatureCollection, unique stable IDs, and an explicit CRS. Default mappings are `id`, `version`, `highway`, `name`, `oneway`, and `maxspeed`; each can be overridden. The configured exchange CRS must be `EPSG:4326`, while `--input-crs` controls reprojection. The manifest records input SHA-256 hashes, field mappings, and snapshot hashes. It does not copy raw input files or infer OSM attribution.

## Real Heidelberg workflow

Real acquisition requires ohsome access:

```bash
uv run roadguard acquire \
  --config config/m0.yaml \
  --area heidelberg \
  --out-dir .roadguard/runs/heidelberg-2024-2025
uv run roadguard normalize \
  --run-dir .roadguard/runs/heidelberg-2024-2025
uv run roadguard load \
  --normalized-dir .roadguard/runs/heidelberg-2024-2025/normalized
uv run roadguard run \
  --normalized-dir .roadguard/runs/heidelberg-2024-2025/normalized \
  --out-dir .roadguard/pipeline/heidelberg-release
uv run roadguard report \
  --run-id <gate-result-uuid> \
  --out-dir .roadguard/reports/heidelberg-release
```

The output directory must be new. Accepted real-run hashes, UUIDs, counts, and performance observations are recorded in the M0–M8 validation records and `reports/m8`; raw inputs remain local.

## M9 reviewer evaluation

Generate an independent-review template from validation and graph issue exports:

```bash
uv run roadguard review-template \
  --study berlin-2024-2025 \
  --reviewer-id reviewer-a \
  --validation-issues .roadguard/m8/holdout-berlin-2024-2025-validation-first/issues.json \
  --graph-issues .roadguard/m8/holdout-berlin-2024-2025-graph-first/issues.json \
  --out .roadguard/m9/berlin-review-a.json
```

Give the same input to a second reviewer with a different reviewer ID. Fill in `label`, `rationale`, and optional `review_seconds`, then evaluate:

```bash
uv run roadguard evaluate-reviews \
  --review .roadguard/m9/berlin-review-a.json \
  --review .roadguard/m9/berlin-review-b.json \
  --out-dir .roadguard/m9/berlin-evaluation
```

The five labels are `confirmed_regression`, `baseline_existing_issue`, `legitimate_edit`, `algorithm_artifact`, and `insufficient_information`. A confirmed-finding share is not full-dataset precision, and recall is not reported without an independent negative sample.
