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
from roadguard.config import M0Config, load_config
from roadguard.normalization import normalize_run
from roadguard.storage import create_db_engine, load_normalized
from roadguard.storage.database import database_url
from roadguard.storage.models import ValidationIssue, ValidationRun
from roadguard.validation import ValidationSettings, execute_validation

pytestmark = pytest.mark.skipif(
    os.environ.get("ROADGUARD_DB_TEST") != "1",
    reason="set ROADGUARD_DB_TEST=1 to use PostGIS",
)


def _golden_run(root: Path, candidate_name: str, run_id: str) -> Path:
    run = root / run_id
    snapshots = run / "snapshots"
    snapshots.mkdir(parents=True)
    fixtures = Path("tests/fixtures/golden")
    versions: dict[str, dict[str, object]] = {}
    for snapshot, filename, timestamp in (
        ("baseline", "baseline.geojson", "2024-01-01T00:00:00Z"),
        ("candidate", candidate_name, "2025-01-01T00:00:00Z"),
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
                "run_id": run_id,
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


def test_golden_validation_persistence_and_repeatability(
    tmp_path: Path, isolated_database: str
) -> None:
    normal_run = _golden_run(tmp_path, "candidate-normal.geojson", "normal")
    fault_run = _golden_run(tmp_path, "candidate-fault.geojson", "fault")
    config_raw = load_config(Path("config/m0.yaml")).model_dump()
    config_raw["areas"][0].update(
        {"bbox": [-0.01, -0.01, 0.03, 0.03], "analysis_crs": "EPSG:32631"}
    )
    config = M0Config.model_validate(config_raw)
    normalize_run(config, normal_run)
    normalize_run(config, fault_run)
    normal_loaded = load_normalized(normal_run / "normalized", isolated_database)
    fault_loaded = load_normalized(fault_run / "normalized", isolated_database)
    normal_baseline = uuid.UUID(normal_loaded["versions"]["baseline"]["id"])
    normal_candidate = uuid.UUID(normal_loaded["versions"]["candidate"]["id"])
    fault_candidate = uuid.UUID(fault_loaded["versions"]["candidate"]["id"])
    settings = ValidationSettings.from_mapping(config.validation.model_dump())

    normal = execute_validation(
        normal_baseline,
        normal_candidate,
        tmp_path / "normal-validation",
        settings=settings,
        database_url=isolated_database,
    )
    fault = execute_validation(
        normal_baseline,
        fault_candidate,
        tmp_path / "fault-validation",
        settings=settings,
        database_url=isolated_database,
    )
    assert normal["status"] == "PASS"
    assert normal["summary"]["issue_count"] == 0
    assert fault["status"] == "FAIL"
    assert fault["summary"]["rule_counts"] == {
        "RG101_ROAD_CLASS_VALID": 1,
        "RG201_DUPLICATE_SEGMENT": 1,
    }

    engine = create_db_engine(isolated_database)
    try:
        with engine.connect() as connection:
            assert (
                connection.execute(select(func.count()).select_from(ValidationRun)).scalar_one()
                == 2
            )
            assert (
                connection.execute(select(func.count()).select_from(ValidationIssue)).scalar_one()
                == 2
            )
    finally:
        engine.dispose()

    second = execute_validation(
        normal_baseline,
        fault_candidate,
        tmp_path / "fault-validation-repeat",
        settings=settings,
        database_url=isolated_database,
    )
    assert second["id"] == fault["id"]
    assert second["imported"] is False
    for filename in ("manifest.json", "summary.json", "issues.json", "issues.geojson"):
        assert (tmp_path / "fault-validation" / filename).read_bytes() == (
            tmp_path / "fault-validation-repeat" / filename
        ).read_bytes()
