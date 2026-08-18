# M7 MVP release acceptance

Acceptance date: 2026-08-17. Release line: `v0.1.0`.

## Delivered

- README, architecture, data/licensing, API, reproduction, and limitations documentation;
- GitHub Actions offline/PostGIS acceptance and full Compose smoke tests;
- fixture manifest, golden benchmark, performance snapshot, and artifact hashes;
- `CHANGELOG.md`, release notes, release commit, and annotated tag.

## MVP acceptance definition

| Requirement | Evidence |
|---|---|
| A new environment starts database, API, and Web | `make mvp-smoke`, including isolated `db -> migrate -> seed -> api -> web` |
| Offline golden data runs end-to-end in CI | `.github/workflows/ci.yml` and the M7 CI target |
| Two frozen real road versions complete the pipeline | M0–M6 acceptance records and the M8 evidence package |
| Rules have documentation, tests, and structured evidence | M3/M4 documents and unit/integration tests |
| Network impact is fixed-sample and repeatable | seed `20260817`, up to 300 OD pairs, and deterministic checks |
| Gates expose thresholds, observed values, triggered rules, and config hashes | gate result, API `/gate`, UI details, and integration tests |
| Declared faults have reproducible evaluation | 7 types, 8 scenarios, 9 occurrences in the golden benchmark |
| Reports and API counts agree | API integration tests for `/report`, `/changes`, and `/issues` |
| Web map can locate changes, issues, and network impact | M6 desktop/mobile checks and the checked-in English screenshot |
| Licensing and attribution are documented | data/licensing and third-party notices |
| First-run README path works in a clean environment | isolated Compose project, ports, and fresh volume |
| Known limitations and false-positive boundaries are explicit | `docs/known-limitations.md` and validation records |

## Fixed benchmark

The historical M7 benchmark contains a normal candidate with zero issues and `PASS`, seven fault types, eight scenarios, and nine expected fault occurrences. All nine match the expected rules. Timing and memory are acceptance snapshots rather than cross-machine thresholds.

## Acceptance commands

```bash
make m7-ci
make mvp-smoke
make m7-verify
```

The current release no longer distributes the historical Chinese video or subtitle files. The M7 manifest verifies only repository fixtures, deterministic run metadata, and benchmark artifacts.

## Historical limitations

The MVP targeted a small urban area, batch processing, a distance-weighted road graph, and read-only review. It did not provide authentication, approvals, vector tiles, or production high availability.
