# M2 diff engine

M2 compares two imported versions for one study area, persists a deterministic diff run and logical match groups, and exports GeoJSON that can be opened directly in QGIS. `unchanged` features contribute to summaries and remain in the database but are normally omitted from the map change layer.

## Quick path

```bash
docker compose up -d db
uv run alembic upgrade head
make m2-real
```

The default real input is `.roadguard/runs/heidelberg-2024-2025-m0-final2/normalized`; set `ROADGUARD_M2_REAL_OUT` to a new output directory for another acceptance run.

## Matching and evidence contract

Matching is deterministic:

1. Match identical `source_id` values directly.
2. For geometry-changed ID matches, use new segments covering the old geometry or deleted segments covering the new geometry as split/merge anchors.
3. Build a geometry-overlap graph for remaining unmatched features to identify one-to-one renames, one-to-many splits, and many-to-one merges.
4. Classify the remainder as `added` or `removed`.

Thresholds are stored in `config/m0.yaml` and included in the diff hash: 3 m geometry tolerance, 3 m overlap buffer, 80% member coverage, and a 500 m spatial grid. Distance and grid calculations use the study-area analysis CRS.

Each `road_change` stores before/after source-ID arrays, before/after MultiLineStrings, changed fields, Hausdorff distance, length ratio, match level, direction, coverage evidence, and spatial grid. `diff_run` stores input versions, all thresholds, configuration hash, and dataset summaries. Repeating the same version/configuration pair does not add database rows and exports byte-identical files.

## Heidelberg acceptance

The 2024-01-01 → 2025-01-01 run ID is `05386ae2-9ea4-54bb-9564-d3f0aed23931`:

| Metric | Result |
|---|---:|
| Baseline / candidate features | 4,806 / 4,979 |
| Logical match groups / changed groups | 4,876 / 1,898 |
| Added / removed | 81 / 42 |
| Geometry / attribute / both changed | 90 / 1,480 / 82 |
| Split / merge | 112 / 11 |
| Split/merge share | 6.48% |
| Total length delta | +2,501.361 m (+0.451%) |

The split/merge share exceeded the 5% threshold, so geometry-overlap matching could not be downgraded. All change geometries, before geometries, and after geometries exported without empty or invalid features.

## Limitations

Split/merge labels are geometry-based candidates rather than confirmed OSM edit operations. Nearby parallel roads can still create ambiguous matches. Attribute changes include ordinary tag maintenance and do not automatically represent quality findings. Topology metrics are intentionally deferred to M4 rather than approximated in M2.
