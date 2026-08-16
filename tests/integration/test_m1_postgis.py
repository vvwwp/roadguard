import json
import os
import uuid
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy import text

from roadguard.canonical import canonical_sha256, file_sha256
from roadguard.config import load_config
from roadguard.normalization import normalize_run
from roadguard.storage import (
    create_db_engine,
    get_feature,
    list_versions,
    load_normalized,
    query_features,
)
from roadguard.storage.database import database_url

pytestmark = pytest.mark.skipif(
    os.environ.get("ROADGUARD_DB_TEST") != "1",
    reason="set ROADGUARD_DB_TEST=1 to use PostGIS",
)


def _golden_run(root: Path) -> Path:
    run = root / "run"
    snapshots = run / "snapshots"
    snapshots.mkdir(parents=True)
    fixtures = Path("tests/fixtures/golden")
    versions: dict[str, dict[str, object]] = {}
    for snapshot, filename, timestamp in (
        ("baseline", "baseline.geojson", "2024-01-01T00:00:00Z"),
        ("candidate", "candidate-normal.geojson", "2025-01-01T00:00:00Z"),
    ):
        document = json.loads((fixtures / filename).read_text(encoding="utf-8"))
        path = snapshots / f"{snapshot}.geojson"
        path.write_text(json.dumps(document) + "\n", encoding="utf-8")
        versions[snapshot] = {
            "timestamp": timestamp,
            "path": f"snapshots/{snapshot}.geojson",
            "feature_count": len(document["features"]),
            "file_sha256": file_sha256(str(path)),
            "canonical_sha256": canonical_sha256(document["features"]),
        }
    (run / "manifest.json").write_text(
        json.dumps(
            {
                "schema_version": "m0-acquisition/v1",
                "run_id": "golden-m1-postgis",
                "area": {
                    "id": "heidelberg",
                    "name": "Heidelberg",
                    "bbox": [8.6034, 49.3538, 8.7414, 49.4438],
                    "coordinate_reference_system": "EPSG:4326",
                },
                "snapshots": versions,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return run


def _create_database() -> tuple[str, str]:
    name = f"roadguard_test_{uuid.uuid4().hex[:12]}"
    admin_url = database_url().replace("postgresql+psycopg://", "postgresql://", 1)
    admin_url = admin_url.rsplit("/", 1)[0] + "/postgres"
    with psycopg.connect(admin_url, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {} ").format(sql.Identifier(name)))
    return database_url().rsplit("/", 1)[0] + f"/{name}", name


def _migrate(url: str) -> None:
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, "head")


@pytest.fixture
def isolated_databases() -> list[str]:
    urls: list[str] = []
    names: list[str] = []
    try:
        for _ in range(2):
            url, name = _create_database()
            urls.append(url)
            names.append(name)
            _migrate(url)
        yield urls
    finally:
        admin_url = database_url().replace("postgresql+psycopg://", "postgresql://", 1)
        admin_url = admin_url.rsplit("/", 1)[0] + "/postgres"
        with psycopg.connect(admin_url, autocommit=True) as connection:
            for name in names:
                connection.execute(
                    sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
                )


def test_golden_load_queries_and_fresh_database_repeatability(
    tmp_path: Path, isolated_databases: list[str]
) -> None:
    run = _golden_run(tmp_path)
    normalized = tmp_path / "normalized"
    normalize_run(load_config(Path("config/m0.yaml")), run, normalized)
    first = load_normalized(normalized, isolated_databases[0])
    second = load_normalized(normalized, isolated_databases[1])
    assert first == second
    assert {entry["feature_count"] for entry in first["versions"].values()} == {8, 9}
    assert all(
        not entry["imported"]
        for entry in load_normalized(normalized, isolated_databases[0])["versions"].values()
    )

    versions = list_versions(isolated_databases[0], "heidelberg")
    assert len(versions) == 2
    baseline_id = next(item["id"] for item in versions if item["feature_count"] == 8)
    rows = query_features(
        uuid.UUID(baseline_id),
        bbox=(-1.0, -1.0, 20.0, 20.0),
        road_class="primary",
        limit=2,
        database_url=isolated_databases[0],
    )
    assert len(rows) == 2
    assert isinstance(rows[0]["geometry"], dict)
    assert get_feature(uuid.UUID(baseline_id), "way/1001", isolated_databases[0]) is not None

    engine = create_db_engine(isolated_databases[0])
    try:
        with engine.connect() as connection:
            indexes = (
                connection.execute(
                    text(
                        "SELECT indexname FROM pg_indexes "
                        "WHERE tablename = 'road_feature' "
                        "AND indexname = 'ix_road_feature_geometry_gist'"
                    )
                )
                .scalars()
                .all()
            )
            assert indexes == ["ix_road_feature_geometry_gist"]
    finally:
        engine.dispose()


def test_real_m1_run_counts(tmp_path: Path, isolated_databases: list[str]) -> None:
    real_run = os.environ.get("ROADGUARD_M1_REAL_RUN")
    if not real_run:
        pytest.skip("set ROADGUARD_M1_REAL_RUN to validate the local Heidelberg run")
    normalized = Path(real_run)
    result = load_normalized(normalized, isolated_databases[0])
    assert result["versions"]["baseline"]["feature_count"] == 4806
    assert result["versions"]["candidate"]["feature_count"] == 4979
