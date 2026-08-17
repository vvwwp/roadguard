import json
from pathlib import Path

import pytest
from pyproj import Transformer
from shapely.geometry import LineString
from shapely.ops import transform

from roadguard.diff import DiffSettings, compute_diff
from roadguard.normalization import NormalizedFeature


def _feature(
    source_id: str,
    coordinates: list[tuple[float, float]],
    *,
    road_class: str = "residential",
    name: str | None = "Test Road",
    maxspeed: str | None = None,
    tags: dict[str, str] | None = None,
    oneway_direction: str = "unknown",
) -> NormalizedFeature:
    line = LineString(coordinates)
    projected = transform(
        Transformer.from_crs("EPSG:4326", "EPSG:32632", always_xy=True).transform,
        line,
    )
    feature_tags = {"highway": road_class}
    if name is not None:
        feature_tags["name"] = name
    if maxspeed is not None:
        feature_tags["maxspeed"] = maxspeed
    feature_tags.update(tags or {})
    return NormalizedFeature(
        normalized_id=f"osm:{source_id}",
        source_id=source_id,
        source_version=1,
        valid_from="2024-01-01T00:00:00Z",
        valid_to="2025-01-01T00:00:00Z",
        road_class=road_class,
        name=name,
        oneway_direction=oneway_direction,
        maxspeed_raw=maxspeed,
        tags=feature_tags,
        geometry=line.wkb,
        length_m=float(projected.length),
    )


def _fixture_features(path: Path) -> list[NormalizedFeature]:
    document = json.loads(path.read_text(encoding="utf-8"))
    features: list[NormalizedFeature] = []
    for item in document["features"]:
        properties = item["properties"]
        coordinates = [tuple(point) for point in item["geometry"]["coordinates"]]
        oneway = properties.get("oneway")
        direction = (
            "forward"
            if oneway == "yes"
            else "reverse"
            if oneway == "-1"
            else "both"
            if oneway == "no"
            else "unknown"
        )
        feature = _feature(
            properties["@osmId"],
            coordinates,
            road_class=properties["highway"],
            name=properties.get("name"),
            maxspeed=properties.get("maxspeed"),
            tags={
                key: value
                for key, value in properties.items()
                if not key.startswith("@") and key not in {"highway", "name", "maxspeed"}
            },
        )
        features.append(
            NormalizedFeature(
                **{
                    **feature.__dict__,
                    "source_version": int(properties["@version"]),
                    "oneway_direction": direction,
                }
            )
        )
    return features


def test_golden_diffs_match_manifest_contract() -> None:
    root = Path("tests/fixtures/golden")
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    baseline = _fixture_features(root / manifest["baseline"]["path"])
    for name, expected_name in (("normal", "normal_diff"), ("fault", "fault_diff")):
        candidate = _fixture_features(root / manifest["candidates"][name]["path"])
        result = compute_diff(baseline, candidate, analysis_crs="EPSG:32632")
        assert result.summary["change_counts"] == manifest["expected"][expected_name]

    normal = compute_diff(
        baseline,
        _fixture_features(root / manifest["candidates"]["normal"]["path"]),
        analysis_crs="EPSG:32632",
    )
    speed_change = next(
        change for change in normal.changes if change.change_type == "attribute_changed"
    )
    assert speed_change.baseline_ids == ("way/1006",)
    assert speed_change.changed_fields == {"maxspeed_raw": {"before": "30", "after": "40"}}


def test_id_anchored_split_consumes_added_segments() -> None:
    baseline = [_feature("way/1", [(8.68, 49.40), (8.686, 49.40)])]
    candidate = [
        _feature("way/1", [(8.68, 49.40), (8.682, 49.40)]),
        _feature("way/2", [(8.682, 49.40), (8.686, 49.40)]),
    ]
    result = compute_diff(baseline, candidate, analysis_crs="EPSG:32632")
    assert result.summary["change_counts"]["split"] == 1
    assert result.summary["change_counts"]["added"] == 0
    change = result.changes[0]
    assert change.match_level == "geometry_overlap"
    assert change.match_direction == "one_to_many"
    assert change.baseline_ids == ("way/1",)
    assert change.candidate_ids == ("way/1", "way/2")


