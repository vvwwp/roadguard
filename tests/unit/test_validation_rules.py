import json
from pathlib import Path

from pyproj import Transformer
from shapely.geometry import LineString, Point
from shapely.ops import transform

from roadguard.normalization import NormalizedFeature
from roadguard.validation import ValidationSettings, validate_features

ANALYSIS_CRS = "EPSG:32632"
_TO_WGS84 = Transformer.from_crs(ANALYSIS_CRS, "EPSG:4326", always_xy=True)
_TO_ANALYSIS = Transformer.from_crs("EPSG:4326", ANALYSIS_CRS, always_xy=True)


def _coordinates(*points: tuple[float, float]) -> list[tuple[float, float]]:
    return [tuple(_TO_WGS84.transform(*point)) for point in points]


def _feature(
    source_id: str,
    points: list[tuple[float, float]],
    *,
    road_class: str = "residential",
    name: str | None = "Test Road",
    maxspeed: str | None = "30",
    oneway_direction: str = "both",
    geometry: bytes | None = None,
    length_m: float | None = None,
    tags: dict[str, str] | None = None,
) -> NormalizedFeature:
    line = LineString(points)
    projected = transform(_TO_ANALYSIS.transform, line)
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
        tags={"highway": road_class, **(tags or {})},
        geometry=line.wkb if geometry is None else geometry,
        length_m=float(projected.length) if length_m is None else length_m,
    )


def _rules(
    baseline: list[NormalizedFeature], candidate: list[NormalizedFeature], **kwargs: object
) -> list[str]:
    return [
        issue.rule_id
        for issue in validate_features(
            baseline,
            candidate,
            analysis_crs=ANALYSIS_CRS,
            **kwargs,
        ).issues
    ]


def _fixture_features(path: Path) -> list[NormalizedFeature]:
    document = json.loads(path.read_text(encoding="utf-8"))
    features: list[NormalizedFeature] = []
    for item in document["features"]:
        properties = item["properties"]
        oneway = properties.get("oneway")
        direction = {"yes": "forward", "-1": "reverse", "no": "both"}.get(oneway, "unknown")
        features.append(
            _feature(
                properties["@osmId"],
                [tuple(point) for point in item["geometry"]["coordinates"]],
                road_class=properties["highway"],
                name=properties.get("name"),
                maxspeed=properties.get("maxspeed"),
                oneway_direction=direction,
            )
        )
    return features


def test_golden_rules_trigger_only_m3_faults() -> None:
    root = Path("tests/fixtures/golden")
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    baseline = _fixture_features(root / "baseline.geojson")
    normal = _fixture_features(root / "candidate-normal.geojson")
    fault = _fixture_features(root / "candidate-fault.geojson")
    bbox = (-0.01, -0.01, 0.03, 0.03)

    normal_result = validate_features(baseline, normal, analysis_crs=ANALYSIS_CRS, study_bbox=bbox)
    fault_result = validate_features(baseline, fault, analysis_crs=ANALYSIS_CRS, study_bbox=bbox)
    assert (
        normal_result.summary["rule_counts"]
        == manifest["expected"]["normal_validation"]["rule_counts"]
    )
    assert (
        fault_result.summary["rule_counts"]
        == manifest["expected"]["fault_validation"]["rule_counts"]
    )


def test_structural_geometry_and_semantic_rules() -> None:
    inside = _feature("way/1", _coordinates((450000, 5460000), (450010, 5460000)))
    outside = _feature("way/2", _coordinates((451000, 5460000), (451010, 5460000)))
    invalid_geometry = _feature(
        "way/3",
        _coordinates((450020, 5460000), (450030, 5460000)),
        geometry=Point(8.68, 49.4).wkb,
    )
    short = _feature("way/4", _coordinates((450040, 5460000), (450040.5, 5460000)))
    invalid_class = _feature(
        "way/5", _coordinates((450050, 5460000), (450060, 5460000)), road_class="not-a-road"
    )
    invalid_oneway = _feature(
        "way/6",
        _coordinates((450070, 5460000), (450080, 5460000)),
        oneway_direction="sideways",
    )
    baseline = [inside, _feature("way/4", _coordinates((450040, 5460000), (450060, 5460000)))]
    candidate = [inside, inside, outside, invalid_geometry, short, invalid_class, invalid_oneway]
    rules = _rules(
        baseline,
        candidate,
        study_bbox=(8.67, 49.39, 8.69, 49.41),
    )

    assert "RG001_REQUIRED_ID" in rules
    assert "RG002_GEOMETRY_VALID" in rules
    assert "RG003_COORDINATE_BOUNDS" in rules
    assert "RG004_LENGTH_OUTLIER" in rules
    assert "RG101_ROAD_CLASS_VALID" in rules
    assert "RG102_ONEWAY_TRANSITION" in rules


def test_version_regression_rules_and_deterministic_issue_ids() -> None:
    baseline = [
        _feature(
            "way/1",
            _coordinates((450000, 5460000), (450010, 5460000)),
            oneway_direction="forward",
        ),
        _feature("way/2", _coordinates((450010, 5460000), (450020, 5460000))),
    ]
    candidate = [
        _feature(
            "way/1",
            _coordinates((450000, 5460000), (450010, 5460000)),
            name=None,
            oneway_direction="reverse",
        ),
        _feature("way/2", _coordinates((450030, 5460000), (450040, 5460000))),
    ]
    first = validate_features(baseline, candidate, analysis_crs=ANALYSIS_CRS)
    second = validate_features(baseline, candidate, analysis_crs=ANALYSIS_CRS)
    rules = [issue.rule_id for issue in first.issues]

    assert "RG102_ONEWAY_TRANSITION" in rules
    assert "RG103_ATTRIBUTE_REGRESSION" in rules
    assert "RG203_COMPONENT_REGRESSION" in rules
    assert [issue.id for issue in first.issues] == [issue.id for issue in second.issues]


