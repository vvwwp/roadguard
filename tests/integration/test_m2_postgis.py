import json
import os
import uuid
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy import func, select

from roadguard.canonical import canonical_sha256, file_sha256
from roadguard.config import load_config
from roadguard.diff import DiffSettings, execute_diff
from roadguard.normalization import normalize_run
from roadguard.storage import create_db_engine, load_normalized
from roadguard.storage.database import database_url
from roadguard.storage.models import DiffRun, RoadChange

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
                "run_id": "golden-m2-postgis",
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


@pytest.fixture
def isolated_database() -> str:
    name = f"roadguard_test_{uuid.uuid4().hex[:12]}"
    base_url = database_url()
    admin_url = base_url.replace("postgresql+psycopg://", "postgresql://", 1)
    admin_url = admin_url.rsplit("/", 1)[0] + "/postgres"
    with psycopg.connect(admin_url, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {} ").format(sql.Identifier(name)))
    url = base_url.rsplit("/", 1)[0] + f"/{name}"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, "head")
    try:
        yield url
    finally:
        with psycopg.connect(admin_url, autocommit=True) as connection:
            connection.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
            )


def test_diff_persistence_export_and_repeatability(tmp_path: Path, isolated_database: str) -> None:
    run = _golden_run(tmp_path)
    normalized = tmp_path / "normalized"
    normalize_run(load_config(Path("config/m0.yaml")), run, normalized)
    loaded = load_normalized(normalized, isolated_database)
    baseline_id = uuid.UUID(loaded["versions"]["baseline"]["id"])
    candidate_id = uuid.UUID(loaded["versions"]["candidate"]["id"])
    settings = DiffSettings()

    first_out = tmp_path / "first-diff"
    first = execute_diff(
        baseline_id,
        candidate_id,
        first_out,
        settings=settings,
        database_url=isolated_database,
    )
    assert first["imported"] is True
    assert first["summary"]["change_counts"] == {
        "added": 1,
        "removed": 0,
        "geometry_changed": 0,
        "attribute_changed": 1,
        "geometry_and_attribute_changed": 0,
        "split": 0,
        "merge": 0,
        "unchanged": 7,
    }
    manifest = json.loads((first_out / "manifest.json").read_text(encoding="utf-8"))
    changes = json.loads((first_out / "changes.geojson").read_text(encoding="utf-8"))
    assert manifest["schema_version"] == "m2-diff/v1"
    assert manifest["exported_change_count"] == 2
    assert len(changes["features"]) == 2

    engine = create_db_engine(isolated_database)
    try:
        with engine.connect() as connection:
            assert connection.execute(select(func.count()).select_from(DiffRun)).scalar_one() == 1
            assert (
                connection.execute(select(func.count()).select_from(RoadChange)).scalar_one() == 9
            )
            stored_types = dict(
                connection.execute(
                    select(RoadChange.change_type, func.count())
                    .group_by(RoadChange.change_type)
                    .order_by(RoadChange.change_type)
                ).all()
            )
            assert stored_types == {"added": 1, "attribute_changed": 1, "unchanged": 7}
    finally:
        engine.dispose()

    second_out = tmp_path / "second-diff"
    second = execute_diff(
        baseline_id,
        candidate_id,
        second_out,
        settings=settings,
        database_url=isolated_database,
    )
    assert second["id"] == first["id"]
    assert second["imported"] is False
    for filename in (
        "manifest.json",
        "summary.json",
        "changes.geojson",
        "changes-before.geojson",
        "changes-after.geojson",
    ):
        assert (first_out / filename).read_bytes() == (second_out / filename).read_bytes()
