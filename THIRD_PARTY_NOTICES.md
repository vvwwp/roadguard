# Third-party notices

RoadGuard source code is distributed under the MIT License. The following table records the licenses of direct software dependencies and runtime images used by the MVP. Exact resolved versions are frozen in `uv.lock`, `web/package-lock.json`, and container image references.

## Python runtime dependencies

| Dependency | License |
|---|---|
| httpx | BSD-3-Clause |
| Pydantic | MIT |
| PyYAML | MIT |
| Typer | MIT |
| GeoPandas | BSD-3-Clause |
| Apache Arrow / PyArrow | Apache-2.0 |
| PyProj | MIT |
| Shapely | BSD-3-Clause |
| Alembic | MIT |
| GeoAlchemy2 | MIT |
| psycopg 3 | LGPL-3.0-only |
| SQLAlchemy | MIT |
| FastAPI | MIT |
| Uvicorn | BSD-3-Clause |
| NetworkX | BSD-3-Clause |
| OSMnx | MIT |

## Web and development dependencies

| Dependency | License |
|---|---|
| MapLibre GL JS | BSD-3-Clause |
| TypeScript | Apache-2.0 |
| Vite | MIT |
| `@types/node` | MIT |
| Playwright CLI / Playwright | Apache-2.0 |
| mypy | MIT |
| pytest | MIT |
| pytest-cov | MIT |
| Ruff | MIT |
| `types-PyYAML` | Apache-2.0 |

## Runtime services and images

| Component | License |
|---|---|
| PostgreSQL | PostgreSQL License |
| PostGIS | GPL-2.0-or-later |
| Nginx | BSD-2-Clause |
| CPython | Python-2.0 |
| Node.js | MIT |
| Docker Compose | Apache-2.0 |

Each upstream project retains its own copyright and license terms. This notice is a dependency inventory, not a replacement for the upstream license texts shipped with installed packages and container images.

## Data

Real road data is copyright OpenStreetMap contributors and licensed under ODbL 1.0. Extraction and aggregation are provided through HeiGIT ohsome. Required attribution and distribution constraints are documented in `docs/data-and-licensing.md`.
