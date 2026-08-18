# M8 real-world validation and release acceptance

Date: 2026-08-17.

M8 validates decision boundaries, reviews real findings, and makes external reproduction repeatable rather than expanding the feature list. The `v0.2.0rc2` release line keeps raw OSM FullHistory and GeoParquet in local `.roadguard/`; the repository stores configurations, hashes, counts, issue identities, manifest hashes, and rebuild commands.

## Acceptance overview

| Work package | Evidence | Result |
|---|---|---|
| Rule and graph semantics | validation/graph tests and migration `0005_m8` | Passed |
| 99 calibration findings | `reports/m8/heidelberg-2024-2025-original-review.json` | 99/99 have stable identities and classifications |
| Temporal and spatial holdouts | `reports/m8/real-world-validation.json` and `holdout-review.json` | First and final pipelines are traceable |
| Execution and audit | `roadguard run/report`, build provenance, and dispositions | Passed |
| Open-source runtime path | CI workflow, browser smoke, README, contribution, and security materials | Passed |

## Rule corrections

- `RG003_COORDINATE_BOUNDS` now accepts complete ways that intersect the buffered AOI; ways entirely outside still fail.
- `RG201_DUPLICATE_SEGMENT` uses bounded symmetric coverage, flat buffer caps, and explicit `layer`/`bridge`/`tunnel` exceptions.
- Valid `RG102_ONEWAY_TRANSITION` direction changes are warnings; invalid enum values remain errors.
- `RG304_SAMPLE_MAPPING_LOSS` keeps unmapped OD anchors in the requested denominator and emits a warning at the configured threshold.
- Engine and graph contracts are versioned as `m8-validation/v3`, `m8-graph/v2`, and `m8-gate/v2`; migration `0005_m8` updates the rule-ID constraint.

## Calibration: Heidelberg 2024→2025

The original run retained 99 findings: 62 `RG003`, 7 `RG201`, 16 `RG004`, 8 `RG102`, and 6 `RG202`, with a `FAIL` gate. Review classified 69 as `algorithm_artifact`, 15 as `legitimate_edit`, and 15 as `insufficient_information`. The corrected final run is `WARN` with 30 validation warnings and one `RG304` warning, covering 1,898 changes and 31 active issues. Raw findings were not deleted or rewritten.

## Holdout results

- Heidelberg temporal holdout, 2023→2024: 4,753→4,806 features, 1,414 changes, 20 warnings, final `WARN`.
- Berlin spatial holdout, 2024→2025: 15,233→15,732 features, 5,411 changes, 87 raw findings. Four fully overlapping roads already existed in the baseline; identity-bound dispositions downgrade only this candidate's gate to `WARN` while retaining the raw issues.
- Seattle spatial holdout, 2024→2025: 8,956→9,114 features, 7,168 changes, 27 warnings, final `WARN`.

First and final gates, report counts, disposition files, and stage manifests remain independently traceable.

## Audit and automation

`roadguard run` executes diff → validate → graph → gate. `FAIL` returns exit code `1`; `PASS` and `WARN` return `0`. `roadguard report` produces JSON, CSV, and Markdown summaries whose counts match the API page totals.

The release checks include:

```bash
make m8-verify
make m9-verify
```

The verifier checks calibration and holdout identities, first/final history, disposition counts, bounded ratios, golden benchmarks, report hashes, clean build provenance, and frozen OpenAPI.

## Claim boundary and residual risk

The synthetic benchmark detects 9/9 declared fault occurrences; this is not real-world precision/recall. Holdout findings are review candidates, not automatic repair instructions or an independent gold standard. The graph remains distance-weighted, uses fixed OD samples, and does not model turn restrictions, complex grade separation, city-wide scale, incremental processing, authentication, backups, or public deployment hardening.
