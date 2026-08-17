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
from roadguard.gate import GateSettings, execute_gate
from roadguard.graph import GraphSettings, execute_graph_analysis
from roadguard.normalization import normalize_run
from roadguard.storage import create_db_engine, load_normalized
from roadguard.storage.database import database_url
from roadguard.storage.models import GateResult, GraphIssue, GraphRun, MetricResult
from roadguard.validation import ValidationSettings, execute_validation

pytestmark = pytest.mark.skipif(
    os.environ.get("ROADGUARD_DB_TEST") != "1",
    reason="set ROADGUARD_DB_TEST=1 to use PostGIS",
)


def _golden_run(root: Path) -> Path:
    run = root / "network-fault"
    snapshots = run / "snapshots"
    snapshots.mkdir(parents=True)
    fixtures = Path("tests/fixtures/golden")
    versions: dict[str, dict[str, object]] = {}
    for snapshot, filename, timestamp in (
        ("baseline", "baseline.geojson", "2024-01-01T00:00:00Z"),
        ("candidate", "candidate-network-fault.geojson", "2025-01-01T00:00:00Z"),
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
                "run_id": "network-fault",
                "area": {
                    "id": "heidelberg",
                    "name": "Heidelberg",
                    "bbox": [-0.01, -0.01, 0.03, 0.03],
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


def test_network_fault_changes_metrics_and_fails_gate_repeatably(
    tmp_path: Path, isolated_database: str
) -> None:
    run = _golden_run(tmp_path)
    config_raw = load_config(Path("config/m0.yaml")).model_dump()
    config_raw["areas"][0].update(
        {"bbox": [-0.01, -0.01, 0.03, 0.03], "analysis_crs": "EPSG:32631"}
    )
    config = M0Config.model_validate(config_raw)
    normalize_run(config, run)
    loaded = load_normalized(run / "normalized", isolated_database)
    baseline_id = uuid.UUID(loaded["versions"]["baseline"]["id"])
    candidate_id = uuid.UUID(loaded["versions"]["candidate"]["id"])

    validation = execute_validation(
        baseline_id,
        candidate_id,
        tmp_path / "validation",
        settings=ValidationSettings.from_mapping(config.validation.model_dump()),
        database_url=isolated_database,
    )
    graph_settings = GraphSettings.from_mapping(config.graph.model_dump())
    graph = execute_graph_analysis(
        baseline_id,
        candidate_id,
        tmp_path / "graph",
        settings=graph_settings,
        database_url=isolated_database,
    )
    gate_settings = GateSettings.from_mapping(config.gate.model_dump())
    gate = execute_gate(
        uuid.UUID(validation["id"]),
        uuid.UUID(graph["id"]),
        tmp_path / "gate",
        settings=gate_settings,
        database_url=isolated_database,
    )

    assert validation["status"] == "PASS"
    assert validation["summary"]["issue_count"] == 0
    assert graph["summary"]["rule_counts"] == {
        "RG302_ROUTE_STRETCH": 5,
        "RG303_SMALL_EDIT_LARGE_IMPACT": 1,
    }
    assert graph["summary"]["impact"]["route_stretch_pair_count"] == 5
    assert gate["status"] == "FAIL"
    assert any(
        item["rule_id"] == "RG303_SMALL_EDIT_LARGE_IMPACT" and item["action"] == "FAIL"
        for item in gate["triggered_rules"]
    )

    engine = create_db_engine(isolated_database)
    try:
        with engine.connect() as connection:
            assert connection.execute(select(func.count()).select_from(GraphRun)).scalar_one() == 1
            assert (
                connection.execute(select(func.count()).select_from(GraphIssue)).scalar_one() == 6
            )
            assert (
                connection.execute(select(func.count()).select_from(MetricResult)).scalar_one()
                == 13
            )
            assert (
                connection.execute(select(func.count()).select_from(GateResult)).scalar_one() == 1
            )
    finally:
        engine.dispose()

    repeated_graph = execute_graph_analysis(
        baseline_id,
        candidate_id,
        tmp_path / "graph-repeat",
        settings=graph_settings,
        database_url=isolated_database,
    )
    repeated_gate = execute_gate(
        uuid.UUID(validation["id"]),
        uuid.UUID(repeated_graph["id"]),
        tmp_path / "gate-repeat",
        settings=gate_settings,
        database_url=isolated_database,
    )
    assert repeated_graph["id"] == graph["id"]
    assert repeated_graph["imported"] is False
    assert repeated_gate["id"] == gate["id"]
    assert repeated_gate["imported"] is False
    for filename in (
        "manifest.json",
        "summary.json",
        "metrics.json",
        "samples.json",
        "issues.json",
        "issues.geojson",
    ):
        assert (tmp_path / "graph" / filename).read_bytes() == (
            tmp_path / "graph-repeat" / filename
        ).read_bytes()
    for filename in ("manifest.json", "gate.json"):
        assert (tmp_path / "gate" / filename).read_bytes() == (
            tmp_path / "gate-repeat" / filename
        ).read_bytes()
