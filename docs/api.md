# RoadGuard API

RoadGuard exposes a read-only FastAPI service. Compose serves it through <http://localhost:8080>; Swagger UI is available at `/docs`, and the frozen contract is [openapi.json](openapi.json).

## Resources

| Method and path | Result |
|---|---|
| `GET /health` | Database connectivity and Alembic revision |
| `GET /api/areas` | Paginated study areas |
| `GET /api/versions` | Paginated versions, optionally filtered by `area_id` |
| `GET /api/runs` | Paginated gate runs, optionally filtered by `area_id` and `status` |
| `GET /api/runs/{run_id}` | Run, version, diff, validation, graph, and gate context |
| `GET /api/runs/{run_id}/changes` | Change GeoJSON |
| `GET /api/runs/{run_id}/issues` | Validation/graph issue GeoJSON |
| `GET /api/runs/{run_id}/metrics` | Network metrics |
| `GET /api/runs/{run_id}/gate` | Gate details, thresholds, observed values, and triggered rules |
| `GET /api/runs/{run_id}/report` | Core counts and run summary |

## Pagination and filtering

List endpoints use `limit` and `offset`; `limit` ranges from 1 to 1000. Responses include:

```json
{
  "items": [],
  "page": {"limit": 100, "offset": 0, "total": 0, "next_offset": null}
}
```

`changes` and `issues` return GeoJSON `FeatureCollection` objects with the same `page` metadata.

- Spatial filter: `bbox=min_lon,min_lat,max_lon,max_lat`
- Changes: repeated `change_type`, with values `added`, `removed`, `geometry_changed`, `attribute_changed`, `geometry_and_attribute_changed`, `split`, and `merge`
- Issues: repeated `stage=validation|graph`, `rule_id`, and `severity=error|warning`
- Runs: `status=PASS|WARN|FAIL`

Examples:

```bash
curl 'http://localhost:8080/api/runs?status=FAIL&limit=10'

curl 'http://localhost:8080/api/runs/85d70fc4-c2ac-51ab-86dc-8fa48d446856/issues?stage=validation&severity=error'

curl 'http://localhost:8080/api/runs/008ab52a-d9a8-558b-ad83-b61982fcce80/changes?change_type=removed'
```

## Error structure

```json
{
  "error": {
    "code": "not_found",
    "message": "run not found: ..."
  }
}
```

| HTTP | Code | Meaning |
|---:|---|---|
| 404 | `not_found` | Resource does not exist |
| 409 | `evidence_unavailable` | The run has no version-consistent diff evidence |
| 422 | `validation_error` / `invalid_bbox` | UUID, enum, pagination, or bbox is invalid |
| 503 | `storage_unavailable` | Database is unavailable or not migrated |
| 500 | `roadguard_error` | Another domain error |

## Consistency constraints

- Lists have stable ordering; pagination does not rely on incidental auto-increment order.
- `/report` change and issue counts equal the corresponding GeoJSON query totals.
- `roadguard report` reuses the same query contract and additionally exports CSV and Markdown.
- `/changes` never guesses another `diff_run` when the required relationship is missing.
- CORS allows the local Vite address by default and the Compose Web address in the Compose deployment. All public business routes are `GET` only.
