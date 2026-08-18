# RoadGuard

RoadGuard is an auditable quality gate for road-network version updates. It compares a baseline and candidate road version for the same area, then produces feature changes, quality findings, network-impact evidence, a `PASS`/`WARN`/`FAIL` release decision, and map-locatable evidence.

`v0.2.0rc2` is the M8/M9 pre-release line after the `v0.1.0` MVP. It incorporates real-data boundary fixes and validation across Heidelberg, Berlin, and Seattle holdouts. The project is an open-source reference implementation for small urban batch review, not a production-ready public service.

![RoadGuard evidence review interface](docs/assets/roadguard-m8-evidence.png)

## Quick start

Requirements: Docker Engine 24+ and Docker Compose v2. The first build downloads images and dependencies; the application and the three golden demo runs do not call ohsome.

```bash
make mvp-smoke
```

Open <http://localhost:8080>. API documentation is available at <http://localhost:8080/docs>; the health endpoint is <http://localhost:8080/health>.

The seeded page contains three deterministic runs:

| Scenario | Public run ID | Gate | Evidence |
|---|---|---|---:|
| Normal candidate | `6f18f5d0-a3c3-59fe-bfa0-08caf9bae459` | `PASS` | 2 changes, 0 issues |
| Static-rule fault | `85d70fc4-c2ac-51ab-86dc-8fa48d446856` | `FAIL` | 3 changes, 8 issues |
| Network fault | `008ab52a-d9a8-558b-ad83-b61982fcce80` | `FAIL` | 1 change, 6 issues |

Stop the demo stack with:

```bash
make mvp-down
```

Ports, database credentials, and the Compose project name can be overridden through environment variables. See [.env.example](.env.example) and [the reproduction guide](docs/reproduction.md).

## Capabilities

- Acquire and freeze ohsome FullHistory data with request metadata, licensing, file hashes, and canonical content hashes.
- Adapt a local pair of stable-ID GeoJSON files with `roadguard prepare-geojson` while recording field mappings and input hashes.
- Normalize road versions to GeoParquet and import them into PostGIS transactionally and idempotently.
- Detect added, removed, geometry, attribute, split, and merge changes with coverage evidence.
- Run deterministic `RG001`–`RG203` static/topology rules and retain structured WGS84 evidence.
- Run fixed-seed OD samples for `RG301`–`RG304` network-impact and mapping-loss analysis.
- Aggregate thresholds, observed values, triggered rules, and configuration hashes into a `PASS`/`WARN`/`FAIL` gate.
- Record issue-level dispositions with stable issue IDs, source IDs, version pairs, reasons, and identity hashes without deleting raw findings.
- Orchestrate the full pipeline with `roadguard run` and export JSON, CSV, and Markdown reports with `roadguard report`.
- Inject seven deterministic fault classes and produce reports by fault type, rule, performance, and manual review.
- Review runs, changes, issues, and network impact through a read-only FastAPI service and MapLibre evidence viewer.

## Architecture

```mermaid
flowchart LR
    A["ohsome FullHistory / frozen fixtures"] --> B["Immutable snapshots + manifests"]
    B --> C["Normalization + road filtering"]
    C --> D[("PostGIS versioned store")]
    D --> E["Feature diff"]
    D --> F["Validation rules"]
    D --> G["Graph impact"]
    E --> H["Quality gate"]
    F --> H
    G --> H
    H --> D
    D --> I["Read-only FastAPI"]
    I --> J["MapLibre evidence viewer"]
```

PostGIS is the authoritative store for M1–M6 results. The CLI performs long-running computation; the API and Web UI are read-only. See [the architecture](docs/architecture.md) for data boundaries, schemas, and deployment topology.

## Development and verification

