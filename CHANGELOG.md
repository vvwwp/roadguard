# Changelog

All notable changes to RoadGuard are documented here.

## [Unreleased]

- Continue the reproducibility, adapter, review, and evidence work introduced by M9.
- Keep the public scope limited to an auditable reference implementation rather than a production service.

## [0.2.0rc2] - 2026-08-18

### Added

- English public documentation and an English evidence-review interface.
- A narrow local GeoJSON adapter with field mapping, CRS handling, input hashes, and licensing metadata.
- A reusable GitHub Actions gate example and M9 review/sensitivity evidence.

### Changed

- M7 demo manifests now contain only repository fixtures and deterministic run metadata; media files are no longer distributed.
- Demo documentation now uses the run IDs emitted by the seeded fixture manifest.
- Release metadata and M8/M9 evidence use project version `0.2.0rc2`.

### Validation scope

- The M8 synthetic benchmark detects 9/9 declared fault occurrences; this is regression evidence, not real-world precision/recall.
- The original Heidelberg findings and three independent holdouts retain stable issue identities and review decisions.
- Raw OSM extracts, local runs, and database volumes remain excluded from the repository.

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
- Offline/PostGIS CI, frozen OpenAPI, release artifact verifier, benchmark report, and documentation.

### Fixed

- Wait for the published Web entry point before the Compose smoke test queries the API, avoiding a startup race after container recreation.

### Known limitations

- MVP scope is one small urban study area, batch processing, distance-weighted graph analysis, and read-only review.
