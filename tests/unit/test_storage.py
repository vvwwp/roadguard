from roadguard.storage import database_url, dataset_version_id


def test_dataset_version_id_is_deterministic() -> None:
    first = dataset_version_id("heidelberg", "2024-01-01T00:00:00Z", "a" * 64, "b" * 64)
    second = dataset_version_id("heidelberg", "2024-01-01T00:00:00Z", "a" * 64, "b" * 64)
    changed = dataset_version_id("heidelberg", "2024-01-01T00:00:00Z", "a" * 64, "c" * 64)
    assert first == second
    assert first != changed


def test_database_url_prefers_explicit_and_supports_component_env(monkeypatch: object) -> None:
    assert database_url("postgresql+psycopg://example") == "postgresql+psycopg://example"
    monkeypatch.setenv("ROADGUARD_DB_USER", "roaduser")  # type: ignore[attr-defined]
    monkeypatch.setenv("ROADGUARD_DB_PASSWORD", "secret")  # type: ignore[attr-defined]
    monkeypatch.setenv("ROADGUARD_DB_HOST", "db")  # type: ignore[attr-defined]
    monkeypatch.setenv("ROADGUARD_DB_PORT", "5433")  # type: ignore[attr-defined]
    monkeypatch.setenv("ROADGUARD_DB_NAME", "roadguard_test")  # type: ignore[attr-defined]
    monkeypatch.delenv("ROADGUARD_DATABASE_URL", raising=False)  # type: ignore[attr-defined]
    assert database_url() == "postgresql+psycopg://roaduser:secret@db:5433/roadguard_test"
