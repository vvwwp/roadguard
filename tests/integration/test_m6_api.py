import json
import os
import runpy
import uuid
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from psycopg import sql

from roadguard.api import create_app
from roadguard.reporting import export_run_report
from roadguard.storage.database import database_url

seed_m6_demo = runpy.run_path(str(Path("scripts/seed_m6_demo.py")), run_name="roadguard_m6_seed")[
    "main"
]

pytestmark = pytest.mark.skipif(
    os.environ.get("ROADGUARD_DB_TEST") != "1",
    reason="set ROADGUARD_DB_TEST=1 to use PostGIS",
)


@pytest.fixture
def isolated_database() -> str:
    name = f"roadguard_m6_{uuid.uuid4().hex[:12]}"
    base_url = database_url()
    admin_url = base_url.replace("postgresql+psycopg://", "postgresql://", 1)
    admin_url = admin_url.rsplit("/", 1)[0] + "/postgres"
    with psycopg.connect(admin_url, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {} ").format(sql.Identifier(name)))
    url = base_url.rsplit("/", 1)[0] + f"/{name}"
    config = Config(str(Path("alembic.ini")))
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, "head")
    try:
        yield url
    finally:
        with psycopg.connect(admin_url, autocommit=True) as connection:
            connection.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
            )


def test_m6_api_navigates_runs_and_geojson_evidence(
    tmp_path: Path, isolated_database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ROADGUARD_DATABASE_URL", isolated_database)
    seed_m6_demo()
    seed_m6_demo()

    with TestClient(create_app(isolated_database)) as client:
        assert client.get("/health").json()["schema_revision"] == "0005_m8"
        areas = client.get("/api/areas").json()
        assert areas["items"][0]["id"] == "m6-golden"
        versions = client.get("/api/versions", params={"area_id": "m6-golden"}).json()
        assert versions["page"]["total"] == 4

        runs = client.get("/api/runs").json()
        assert runs["page"]["total"] == 3
        pass_run = next(item for item in runs["items"] if item["status"] == "PASS")
        fault_run = next(
            item
            for item in runs["items"]
            if item["status"] == "FAIL" and item["candidate_feature_count"] == 8
        )

        detail = client.get(f"/api/runs/{pass_run['id']}").json()
        assert detail["diff"]["id"] == pass_run["diff_run_id"]
        changes_response = client.get(f"/api/runs/{pass_run['id']}/changes")
        issues_response = client.get(f"/api/runs/{pass_run['id']}/issues")
        assert changes_response.status_code == 200
        assert changes_response.json()["type"] == "FeatureCollection"
        assert changes_response.json()["page"]["total"] == 2
        assert issues_response.json()["page"]["total"] == 0

        first_change = client.get(f"/api/runs/{pass_run['id']}/changes", params={"limit": 1}).json()
        second_change = client.get(
            f"/api/runs/{pass_run['id']}/changes", params={"limit": 1, "offset": 1}
        ).json()
        assert first_change["page"]["next_offset"] == 1
        assert second_change["page"]["next_offset"] is None
        assert first_change["features"][0]["id"] != second_change["features"][0]["id"]

        added = client.get(
            f"/api/runs/{pass_run['id']}/changes", params={"change_type": "added"}
        ).json()
        assert added["page"]["total"] == 1
        assert added["features"][0]["properties"]["change_type"] == "added"
        outside = client.get(
            f"/api/runs/{pass_run['id']}/changes", params={"bbox": "10,10,11,11"}
        ).json()
        assert outside["page"]["total"] == 0
        assert outside["features"] == []

        assert client.get(f"/api/runs/{pass_run['id']}/gate").json()["status"] == "PASS"
        assert isinstance(client.get(f"/api/runs/{pass_run['id']}/metrics").json()["items"], list)

        filtered = client.get(
            f"/api/runs/{fault_run['id']}/issues",
            params=[("stage", "validation"), ("severity", "error")],
        )
        assert filtered.status_code == 200
        assert filtered.json()["page"]["total"] >= 1
        assert all(
            feature["properties"]["stage"] == "validation"
            for feature in filtered.json()["features"]
        )

        report = client.get(f"/api/runs/{fault_run['id']}/report").json()
        assert (
            report["counts"]["changes"]
            == client.get(f"/api/runs/{fault_run['id']}/changes").json()["page"]["total"]
        )
        assert (
            report["counts"]["issues"]
            == client.get(f"/api/runs/{fault_run['id']}/issues").json()["page"]["total"]
        )
        exported = export_run_report(
            uuid.UUID(fault_run["id"]),
            tmp_path / "report",
            database_url=isolated_database,
        )
        exported_report = json.loads(
            (Path(exported["out_dir"]) / "report.json").read_text(encoding="utf-8")
        )
        assert (
            (Path(exported["out_dir"]) / "report.csv")
            .read_text(encoding="utf-8")
            .startswith("section,name,value,unit")
        )
        assert (
            (Path(exported["out_dir"]) / "report.md")
            .read_text(encoding="utf-8")
            .startswith("# RoadGuard Run Report")
        )
        assert exported_report["counts"] == report["counts"]
        assert exported_report["gate"]["status"] == report["gate"]["status"]

        assert (
            client.get(f"/api/runs/{fault_run['id']}/changes", params={"bbox": "bad"}).status_code
            == 422
        )
        assert client.get("/api/runs/00000000-0000-0000-0000-000000000000").status_code == 404

        # A gate can exist without a consistently linked diff (for example a
        # legacy run imported before diff evidence was persisted). The API must
        # report that explicitly instead of guessing another diff run.
        psycopg_url = isolated_database.replace("postgresql+psycopg://", "postgresql://", 1)
        with psycopg.connect(psycopg_url, autocommit=True) as connection:
            connection.execute(
                "UPDATE validation_run SET diff_run_id = NULL WHERE id = %s",
                (uuid.UUID(fault_run["validation_run_id"]),),
            )
            connection.execute(
                "UPDATE graph_run SET diff_run_id = NULL WHERE id = %s",
                (uuid.UUID(fault_run["graph_run_id"]),),
            )
        unavailable = client.get(f"/api/runs/{fault_run['id']}/changes")
        assert unavailable.status_code == 409
        assert unavailable.json()["error"]["code"] == "evidence_unavailable"
