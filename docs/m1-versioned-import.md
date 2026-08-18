# M1 versioned import

M1 converts an immutable M0 acquisition run into validated GeoParquet and imports it into PostGIS using the same normalization manifest. Inputs are never modified; an existing output directory causes the command to fail.

## Quick path

```bash
docker compose up -d db
uv run alembic upgrade head
uv run roadguard normalize \
  --run-dir .roadguard/runs/heidelberg-2024-2025-m0-final2
uv run roadguard load \
  --normalized-dir .roadguard/runs/heidelberg-2024-2025-m0-final2/normalized
uv run roadguard versions --area heidelberg
```

The database URL takes precedence over the individual `ROADGUARD_DB_*` variables.

## Normalization contract

The manifest schema is `m1-normalization/v1`. Each version produces one GeoParquet file with WGS84 LineString WKB and GeoParquet `geo` metadata. Rows are sorted by `source_id`; content hashes depend only on canonical fields, not upstream feature order or manifest time.

Required fields include `normalized_id`, `source_id`, `source_version`, `valid_from`, `valid_to`, `road_class`, `name`, `oneway_direction`, `maxspeed_raw`, all retained non-metadata tags, `geometry`, and projected `length_m`.

`oneway` maps to `forward`, `reverse`, `both`, or `unknown`. Unknown road classes and attribute values remain available to later quality rules rather than being silently dropped.

## Database contract

Alembic revision `0001_m1` creates `study_area`, `dataset_version`, and `road_feature`. Version UUIDs are deterministic functions of namespace, area, snapshot time, normalization contract, and content hash. `road_feature` uses `(dataset_version_id, normalized_id)` as a composite key and has source/class indexes plus a geometry GiST index.

`roadguard load` imports baseline and candidate versions in one transaction. Reimporting identical content is a no-op; conflicting metadata, row counts, or metrics roll back with a reproducibility error.

## Acceptance

```bash
make m1-integration
make m1-real
```

Golden fixtures produced identical version UUIDs, 17 roads, metrics, and spatial-query results in two fresh databases. The Heidelberg final input produced 4,806 roads at 554,237.0375214219 metres and 4,979 roads at 556,738.3985593831 metres. Real inputs remain local, so default CI does not require external network access.