def test_id_anchored_merge_consumes_removed_segments() -> None:
    baseline = [
        _feature("way/1", [(8.68, 49.40), (8.682, 49.40)]),
        _feature("way/2", [(8.682, 49.40), (8.686, 49.40)]),
    ]
    candidate = [_feature("way/1", [(8.68, 49.40), (8.686, 49.40)])]
    result = compute_diff(baseline, candidate, analysis_crs="EPSG:32632")
    assert result.summary["change_counts"]["merge"] == 1
    assert result.summary["change_counts"]["removed"] == 0
    change = result.changes[0]
    assert change.match_direction == "many_to_one"
    assert change.baseline_ids == ("way/1", "way/2")
    assert change.candidate_ids == ("way/1",)


def test_unmatched_geometry_overlap_detects_split_and_reidentification() -> None:
    baseline = [
        _feature("way/old-split", [(8.68, 49.40), (8.686, 49.40)]),
        _feature("way/old-id", [(8.68, 49.401), (8.686, 49.401)]),
    ]
    candidate = [
        _feature("way/new-a", [(8.68, 49.40), (8.683, 49.40)]),
        _feature("way/new-b", [(8.683, 49.40), (8.686, 49.40)]),
        _feature("way/new-id", [(8.68, 49.401), (8.686, 49.401)]),
    ]
    result = compute_diff(baseline, candidate, analysis_crs="EPSG:32632")
    assert result.summary["change_counts"]["split"] == 1
    assert result.summary["change_counts"]["attribute_changed"] == 1
    reidentified = next(
        change for change in result.changes if change.change_type == "attribute_changed"
    )
    assert reidentified.changed_fields["source_id"] == {
        "before": "way/old-id",
        "after": "way/new-id",
    }


def test_geometry_tolerance_and_combined_change_evidence() -> None:
    baseline = [_feature("way/1", [(8.68, 49.40), (8.686, 49.40)], maxspeed="30")]
    candidate = [
        _feature(
            "way/1",
            [(8.68, 49.4001), (8.686, 49.4001)],
            maxspeed="40",
        )
    ]
    result = compute_diff(
        baseline,
        candidate,
        analysis_crs="EPSG:32632",
        settings=DiffSettings(geometry_tolerance_m=3.0),
    )
    change = result.changes[0]
    assert change.change_type == "geometry_and_attribute_changed"
    assert change.hausdorff_distance_m is not None
    assert change.hausdorff_distance_m > 3.0
    assert change.changed_fields["maxspeed_raw"] == {"before": "30", "after": "40"}
    assert change.grid_cell.startswith("EPSG:32632:")


def test_directional_geometry_reversal_is_not_hidden_by_hausdorff_distance() -> None:
    coordinates = [(8.68, 49.40), (8.686, 49.40)]
    baseline = [_feature("way/1", coordinates, oneway_direction="forward")]
    candidate = [_feature("way/1", list(reversed(coordinates)), oneway_direction="forward")]
    result = compute_diff(baseline, candidate, analysis_crs="EPSG:32632")
    change = result.changes[0]
    assert change.change_type == "geometry_changed"
    assert change.hausdorff_distance_m == 0.0
    assert change.evidence["orientation_reversed"] is True


def test_diff_settings_and_duplicate_ids_are_rejected() -> None:
    with pytest.raises(ValueError, match="overlap_ratio"):
        DiffSettings(overlap_ratio=0.0)
    duplicate = _feature("way/1", [(8.68, 49.40), (8.686, 49.40)])
    with pytest.raises(ValueError, match="duplicate source_id"):
        compute_diff([duplicate, duplicate], [], analysis_crs="EPSG:32632")
