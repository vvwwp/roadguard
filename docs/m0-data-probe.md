# M0 data probe and freeze record

## Frozen contract

- Preferred area: Heidelberg, bbox `8.6034,49.3538,8.7414,49.4438`.
- Baseline: `2024-01-01T00:00:00Z`.
- Candidate: `2025-01-01T00:00:00Z`.
- FullHistory query end: `2025-01-02T00:00:00Z`.
- Exchange CRS: WGS84 (`EPSG:4326`); returned geometries are not clipped.
- Filter: motor-vehicle road classes plus `highway=service and service=alley`, restricted to `type:way and geometry:line`.

The configured bboxes and complete filter are in [`config/m0.yaml`](../config/m0.yaml).

## Source selection

ohsome metadata reported API version `1.10.4`. Aggregate endpoints were available, but `/elements/geometry` returned HTTP 403 in the acceptance environment. `/elementsFullHistory/geometry` was available, so M0 uses FullHistory as the only real-data source and records the endpoint restriction as a limitation.

The query covers `[2024-01-01, 2025-01-02]`, allowing exact candidate materialization at `2025-01-01` with:

```text
validFrom <= snapshot_timestamp < validTo
```

Raw responses remain in local run directories. Because ohsome feature order is not stable, manifests store both raw SHA-256 and a feature-content `canonical_sha256`; materialized snapshots store both file and canonical hashes.

## Initial probe

| Area | Roads 2024→2025 | Length in metres 2024→2025 | Contributions |
|---|---:|---:|---:|
| Heidelberg | 4,806 → 4,979 | 540,489.86 → 543,202.65 | 4,479 |
| Berlin | 15,233 → 15,732 | 1,106,332.47 → 1,105,070.40 | 14,548 |
| Seattle | 8,956 → 9,114 | 1,245,379.76 → 1,243,613.51 | 21,750 |

Heidelberg was selected because it is small enough for local review and has sufficient annual change. The live M0 acceptance required at least 1,000 roads in each snapshot and at least 50 source features with multiple valid versions.

## Licensing and attribution

Historical snapshots fall within ODbL 1.0 data coverage. Reports and maps must display:

> © OpenStreetMap contributors

and link to [ohsome copyrights](https://ohsome.org/copyrights). Extraction and aggregation are provided through Heidelberg Institute for Geoinformation Technology (HeiGIT). Real data must not be redistributed without checking its applicable terms.
