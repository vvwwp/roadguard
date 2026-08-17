# M8 validation hardening

M8 is the validation and open-source readiness increment after `v0.1.0`. It does not add large-scale processing, machine learning, vector tiles, or production deployment claims.

## Delivered

- Correct AOI intersection, bounded symmetric duplicate coverage, vertical-layer exceptions, and visible OD mapping loss.
- `roadguard run`, `roadguard report`, build provenance, and issue-level audited dispositions.
- A complete review of the original Heidelberg 99 findings.
- Heidelberg 2023→2024 temporal holdout and Berlin 2024→2025 spatial holdout.
- M8 evidence verifier, desktop/mobile Chromium CI, screenshot, contribution guide, security policy, and repository templates.

## Evidence

The synthetic benchmark detects all 9 declared injected fault occurrences across 8 scenarios. This is a deterministic regression result and is not a precision/recall estimate for real road data.

The original Heidelberg 99 findings classify as 69 algorithm artifacts, 15 legitimate edits, and 15 insufficient-information warnings. The corrected run is `WARN` with 30 validation warnings and one graph mapping-loss warning.

The Heidelberg holdout is `WARN` with 20 findings. The Berlin first run is `FAIL` with 87 findings, including four confirmed fully overlapping road pairs already present in the baseline. An identity-bound disposition keeps those four raw issues and downgrades them for this candidate, producing a separate `WARN` gate with unchanged issue counts.

Rebuildable hashes, run IDs, reviews, parameter history, and claim limits are in `reports/m8`; the completion audit is in `docs/m8-real-world-validation.md`.

## Unsupported production capabilities

RoadGuard still has no authentication, authorization, high availability, backup orchestration, online approvals, turn restrictions, travel-time routing, full-city scale proof, or continuous incremental processing. The default Compose credentials and CORS policy are for local demonstration only.
