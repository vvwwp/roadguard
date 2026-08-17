# Changelog

All notable changes to RoadGuard are documented here.

## [Unreleased]

### Added

- One-command `roadguard run` orchestration and JSON/CSV/Markdown `roadguard report` exports.
- Build provenance in stage manifests and identity-bound issue dispositions.
- Heidelberg temporal and Berlin spatial holdout evidence with 206 reviewed real findings across calibration and holdouts.
- Chromium desktop/mobile workflow checks, contribution guidance, security policy, and GitHub templates.

### Changed

- `RG003` now accepts complete ways that intersect the buffered AOI.
- `RG201` uses bounded symmetric coverage with flat caps and explicit vertical-layer exceptions.
- Valid oneway transitions are warnings; invalid enum values remain errors.
- OD mapping loss is retained in the denominator and emitted as `RG304_SAMPLE_MAPPING_LOSS`.

### Validation scope

- The M8 synthetic benchmark detects 9/9 declared fault occurrences; this is regression evidence, not real-world precision/recall.
- The original Heidelberg 99 findings were individually reviewed. Independent holdouts produced 20 Heidelberg warnings and 87 Berlin findings; four confirmed, baseline-existing Berlin duplicates were dispositioned without deleting raw evidence.

## [0.1.0] - 2026-08-17

### Added

- Reproducible acquisition, normalization, PostGIS storage, diff, validation, graph impact, quality gate, and fault-evaluation pipeline.
- Read-only FastAPI and MapLibre evidence viewer with deterministic demo runs.
- Offline/PostGIS CI, frozen OpenAPI, release artifact verifier, benchmark report, documentation, and demo video.

### Fixed

- Wait for the published Web entry point before the Compose smoke test queries the API, avoiding a startup race after container recreation.

### Known limitations

- MVP scope is one small urban study area, batch processing, distance-weighted graph analysis, and read-only review.
