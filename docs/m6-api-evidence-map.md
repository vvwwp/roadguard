# M6 API and evidence-map acceptance

M6 adds a read-only FastAPI query layer and a MapLibre evidence viewer over the authoritative PostGIS results. Long-running computation remains a CLI responsibility.

## Scope and decisions

- Public `run_id` values use the gate result UUID.
- API queries traverse gate → validation/graph → diff → dataset versions.
- Changes are exposed only when the validation and graph runs share the same diff relationship.
- Missing evidence relationships return `409 evidence_unavailable` rather than an unrelated diff.

## Local startup

```bash
make mvp-smoke
```

The seeded fixture page exposes the three run IDs listed in [the API guide](api.md) and the M7 fixture manifest. The Web UI is read-only and can be used without OSM raster tiles; the PostGIS evidence layer remains available on a neutral background.

## API contract

The service implements `/health`, areas, versions, runs, run detail, changes, issues, metrics, gate, and report endpoints. Lists use stable ordering and `limit`/`offset` pagination. GeoJSON endpoints support bbox, change-type, stage, rule, and severity filters. Invalid UUIDs, enums, bboxes, and pagination values return the common `422` error structure.

## Web acceptance

The Vite/TypeScript/MapLibre client supports run selection, `PASS`/`WARN`/`FAIL` display, version summaries, change and issue views, network impact, filters, evidence inspection, and URL state restoration. The English UI is checked in Chromium desktop and mobile workflows.

## Observed scale

The Heidelberg frozen version contains 4,806–4,979 road features and 1,898 non-unchanged changes. The original M6 local measurements showed sub-52 ms hot responses for the documented API queries and about 1.56 MB for all change GeoJSON pages. Vector tiles remain deferred until a measured scale increase justifies them.

## Acceptance commands

```bash
uv run ruff check src tests scripts
uv run ruff format --check src tests scripts
uv run mypy src/roadguard
TMPDIR=/tmp uv run pytest -q
npm ci --prefix web
npm run build --prefix web
docker compose config -q
make mvp-smoke
```

Real OSM inputs, browser screenshots, database volumes, `node_modules`, and build outputs remain untracked.

## Known limitations

The API and UI do not create runs, edit data, approve releases, or manage users. OSM raster tiles require external network access, although the evidence layer works without them.
