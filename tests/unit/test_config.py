from pathlib import Path

from roadguard.config import load_config


def test_m0_config_is_frozen() -> None:
    config = load_config(Path("config/m0.yaml"))
    assert config.area("heidelberg").bbox == (8.6034, 49.3538, 8.7414, 49.4438)
    assert config.area("heidelberg").analysis_crs == "EPSG:32632"
    assert config.snapshots.baseline.isoformat() == "2024-01-01T00:00:00+00:00"
    assert config.snapshots.candidate.isoformat() == "2025-01-01T00:00:00+00:00"
    assert config.source.history_endpoint == "/elementsFullHistory/geometry"
    assert "geometry:line" in config.road_filter
