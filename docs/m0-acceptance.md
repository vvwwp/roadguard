# M0 acceptance record

Acceptance date: 2026-08-16.

## Result

M0 passed. The repository skeleton, three-area probe, Heidelberg frozen input, offline golden fixtures, repeated acquisition checks, and PostGIS runtime met the M0 acceptance criteria. The next stage was versioned import.

## Commands

```bash
make test
make lint
make format-check
make compose-config
make m0-live
docker compose ps
```

The M0 baseline passed `10` tests with one skip; the complete suite at the time passed `18` tests with three skips. Ruff, mypy, formatting, Compose configuration, the live acquisition check, and the PostGIS health check passed.

## Frozen run

The local run directory `.roadguard/runs/heidelberg-2024-2025-m0-final2` is intentionally untracked. Its manifest records:

| Artifact | Features | File SHA-256 | Canonical content SHA-256 |
|---|---:|---|---|
| FullHistory | - | `7cf862ab02419764711f17b36a4601112c66e3e0bd191c2e8b8a0f2307159f39` | `1d6639e547018eb43a881c521556b2d384c4bbf0b81c267d6b7143e0d31c4223` |
| baseline | 4,806 | `2593e2c7f2c07af2d711e0b581687b2d390b6f75c464826076b8bbc87c263af2` | `1df91f4bf6d3325afee5f239a48d13c67c29f2e3790232d4571f3d1b7ffd7fac` |
| candidate | 4,979 | `7ab09c3eb754c49ac580939ed48287d8090299df90a30adbe16329bd84db2e11` | `26f38afcc5da9d9ec0b835a34d3e5ace95c88d7ba2a61e1d485e6082d45aad0e` |

Raw feature order is not guaranteed by ohsome, so canonical content hashes identify repeated data. Earlier ignored `.roadguard/` runs may have been produced by older implementations and are not acceptance inputs.

## Limitations

- `/elements/geometry` returned HTTP 403 in the acceptance environment; ADR-0001 fixes FullHistory as the source.
- Real OSM extracts are not committed; default tests use offline golden fixtures.
