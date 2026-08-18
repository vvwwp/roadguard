# RoadGuard architecture

## Goal and boundary

RoadGuard separates a road-version release decision into repeatable batch stages. Core computation does not depend on the Web UI; every database result retains input versions, rule configuration, hashes, and evidence relationships so a reviewer can trace a gate decision back to issues, changes, and source features.

```mermaid
flowchart TB
    subgraph Inputs["Inputs"]
        O["ohsome FullHistory"]
        X["Local GeoJSON pair"]
        F["Frozen offline fixtures"]
    end
    subgraph Batch["Deterministic CLI pipeline"]
        A["Acquire / adapt + materialize"]
        N["Normalize"]
        L["Load"]
        D["Diff M2"]
        V["Validation M3"]
        G["Graph impact M4"]
        Q["Gate"]
        R["JSON / CSV / Markdown report"]
        B["Fault benchmark M5"]
    end
    P[("PostgreSQL 16 + PostGIS")]
    API["FastAPI read-only query layer"]
    WEB["Nginx + MapLibre evidence viewer"]

    O --> A
    X --> A
    F --> A
    A --> N --> L --> P
    P --> D --> P
    P --> V --> Q
    P --> G --> Q
    Q --> P
    P --> R
    F --> B
    P --> API --> WEB
```

## Component responsibilities

| Component | Responsible for | Not responsible for |
|---|---|---|
| `acquisition` / `pipeline` | ohsome requests, retries, raw-response and snapshot hashes; receiving `prepare-geojson` snapshots | quality decisions |
| `adapters` | mapping stable-ID local LineString GeoJSON pairs into immutable M0 snapshots, including CRS, fields, and input hashes | complex traffic inference or licensing decisions |
| `normalization` | road filtering, field normalization, projected lengths, and GeoParquet | silently repairing invalid input |
| `storage` | SQLAlchemy models, Alembic, transactional import, and queries | business-rule aggregation |
| `diff` | stable IDs, geometry-overlap matching, split/merge candidates, and change evidence | treating every change as a defect |
| `validation` | `RG001`–`RG203` static, attribute, and topology rules | path impact |
| `graph` | directed graph, fixed OD samples, reachability, detours, and `RG301`–`RG304` | a complete navigation product |
| `gate` | aggregating findings and dispositions into `PASS`/`WARN`/`FAIL` | rerunning rules or deleting raw issues |
| `reporting` | fault evaluation, CSV/JSON/Markdown reports, and performance snapshots | claiming overall real-world precision/recall |
| `api` | read-only pagination and GeoJSON | starting long-running computation or mutating results |
| `web` | run selection, filtering, map focus, and evidence details | authoritative computation |

## Data and evidence relationships

```mermaid
erDiagram
    STUDY_AREA ||--o{ DATASET_VERSION : contains
    DATASET_VERSION ||--o{ ROAD_FEATURE : contains
    DATASET_VERSION ||--o{ DIFF_RUN : baseline_or_candidate
    DIFF_RUN ||--o{ ROAD_CHANGE : emits
    DATASET_VERSION ||--o{ VALIDATION_RUN : baseline_or_candidate
    VALIDATION_RUN ||--o{ VALIDATION_ISSUE : emits
    DATASET_VERSION ||--o{ GRAPH_RUN : baseline_or_candidate
    GRAPH_RUN ||--o{ GRAPH_ISSUE : emits
    GRAPH_RUN ||--o{ METRIC_RESULT : emits
    VALIDATION_RUN ||--o{ GATE_RESULT : aggregates
    GRAPH_RUN ||--o{ GATE_RESULT : aggregates
```

Public `run_id` values use `gate_result.id`. The API exposes change evidence only when validation and graph runs point to the same `diff_run` and version pair; otherwise it returns `409` rather than joining unrelated evidence.

## Runtime topology

Compose dependencies are `db -> migrate -> seed -> api -> web`:

- `migrate` and `seed` are one-shot containers; seed is idempotent.
- `api` starts after migration and seed and checks both database connectivity and the Alembic revision through `/health`.
- `web` serves the static frontend and reverse-proxies `/api`, `/health`, `/docs`, and `/openapi.json`.
- OSM raster tiles are optional; core evidence comes from PostGIS.

## Key invariants

- Raw inputs and stage outputs are not overwritten in place; an existing output directory is normally a reproducibility error.
- Version, run, issue, and sample IDs are deterministic functions of input identity and configuration.
- Stage manifests record project version, Git commit, dirty state, and source-derived build identity.
- Distance, coverage, and graph calculations use the study-area analysis CRS; exchange and map evidence use WGS84.
- PostGIS is the authoritative store for loaded versions and M2–M6 results.
- API and Web are read-only; computation is explicitly triggered by the CLI.
