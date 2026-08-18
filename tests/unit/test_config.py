from pathlib import Path

from roadguard.config import load_config


def test_m0_config_is_frozen() -> None:
    config = load_config(Path("config/m0.yaml"))
    assert config.project_version == "0.2.0rc2"
    assert config.area("heidelberg").bbox == (8.6034, 49.3538, 8.7414, 49.4438)
    assert config.area("heidelberg").analysis_crs == "EPSG:32632"
    assert config.snapshots.baseline.isoformat() == "2024-01-01T00:00:00+00:00"
    assert config.snapshots.candidate.isoformat() == "2025-01-01T00:00:00+00:00"
    assert config.source.history_endpoint == "/elementsFullHistory/geometry"
    assert "geometry:line" in config.road_filter
    assert config.diff.geometry_tolerance_m == 3.0
    assert config.diff.overlap_ratio == 0.8
    assert config.validation.duplicate_overlap_ratio == 0.95
    assert "residential" in config.validation.allowed_road_classes
    assert config.graph.sample_pair_count == 300
    assert config.graph.route_stretch_ratio == 0.25
    assert config.gate.fail_on_graph_error is True
