# Changelog

All notable changes to RoadGuard are documented here.

## [Unreleased]

后续变更尚未归入版本。

## [0.2.0rc1] - 2026-08-17

### Added

- One-command `roadguard run` orchestration and JSON/CSV/Markdown `roadguard report` exports.
- Build provenance in stage manifests and identity-bound issue dispositions.
- Heidelberg temporal, Berlin spatial, and Seattle spatial holdout evidence with 233 reviewed real findings across calibration and holdouts.
- Chromium desktop/mobile workflow checks, contribution guidance, security policy, and GitHub templates.

### Changed

- `RG003` now accepts complete ways that intersect the buffered AOI.
- `RG201` uses bounded symmetric coverage with flat caps and explicit vertical-layer exceptions.
- Valid oneway transitions are warnings; invalid enum values remain errors.
- OD mapping loss is retained in the denominator and emitted as `RG304_SAMPLE_MAPPING_LOSS`.

### Validation scope

- The M8 synthetic benchmark detects 9/9 declared fault occurrences; this is regression evidence, not real-world precision/recall.
- The original Heidelberg 99 findings were individually reviewed. Independent holdouts produced 20 Heidelberg, 87 Berlin, and 27 Seattle findings; four confirmed, baseline-existing Berlin duplicates were dispositioned without deleting raw evidence.
- All calibration and final holdout pipelines were rebuilt from a clean `0.2.0rc1` source identity.

## [0.1.0] - 2026-08-17

### Added

- Reproducible acquisition, normalization, PostGIS storage, diff, validation, graph impact, quality gate, and fault-evaluation pipeline.
- Read-only FastAPI and MapLibre evidence viewer with deterministic demo runs.
- Offline/PostGIS CI, frozen OpenAPI, release artifact verifier, benchmark report, documentation, and demo video.

### Fixed

- Wait for the published Web entry point before the Compose smoke test queries the API, avoiding a startup race after container recreation.

### Known limitations

- MVP scope is one small urban study area, batch processing, distance-weighted graph analysis, and read-only review.
