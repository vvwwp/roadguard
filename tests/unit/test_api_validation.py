from importlib import import_module
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from roadguard import __version__
from roadguard.api import create_app


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    engine = MagicMock()
    api_module = import_module("roadguard.api.app")
    monkeypatch.setattr(api_module, "create_db_engine", lambda _: engine)
    return TestClient(create_app("postgresql+psycopg://unused"))


def test_invalid_query_values_use_uniform_validation_error(client: TestClient) -> None:
    with client:
        for path in (
            "/api/runs?status=NOT_A_STATUS",
            "/api/runs/00000000-0000-0000-0000-000000000000/issues?stage=unknown",
            "/api/runs/00000000-0000-0000-0000-000000000000/issues?severity=critical",
            "/api/runs/00000000-0000-0000-0000-000000000000/changes?change_type=unknown",
            "/api/runs/00000000-0000-0000-0000-000000000000/changes?limit=0",
        ):
            response = client.get(path)
            assert response.status_code == 422
            assert response.json()["error"]["code"] == "validation_error"


def test_invalid_uuid_uses_uniform_validation_error(client: TestClient) -> None:
    with client:
        response = client.get("/api/runs/not-a-uuid")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_invalid_bbox_uses_uniform_domain_error(client: TestClient) -> None:
    with client:
        response = client.get("/api/runs/00000000-0000-0000-0000-000000000000/changes?bbox=bad")
    assert response.status_code == 422
    assert response.json() == {
        "error": {
            "code": "invalid_bbox",
            "message": "bbox must be min_lon,min_lat,max_lon,max_lat",
        }
    }


def test_api_version_matches_package_version(client: TestClient) -> None:
    with client:
        response = client.get("/openapi.json")
    assert response.status_code == 200
    assert response.json()["info"]["version"] == __version__