Requirements: Python 3.11–3.13, [uv](https://docs.astral.sh/uv/), Node.js 22, and PostGIS 16.

```bash
uv sync --frozen --all-extras
docker compose up -d db
uv run alembic upgrade head
make m9-ci
```

`make m9-ci` runs Ruff, formatting checks, mypy, offline and database tests, M8/M9 evidence checks, frozen OpenAPI verification, the frontend build, and Compose validation. GitHub Actions also starts an isolated Compose stack and uses Chromium to cover desktop and mobile run selection, filtering, detail views, and URL state restoration.

The M9 evaluation tools can be run offline. `make m9-verify` recomputes graph-sampling sensitivity across multiple seeds and OD budgets in addition to checking the M8 evidence. `roadguard review-template` and `roadguard evaluate-reviews` support independent finding labels, reviewer agreement, rule-level categories, and review-time measurements. The project does not claim real-world recall without an independent negative sample.

To verify only committed release evidence:

```bash
make m8-verify
make m9-verify
```

`make m8-artifacts` and `make m9-artifacts` are maintainer rebuild commands. The M8 rebuild requires local, uncommitted `.roadguard/` real-data artifacts; raw extracts are never committed. Frozen hashes, run IDs, review decisions, and benchmark results live under [reports/m8](reports/m8) and [reports/m9](reports/m9). The M7 report remains as historical `v0.1.0` evidence.

## Real-data workflow

The primary calibration area is Heidelberg, `8.6034,49.3538,8.7414,49.4438`, with snapshots at 2024-01-01 and 2025-01-01. Raw extracts stay outside Git; the accepted versions contain 4,806 and 4,979 road features.

```bash
uv run roadguard acquire \
  --config config/m0.yaml \
  --area heidelberg \
  --out-dir .roadguard/runs/heidelberg-2024-2025

uv run roadguard normalize \
  --run-dir .roadguard/runs/heidelberg-2024-2025

uv run roadguard load \
  --normalized-dir .roadguard/runs/heidelberg-2024-2025/normalized
```

After loading, run the individual `diff`, `validate`, `analyze-graph`, and `gate` stages, or use the orchestration command:

```bash
uv run roadguard run \
  --normalized-dir .roadguard/runs/heidelberg-2024-2025/normalized \
  --out-dir .roadguard/pipeline/heidelberg-2024-2025

uv run roadguard report \
  --run-id <gate-result-uuid> \
  --out-dir .roadguard/reports/heidelberg-2024-2025
```

See [the reproduction guide](docs/reproduction.md) for complete commands, output-directory rules, and clean-environment instructions.

## Local GeoJSON input

If you already have baseline and candidate GeoJSON files, `prepare-geojson` converts two `LineString` FeatureCollections into immutable M0 snapshots and reuses the same normalization, load, and quality-gate pipeline:

```bash
uv run roadguard prepare-geojson \
  --baseline data/baseline.geojson \
  --candidate data/candidate.geojson \
  --out-dir .roadguard/runs/local-pair \
  --area heidelberg \
  --id-property road_id \
  --road-class-property road_class \
  --input-crs EPSG:4326

uv run roadguard normalize \
  --run-dir .roadguard/runs/local-pair \
  --config config/m0.yaml
uv run roadguard load \
  --normalized-dir .roadguard/runs/local-pair/normalized
uv run roadguard run \
  --normalized-dir .roadguard/runs/local-pair/normalized \
  --out-dir .roadguard/pipeline/local-pair
```

The adapter deliberately has a narrow contract: a non-empty `LineString` FeatureCollection, unique stable IDs per version, an explicit input CRS, and explicit field mappings for `road_class`, `name`, `oneway`, and `maxspeed`. It records input hashes and mappings but never copies raw files into the repository. Its default license is `user-provided`; users publishing derived results must provide the correct license, attribution, and provider information. `MultiLineString`, complex traffic restrictions, and automatic field inference are not supported. See [data and licensing](docs/data-and-licensing.md) and [the reproduction guide](docs/reproduction.md).

## Real-world validation

| Dataset | Features | Changes | Raw findings | First gate | Final gate |
|---|---:|---:|---:|---|---|
| Heidelberg 2024→2025 calibration | 4,806→4,979 | 1,898 | 99 | `FAIL` | `WARN`, 31 non-blocking findings |
| Heidelberg 2023→2024 holdout | 4,753→4,806 | 1,414 | 20 | `WARN` | `WARN` |
| Berlin 2024→2025 holdout | 15,233→15,732 | 5,411 | 87 | `FAIL` | `WARN`, four baseline-existing duplicates dispositioned |
| Seattle 2024→2025 holdout | 8,956→9,114 | 7,168 | 27 | `WARN` | `WARN` |

The original Heidelberg findings were reviewed individually: 69 were algorithm artifacts, 15 were legitimate edits, and 15 lacked enough information for a stronger classification. Across the three holdouts, every candidate finding retains a stable identity and review decision. These values are not full-dataset precision/recall estimates; the synthetic 9/9 detection result is regression evidence only. See [M8 validation](docs/m8-real-world-validation.md) and [M9 evaluation](docs/m9-real-world-evaluation.md).

## API and Web UI

The API exposes area, version, run, change, issue, metric, gate, and report queries. GeoJSON endpoints support stable pagination, bounding-box filtering, and enum filters. If no consistent diff relationship exists, the API returns `409 evidence_unavailable` instead of guessing another run.

- Human-readable contract: [docs/api.md](docs/api.md)
- Frozen OpenAPI: [docs/openapi.json](docs/openapi.json)
- Online Swagger UI: <http://localhost:8080/docs>

The UI supports run, gate status, change type, issue stage, and severity filters and writes the current state into the URL. If OSM raster tiles fail, a neutral background and PostGIS GeoJSON evidence remain available.

## Release and evidence material

- [M8 validation release note](docs/releases/m8-validation-hardening.md)
- [Frozen M7 benchmark](reports/m7/benchmark.md)
- [CI integration example](docs/ci-integration.md)
- [Changelog](CHANGELOG.md)

## Data, licensing, and limits

Project code is distributed under the [MIT License](LICENSE). Real road data is sourced from OpenStreetMap through HeiGIT ohsome and is subject to ODbL 1.0 and `© OpenStreetMap contributors` attribution. The golden fixtures are synthetic networks created for this project and are not real OSM extracts.

See [data and licensing](docs/data-and-licensing.md) for frozen hashes and attribution, and [third-party notices](THIRD_PARTY_NOTICES.md) for direct dependencies. The accepted scope covers small urban areas, batch review, and distance-weighted road graphs. Known false-positive patterns and unsupported scenarios are documented in [known limitations](docs/known-limitations.md). Security reports belong in [SECURITY.md](SECURITY.md); contribution guidance is in [CONTRIBUTING.md](CONTRIBUTING.md).
