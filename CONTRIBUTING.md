# Contributing to RoadGuard

RoadGuard welcomes focused bug fixes, rule-contract improvements, reproducibility work, documentation, and evidence-viewer changes. Open an issue before proposing a large feature so it can be checked against the current scope, known limitations, and existing contracts.

## Development setup

Use Python 3.11–3.13, uv, Node.js 22, Docker Compose v2, and PostGIS 16.

```bash
uv sync --frozen --all-extras
npm ci --prefix web
docker compose up -d db
uv run alembic upgrade head
make m9-ci
```

Run `make browser-install` once, then `make mvp-smoke browser-smoke` for API/Web workflow changes.

## Change requirements

- Add a failing regression test before fixing a rule or graph semantic defect.
- Do not special-case real OSM source IDs in engine code.
- Preserve immutable artifacts and deterministic run identities.
- Document rule severity, thresholds, exceptions, and claim limits.
- Do not commit raw OSM extracts, database volumes, credentials, or `.roadguard/`.
- Keep synthetic detection rates separate from real-world accuracy claims.
- For external-adoption changes, use the documented adapter contract instead of adding an ohsome-only shortcut.
- Update migrations and engine contract versions when persisted enums or semantics change.

Pull requests should describe the behavior change, tests run, evidence impact, migration impact, and remaining limitations. All commits must comply with the MIT project license; data contributions must include their source and redistribution terms.