def test_oneway_transition_is_review_warning_but_invalid_enum_is_error() -> None:
    baseline = [
        _feature(
            "way/review",
            _coordinates((450000, 5460000), (450010, 5460000)),
            oneway_direction="forward",
        )
    ]
    candidate = [
        _feature(
            "way/review",
            _coordinates((450000, 5460000), (450010, 5460000)),
            oneway_direction="both",
        ),
        _feature(
            "way/invalid",
            _coordinates((450020, 5460000), (450030, 5460000)),
            oneway_direction="sideways",
        ),
    ]

    result = validate_features(baseline, candidate, analysis_crs=ANALYSIS_CRS)
    issues = {
        issue.feature_source_ids[0]: issue
        for issue in result.issues
        if issue.rule_id == "RG102_ONEWAY_TRANSITION"
    }

    assert issues["way/review"].severity == "warning"
    assert issues["way/invalid"].severity == "error"


def test_attribute_regression_respects_dataset_threshold() -> None:
    baseline = [
        _feature(
            f"way/{index}",
            _coordinates((450000 + index * 20, 5460000), (450010 + index * 20, 5460000)),
        )
        for index in range(3)
    ]
    candidate = [
        _feature(
            f"way/{index}",
            _coordinates((450000 + index * 20, 5460000), (450010 + index * 20, 5460000)),
            name=None if index == 0 else "Test Road",
        )
        for index in range(3)
    ]

    assert "RG103_ATTRIBUTE_REGRESSION" not in _rules(baseline, candidate)


def test_component_regression_keeps_disconnected_roads_separate_after_snapping() -> None:
    first = _feature("way/1", _coordinates((450000, 5460000), (450010, 5460000)))
    snapped = _feature("way/2", _coordinates((450010.5, 5460000), (450020, 5460000)))
    disconnected = _feature("way/3", _coordinates((450100, 5460000), (450110, 5460000)))

    assert "RG203_COMPONENT_REGRESSION" in _rules(
        [first, snapped],
        [first, snapped, disconnected],
    )


def test_topology_rules_respect_connection_tolerance() -> None:
    first = _feature("way/1", _coordinates((450000, 5460000), (450010, 5460000)))
    duplicate = _feature("way/2", _coordinates((450000, 5460000), (450010, 5460000)))
    near = _feature("way/3", _coordinates((450010.5, 5460000), (450020, 5460000)))
    settings = ValidationSettings(near_miss_tolerance_m=1.0)
    rules = _rules([first, near], [first, duplicate, near], settings=settings)

    assert "RG201_DUPLICATE_SEGMENT" in rules
    assert "RG202_NEAR_MISS_ENDPOINT" in rules


def test_coordinate_bounds_accepts_complete_crossing_way_and_rejects_disjoint_geometry() -> None:
    crossing = _feature("way/crossing", [(8.66, 49.40), (8.70, 49.40)])
    disjoint = _feature("way/disjoint", [(8.80, 49.40), (8.81, 49.40)])

    result = validate_features(
        [],
        [crossing, disjoint],
        analysis_crs=ANALYSIS_CRS,
        study_bbox=(8.67, 49.39, 8.69, 49.41),
    )
    issues = [issue for issue in result.issues if issue.rule_id == "RG003_COORDINATE_BOUNDS"]

    assert [issue.feature_source_ids for issue in issues] == [("way/disjoint",)]
    assert issues[0].actual == {"intersects_study_area_buffer": False}


def test_duplicate_overlap_is_bounded_and_requires_symmetric_coverage() -> None:
    long = _feature("way/long", _coordinates((450000, 5460000), (450100, 5460000)))
    short = _feature("way/short", _coordinates((450049.7, 5460000), (450050.4, 5460000)))
    duplicate = _feature("way/duplicate", _coordinates((450000, 5460000), (450100, 5460000)))

    short_result = validate_features([], [long, short], analysis_crs=ANALYSIS_CRS)
    duplicate_result = validate_features([], [long, duplicate], analysis_crs=ANALYSIS_CRS)
    short_issues = [
        issue for issue in short_result.issues if issue.rule_id == "RG201_DUPLICATE_SEGMENT"
    ]
    duplicate_issues = [
        issue for issue in duplicate_result.issues if issue.rule_id == "RG201_DUPLICATE_SEGMENT"
    ]

    assert short_issues == []
    assert len(duplicate_issues) == 1
    assert duplicate_issues[0].actual == {
        "overlap_ratio": 1.0,
        "first_coverage_ratio": 1.0,
        "second_coverage_ratio": 1.0,
    }


def test_duplicate_rule_exempts_explicitly_different_vertical_layers() -> None:
    ground = _feature(
        "way/ground",
        _coordinates((450000, 5460000), (450100, 5460000)),
        tags={"layer": "0"},
    )
    bridge = _feature(
        "way/bridge",
        _coordinates((450000, 5460000), (450100, 5460000)),
        tags={"layer": "1", "bridge": "yes"},
    )

    result = validate_features([], [ground, bridge], analysis_crs=ANALYSIS_CRS)

    assert [issue for issue in result.issues if issue.rule_id == "RG201_DUPLICATE_SEGMENT"] == []
