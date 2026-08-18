# Data and licensing

## Heidelberg real-data case

The first real study area is frozen in `config/m0.yaml`:

| Item | Value |
|---|---|
| bbox | `8.6034,49.3538,8.7414,49.4438` |
| Baseline time | `2024-01-01T00:00:00Z` |
| Candidate time | `2025-01-01T00:00:00Z` |
| FullHistory query end | `2025-01-02T00:00:00Z` |
| Source | ohsome `/elementsFullHistory/geometry` |
| Provider | Heidelberg Institute for Geoinformation Technology (HeiGIT) |
| Road filter | Linear OSM ways for motor-vehicle roads and `service=alley` |
| Exchange CRS | `EPSG:4326` |
| Analysis CRS | `EPSG:32632` |

The accepted frozen run contains 4,806 baseline roads and 4,979 candidate roads. Its identity hashes are:

| Artifact | File SHA-256 | Canonical content SHA-256 |
|---|---|---|
| FullHistory | `7cf862ab02419764711f17b36a4601112c66e3e0bd191c2e8b8a0f2307159f39` | `1d6639e547018eb43a881c521556b2d384c4bbf0b81c267d6b7143e0d31c4223` |
| baseline | `2593e2c7f2c07af2d711e0b581687b2d390b6f75c464826076b8bbc87c263af2` | `1df91f4bf6d3325afee5f239a48d13c67c29f2e3790232d4571f3d1b7ffd7fac` |
| candidate | `7ab09c3eb754c49ac580939ed48287d8090299df90a30adbe16329bd84db2e11` | `26f38afcc5da9d9ec0b835a34d3e5ace95c88d7ba2a61e1d485e6082d45aad0e` |

ohsome may return features in a different order. The raw file hash protects transport integrity; the canonical content hash identifies equivalent materialized content. Raw extracts remain in `.roadguard/` and are not committed.

## M8 independent holdouts

| Dataset | bbox | Time | Features |
|---|---|---|---:|
| Heidelberg temporal holdout | `8.6034,49.3538,8.7414,49.4438` | 2023-01-01→2024-01-01 | 4,753→4,806 |
| Berlin spatial holdout | `13.3315,52.4750,13.4785,52.5650` | 2024-01-01→2025-01-01 | 15,233→15,732 |
| Seattle spatial holdout | `-122.3986,47.5612,-122.2656,47.6512` | 2024-01-01→2025-01-01 | 8,956→9,114 |

The repository stores configurations, counts, review summaries, stage hashes, and rebuild commands, not the raw files. See `reports/m8/real-world-validation.json` and `reports/m8/manifest.json`.

## Offline golden data

`tests/fixtures/golden` contains synthetic road networks for rule, graph, and demo tests. Its OSM-style fields and fictional IDs such as `way/1001` are not real OSM extracts and must not be presented as real road facts.

The historical M7 fixture manifest records file sizes, file hashes, canonical hashes, and feature counts. The active CI uses the M8 golden benchmark under the current engine contract.

## Licensing and attribution

OpenStreetMap data is used under the Open Data Commons Open Database License 1.0 (ODbL-1.0). Any map, report, or derived output containing real OSM data must display:

> © OpenStreetMap contributors

and link to <https://www.openstreetmap.org/copyright> or <https://ohsome.org/copyrights>. Extraction or aggregation should also credit HeiGIT ohsome.

RoadGuard source code is distributed under the [MIT License](../LICENSE). Synthetic fixtures are distributed with this repository under the same project license. Direct dependency and container licenses are listed in [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).

## Distribution constraints

- Do not commit or distribute real OSM extracts without reviewing the applicable license and attribution requirements.
- Screenshots and recordings that display OSM tiles must retain the contributor attribution.
- JSON/GeoJSON reports containing real road geometry must be treated as ODbL data outputs.
- The golden fixtures run fully offline and do not require OSM or ohsome network access.

## Local GeoJSON input

`roadguard prepare-geojson` accepts a non-ohsome local baseline/candidate pair but does not change the caller's copyright or distribution duties. Users must verify the input license and the license of every derived report, map, and artifact. The adapter records input SHA-256 hashes and field mappings, does not copy raw files, and does not infer OSM attribution. OSM-derived inputs remain subject to ODbL and the required attribution.
