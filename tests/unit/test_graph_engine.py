import json
from dataclasses import replace
from pathlib import Path

from pyproj import Transformer
from shapely.geometry import LineString

from roadguard.graph import GraphSettings, analyze_graph_versions, build_road_graph
from roadguard.normalization import NormalizedFeature
from roadguard.normalization.pipeline import _normalize_feature

ANALYSIS_CRS = "EPSG:32631"


def _fixture_features(filename: str) -> list[NormalizedFeature]:
    document = json.loads((Path("tests/fixtures/golden") / filename).read_text(encoding="utf-8"))
    transformer = Transformer.from_crs("EPSG:4326", ANALYSIS_CRS, always_xy=True)
    return [_normalize_feature(item, transformer) for item in document["features"]]


def _feature(source_id: str, coordinates: list[tuple[float, float]]) -> NormalizedFeature:
    line = LineString(coordinates)
    return NormalizedFeature(
        normalized_id=f"osm:{source_id}",
        source_id=source_id,
        source_version=1,
        valid_from="2024-01-01T00:00:00Z",
        valid_to="2025-01-01T00:00:00Z",
        road_class="residential",
        name=None,
        oneway_direction="both",
        maxspeed_raw=None,
        tags={"highway": "residential"},
        geometry=line.wkb,
        length_m=1.0,
    )


def test_graph_splits_intersections_and_retains_source_mapping() -> None:
    graph = build_road_graph(
        [
            _feature("way/horizontal", [(0.0, 0.0), (0.02, 0.0)]),
            _feature("way/vertical", [(0.01, -0.01), (0.01, 0.01)]),
        ],
        analysis_crs=ANALYSIS_CRS,
        settings=GraphSettings(min_edge_length_m=0.1),
    )

    assert graph.graph.number_of_nodes() == 5
    assert graph.graph.number_of_edges() == 8
    assert len(graph.source_edge_ids["way/horizontal"]) == 4
    assert len(graph.source_edge_ids["way/vertical"]) == 4

    oneway = build_road_graph(
        [
            replace(
                _feature("way/oneway", [(0.0, 0.0), (0.01, 0.0)]),
                oneway_direction="forward",
            )
        ],
        analysis_crs=ANALYSIS_CRS,
    )
    assert oneway.graph.number_of_edges() == 1


def test_reachability_loss_requires_mapped_candidate_anchors() -> None:
    bridge = _feature("way/bridge", [(0.0, 0.0), (0.01, 0.0)])
    left = _feature("way/left", [(0.0, 0.0), (0.0, 0.01)])
    right = _feature("way/right", [(0.01, 0.0), (0.01, 0.01)])
    result = analyze_graph_versions(
        [bridge, left, right],
        [left, right],
        analysis_crs=ANALYSIS_CRS,
        settings=GraphSettings(sample_pair_count=100),
        identity="reachability-loss",
    )

    assert result.summary["sampling"]["mapped_pair_count"] == 12
    assert result.summary["sampling"]["excluded_pair_count"] == 0
    assert result.summary["rule_counts"]["RG301_REACHABILITY_LOSS"] == 8


def test_golden_network_impact_and_repeatability() -> None:
    baseline = _fixture_features("baseline.geojson")
    normal = _fixture_features("candidate-normal.geojson")
    network_fault = _fixture_features("candidate-network-fault.geojson")
    settings = GraphSettings(sample_pair_count=300)

    normal_result = analyze_graph_versions(
        baseline,
        normal,
        analysis_crs=ANALYSIS_CRS,
        settings=settings,
        identity="normal",
    )
    first = analyze_graph_versions(
        baseline,
        network_fault,
        analysis_crs=ANALYSIS_CRS,
        settings=settings,
        identity="network-fault",
    )
    second = analyze_graph_versions(
        baseline,
        network_fault,
        analysis_crs=ANALYSIS_CRS,
        settings=settings,
        identity="network-fault",
    )

    assert normal_result.summary["rule_counts"] == {}
    assert first.summary["rule_counts"] == {
        "RG302_ROUTE_STRETCH": 5,
        "RG303_SMALL_EDIT_LARGE_IMPACT": 1,
    }
    assert first.summary["sampling"] == {
        "requested_pair_count": 300,
        "selected_pair_count": 56,
        "mapped_pair_count": 56,
        "excluded_pair_count": 0,
        "mapping_loss_ratio": 0.0,
        "seed": 20260817,
    }
    rg303 = next(issue for issue in first.issues if issue.rule_id.startswith("RG303"))
    assert rg303.feature_source_ids == ("way/1005",)
    assert rg303.evidence["source_id"] == "way/1005"
    assert first.baseline_graph.source_edge_ids["way/1005"] == (
        "way/1005:0:forward",
        "way/1005:0:reverse",
    )
    assert first.summary == second.summary
    assert first.samples == second.samples
    assert first.issues == second.issues


def test_candidate_anchor_mapping_loss_is_a_structured_warning() -> None:
    baseline = [_feature("way/road", [(0.0, 0.0), (0.01, 0.0)])]
    shifted = [_feature("way/road", [(0.0, 0.001), (0.01, 0.001)])]
    settings = GraphSettings(
        min_edge_length_m=0.1,
        sample_pair_count=10,
        sample_snap_tolerance_m=1.0,
        mapping_loss_warn_ratio=0.05,
    )

    result = analyze_graph_versions(
        baseline,
        shifted,
        analysis_crs=ANALYSIS_CRS,
        settings=settings,
        identity="mapping-loss",
    )
    issue = next(issue for issue in result.issues if issue.rule_id == "RG304_SAMPLE_MAPPING_LOSS")
    metrics = {metric.name: metric.value for metric in result.metrics}

    assert issue.severity == "warning"
    assert issue.actual == {"excluded_pair_count": 2, "mapping_loss_ratio": 1.0}
    assert issue.expected == {"max_mapping_loss_ratio": 0.05}
    assert result.summary["sampling"]["mapping_loss_ratio"] == 1.0
    assert metrics["mapping_loss_pair_ratio"] == 1.0
