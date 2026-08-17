# Changelog

All notable changes to RoadGuard are documented here.

## [0.1.0] - 2026-08-17

### Added

- Reproducible acquisition, normalization, PostGIS storage, diff, validation, graph impact, quality gate, and fault-evaluation pipeline.
- Read-only FastAPI and MapLibre evidence viewer with deterministic demo runs.
- Offline/PostGIS CI, frozen OpenAPI, release artifact verifier, benchmark report, documentation, and demo video.

### Fixed

- Wait for the published Web entry point before the Compose smoke test queries the API, avoiding a startup race after container recreation.

### Known limitations

- MVP scope is one small urban study area, batch processing, distance-weighted graph analysis, and read-only review.
