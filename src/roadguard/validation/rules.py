"""Deterministic M3 quality rules for normalized road versions.

The rules deliberately return candidate anomalies with evidence. They do not
claim that every anomaly is an editing error; human review remains part of the
MVP contract.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID, uuid5

from pyproj import Transformer
from shapely import from_wkb  # type: ignore[import-untyped]
from shapely.geometry import LineString, Point, Polygon  # type: ignore[import-untyped]
from shapely.ops import transform, unary_union  # type: ignore[import-untyped]
from shapely.strtree import STRtree  # type: ignore[import-untyped]

from roadguard.normalization import NormalizedFeature

Severity = Literal["error", "warning"]
VALIDATION_ENGINE_VERSION = "m8-validation/v3"
ISSUE_NAMESPACE = UUID("3c00a8e2-6da5-4c3f-9b56-43fd6ab5ccde")


@dataclass(frozen=True)
class RuleDefinition:
    rule_id: str
    description: str
    severity: Severity


RULE_DEFINITIONS: tuple[RuleDefinition, ...] = (
    RuleDefinition("RG001_REQUIRED_ID", "source ID is present and unique", "error"),
    RuleDefinition("RG002_GEOMETRY_VALID", "candidate geometry is a valid LineString", "error"),
    RuleDefinition("RG003_COORDINATE_BOUNDS", "geometry stays within the study area", "error"),
    RuleDefinition(
        "RG004_LENGTH_OUTLIER", "length is non-zero and not an extreme version change", "warning"
    ),
    RuleDefinition(
        "RG101_ROAD_CLASS_VALID", "road class belongs to the configured allow-list", "error"
    ),
    RuleDefinition(
        "RG102_ONEWAY_TRANSITION", "oneway value is valid and transitions are reviewable", "error"
    ),
    RuleDefinition(
        "RG103_ATTRIBUTE_REGRESSION", "key attribute completeness does not regress", "warning"
    ),
    RuleDefinition(
        "RG201_DUPLICATE_SEGMENT",
        "candidate does not contain overlapping duplicate segments",
        "error",
    ),
    RuleDefinition(
        "RG202_NEAR_MISS_ENDPOINT",
        "nearby endpoints are connected or explicitly reviewable",
        "warning",
    ),
    RuleDefinition(
        "RG203_COMPONENT_REGRESSION", "candidate connectivity does not regress", "error"
    ),
)


@dataclass(frozen=True)
class ValidationSettings:
    allowed_road_classes: tuple[str, ...] = (
        "motorway",
        "motorway_link",
        "trunk",
        "trunk_link",
        "primary",
        "primary_link",
        "secondary",
        "secondary_link",
        "tertiary",
        "tertiary_link",
        "unclassified",
        "residential",
        "living_street",
        "service",
    )
    min_length_m: float = 1.0
    length_outlier_ratio: float = 5.0
    coordinate_buffer_m: float = 25.0
    near_miss_tolerance_m: float = 1.0
    duplicate_overlap_ratio: float = 0.95
    attribute_completeness_drop: float = 0.10
    component_ratio_drop: float = 0.05

    def __post_init__(self) -> None:
        if not self.allowed_road_classes:
            raise ValueError("allowed_road_classes must not be empty")
        if self.min_length_m < 0 or self.length_outlier_ratio <= 1:
            raise ValueError("invalid length thresholds")
        if self.coordinate_buffer_m < 0 or self.near_miss_tolerance_m <= 0:
            raise ValueError("invalid geometry thresholds")
        if not 0 < self.duplicate_overlap_ratio <= 1:
            raise ValueError("duplicate_overlap_ratio must be in (0, 1]")
        if not 0 < self.attribute_completeness_drop <= 1:
            raise ValueError("attribute_completeness_drop must be in (0, 1]")
        if not 0 <= self.component_ratio_drop <= 1:
            raise ValueError("component_ratio_drop must be in [0, 1]")

    @classmethod
    def from_mapping(cls, value: dict[str, Any]) -> ValidationSettings:
        payload = dict(value)
        payload["allowed_road_classes"] = tuple(payload.get("allowed_road_classes", ()))
        return cls(**payload)

    def contract_dict(self) -> dict[str, Any]:
        return {
            "engine_version": VALIDATION_ENGINE_VERSION,
            "settings": {
                "allowed_road_classes": list(self.allowed_road_classes),
                "min_length_m": self.min_length_m,
                "length_outlier_ratio": self.length_outlier_ratio,
                "coordinate_buffer_m": self.coordinate_buffer_m,
                "near_miss_tolerance_m": self.near_miss_tolerance_m,
                "duplicate_overlap_ratio": self.duplicate_overlap_ratio,
                "attribute_completeness_drop": self.attribute_completeness_drop,
                "component_ratio_drop": self.component_ratio_drop,
            },
        }

    def sha256(self) -> str:
        payload = json.dumps(self.contract_dict(), sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True)
class ValidationIssue:
    id: UUID
    rule_id: str
    severity: Severity
    feature_source_ids: tuple[str, ...]
    message: str
    actual: dict[str, Any]
    expected: dict[str, Any]
    evidence: dict[str, Any]
    evidence_geometry: bytes | None


@dataclass(frozen=True)
class ValidationResult:
    settings: ValidationSettings
    settings_sha256: str
    issues: tuple[ValidationIssue, ...]
    summary: dict[str, Any]


def _issue(
    rule: RuleDefinition,
    feature_ids: Sequence[str],
    *,
    severity: Severity | None = None,
    message: str,
    actual: dict[str, Any],
    expected: dict[str, Any],
    evidence: dict[str, Any] | None = None,
    evidence_geometry: bytes | None = None,
) -> ValidationIssue:
    ids = tuple(sorted(str(item) for item in feature_ids))
    active_severity = severity or rule.severity
    identity = json.dumps(
        {
            "rule_id": rule.rule_id,
            "severity": active_severity,
            "feature_source_ids": ids,
            "message": message,
            "actual": actual,
            "expected": expected,
            "evidence": evidence or {},
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return ValidationIssue(
        id=uuid5(ISSUE_NAMESPACE, identity),
        rule_id=rule.rule_id,
        severity=active_severity,
        feature_source_ids=ids,
        message=message,
        actual=actual,
        expected=expected,
        evidence=evidence or {},
        evidence_geometry=evidence_geometry,
    )


def _rule(rule_id: str) -> RuleDefinition:
    return next(item for item in RULE_DEFINITIONS if item.rule_id == rule_id)


def _geometry(feature: NormalizedFeature) -> Any | None:
    try:
        return from_wkb(feature.geometry)
    except Exception:  # malformed WKB is itself a validation finding
        return None


def _projected(
    features: Sequence[NormalizedFeature], analysis_crs: str
) -> dict[str, tuple[NormalizedFeature, Any]]:
    transformer = Transformer.from_crs("EPSG:4326", analysis_crs, always_xy=True)
    result: dict[str, tuple[NormalizedFeature, Any]] = {}
    for feature in features:
        geometry = _geometry(feature)
        if isinstance(geometry, LineString):
            result[str(feature.source_id)] = (feature, transform(transformer.transform, geometry))
    return result


def _tree_indices(tree: STRtree, geometry: Any) -> list[int]:
    values = tree.query(geometry)
    indices: list[int] = []
    for value in values:
        try:
            indices.append(int(value))
        except (TypeError, ValueError):
            continue
    return indices


def _rule_001(candidate: Sequence[NormalizedFeature]) -> list[ValidationIssue]:
    rule = _rule("RG001_REQUIRED_ID")
    by_id: dict[str, list[NormalizedFeature]] = defaultdict(list)
    for feature in candidate:
        by_id[str(feature.source_id)].append(feature)
    issues: list[ValidationIssue] = []
    for source_id, features in sorted(by_id.items()):
        if not source_id.strip():
            for feature in features:
                issues.append(
                    _issue(
                        rule,
                        (str(feature.normalized_id),),
                        message="source ID is empty",
                        actual={"source_id": source_id},
                        expected={"source_id": "non-empty"},
                        evidence_geometry=feature.geometry,
                    )
                )
        elif len(features) > 1:
            issues.append(
                _issue(
                    rule,
                    (source_id,),
                    message="source ID is duplicated in candidate version",
                    actual={"count": len(features), "source_id": source_id},
                    expected={"count": 1},
                    evidence_geometry=features[0].geometry,
                )
            )
    return issues


def _rule_002(candidate: Sequence[NormalizedFeature]) -> list[ValidationIssue]:
    rule = _rule("RG002_GEOMETRY_VALID")
    issues: list[ValidationIssue] = []
    for feature in candidate:
        geometry = _geometry(feature)
        valid = (
            isinstance(geometry, LineString)
            and not geometry.is_empty
            and geometry.is_valid
            and len(geometry.coords) >= 2
        )
        if not valid:
            actual_type = None if geometry is None else geometry.geom_type
            issues.append(
                _issue(
                    rule,
                    (str(feature.source_id),),
                    message="geometry is missing, invalid, or not a LineString",
                    actual={"geometry_type": actual_type},
                    expected={"geometry_type": "LineString", "valid": True},
                    evidence_geometry=None if geometry is None else geometry.wkb,
                )
            )
    return issues


def _rule_003(
    candidate: Sequence[NormalizedFeature],
    analysis_crs: str,
    study_bbox: Sequence[float] | None,
    buffer_m: float,
) -> list[ValidationIssue]:
    if study_bbox is None:
        return []
    rule = _rule("RG003_COORDINATE_BOUNDS")
    transformer = Transformer.from_crs("EPSG:4326", analysis_crs, always_xy=True)
    inverse = Transformer.from_crs(analysis_crs, "EPSG:4326", always_xy=True)
    min_lon, min_lat, max_lon, max_lat = (float(item) for item in study_bbox)
    bbox = Polygon(
        [
            (min_lon, min_lat),
            (max_lon, min_lat),
            (max_lon, max_lat),
            (min_lon, max_lat),
            (min_lon, min_lat),
        ]
    )
    allowed = (
        bbox
        if buffer_m == 0
        else transform(inverse.transform, transform(transformer.transform, bbox).buffer(buffer_m))
    )
    issues: list[ValidationIssue] = []
    for feature in candidate:
        geometry = _geometry(feature)
        if isinstance(geometry, LineString) and not allowed.intersects(geometry):
            issues.append(
                _issue(
                    rule,
                    (str(feature.source_id),),
                    message="geometry does not intersect the study area buffer",
                    actual={"intersects_study_area_buffer": False},
                    expected={
                        "intersects_study_area_buffer": True,
                        "buffer_m": buffer_m,
                    },
                    evidence_geometry=geometry.wkb,
                )
            )
    return issues


def _rule_004(
    baseline: Sequence[NormalizedFeature],
    candidate: Sequence[NormalizedFeature],
    settings: ValidationSettings,
) -> list[ValidationIssue]:
    rule = _rule("RG004_LENGTH_OUTLIER")
    before = {str(item.source_id): item for item in baseline}
    issues: list[ValidationIssue] = []
    for feature in candidate:
        length = float(feature.length_m)
        actual: dict[str, Any] = {"length_m": length}
        outlier = not math.isfinite(length) or length <= settings.min_length_m
        old = before.get(str(feature.source_id))
        if (
            old is not None
            and math.isfinite(float(old.length_m))
            and float(old.length_m) > settings.min_length_m
            and math.isfinite(length)
        ):
            ratio = max(length / float(old.length_m), float(old.length_m) / max(length, 1e-12))
            actual["baseline_length_m"] = float(old.length_m)
            actual["change_ratio"] = ratio
            outlier = outlier or ratio > settings.length_outlier_ratio
        if outlier:
            issues.append(
                _issue(
                    rule,
                    (str(feature.source_id),),
                    message="road length is zero, too short, or changed by an extreme ratio",
                    actual=actual,
                    expected={
                        "min_length_m": settings.min_length_m,
                        "max_ratio": settings.length_outlier_ratio,
                    },
                    evidence_geometry=feature.geometry,
                )
            )
    return issues


def _rule_101(
    candidate: Sequence[NormalizedFeature], settings: ValidationSettings
) -> list[ValidationIssue]:
    rule = _rule("RG101_ROAD_CLASS_VALID")
    allowed = {value.strip().lower() for value in settings.allowed_road_classes}
    return [
        _issue(
            rule,
            (str(feature.source_id),),
            message="road class is not allowed by the validation contract",
            actual={"road_class": feature.road_class},
            expected={"allowed_road_classes": sorted(allowed)},
            evidence_geometry=feature.geometry,
        )
        for feature in candidate
        if str(feature.road_class).strip().lower() not in allowed
    ]


def _rule_102(
    baseline: Sequence[NormalizedFeature], candidate: Sequence[NormalizedFeature]
) -> list[ValidationIssue]:
    rule = _rule("RG102_ONEWAY_TRANSITION")
    valid = {"forward", "reverse", "both", "unknown"}
    before = {str(item.source_id): item for item in baseline}
    issues: list[ValidationIssue] = []
    for feature in candidate:
        direction = str(feature.oneway_direction)
        if direction not in valid:
            issues.append(
                _issue(
                    rule,
                    (str(feature.source_id),),
                    message="oneway direction is outside the normalized enum",
                    actual={"oneway_direction": direction},
                    expected={"oneway_direction": sorted(valid)},
                    evidence_geometry=feature.geometry,
                )
            )
            continue
        old = before.get(str(feature.source_id))
        if (
            old is not None
            and str(old.oneway_direction) != direction
            and {str(old.oneway_direction), direction} <= {"forward", "reverse", "both"}
        ):
            issues.append(
                _issue(
                    rule,
                    (str(feature.source_id),),
                    severity="warning",
                    message="candidate introduces a high-risk oneway direction transition",
                    actual={"baseline": str(old.oneway_direction), "candidate": direction},
                    expected={"review": True},
                    evidence_geometry=feature.geometry,
                )
            )
    return issues


def _attribute_value(feature: NormalizedFeature, field: str) -> Any:
    value = getattr(feature, field)
    if field == "oneway_direction" and value == "unknown":
        return None
    if field == "road_class" and str(value).lower() == "unknown":
        return None
    return value


def _rule_103(
    baseline: Sequence[NormalizedFeature],
    candidate: Sequence[NormalizedFeature],
    settings: ValidationSettings,
) -> list[ValidationIssue]:
    rule = _rule("RG103_ATTRIBUTE_REGRESSION")
    fields = ("road_class", "name", "oneway_direction", "maxspeed_raw")
    before = {str(item.source_id): item for item in baseline}
    issues: list[ValidationIssue] = []
    regressions = 0
    comparable = 0
    for feature in candidate:
        old = before.get(str(feature.source_id))
        if old is None:
            continue
        comparable += 1
        lost = [
            field
            for field in fields
            if _attribute_value(old, field) not in (None, "")
            and _attribute_value(feature, field) in (None, "")
        ]
        if lost:
            regressions += len(lost)
            issues.append(
                _issue(
                    rule,
                    (str(feature.source_id),),
                    message="key attributes became less complete than the baseline",
                    actual={"lost_fields": lost},
                    expected={"lost_fields": []},
                    evidence_geometry=feature.geometry,
                )
            )
    total_fields = max(1, comparable * len(fields))
    drop = regressions / total_fields
    if drop < settings.attribute_completeness_drop:
        return []
    return issues


def _rule_201(
    candidate: Sequence[NormalizedFeature], analysis_crs: str, settings: ValidationSettings
) -> list[ValidationIssue]:
    rule = _rule("RG201_DUPLICATE_SEGMENT")
    projected = _projected(candidate, analysis_crs)
    ids = sorted(projected)
    geometries = [projected[item][1] for item in ids]
    if not geometries:
        return []
    tree = STRtree(geometries)
    issues: list[ValidationIssue] = []
    seen: set[tuple[str, str]] = set()
    for index, source_id in enumerate(ids):
        first = geometries[index]
        for other_index in _tree_indices(tree, first.buffer(settings.near_miss_tolerance_m)):
            if other_index <= index:
                continue
            pair = (source_id, ids[other_index])
            if pair in seen:
                continue
            seen.add(pair)
            second = geometries[other_index]
            if (
                min(first.length, second.length) <= 0
                or first.distance(second) > settings.near_miss_tolerance_m
            ):
                continue
            first_feature = projected[source_id][0]
            second_feature = projected[pair[1]][0]
            if _has_explicit_vertical_separation(first_feature, second_feature):
                continue
            first_coverage = _buffered_line_coverage(first, second, settings.near_miss_tolerance_m)
            second_coverage = _buffered_line_coverage(second, first, settings.near_miss_tolerance_m)
            overlap = min(first_coverage, second_coverage)
            if overlap >= settings.duplicate_overlap_ratio:
                first_geometry = _geometry(first_feature)
                second_geometry = _geometry(second_feature)
                issues.append(
                    _issue(
                        rule,
                        pair,
                        message="candidate contains highly overlapping road segments",
                        actual={
                            "overlap_ratio": overlap,
                            "first_coverage_ratio": first_coverage,
                            "second_coverage_ratio": second_coverage,
                        },
                        expected={"max_overlap_ratio": settings.duplicate_overlap_ratio},
                        evidence={
                            "road_class_pair": [
                                first_feature.road_class,
                                second_feature.road_class,
                            ]
                        },
                        evidence_geometry=unary_union([first_geometry, second_geometry]).wkb,
                    )
                )
    return issues


def _buffered_line_coverage(source: LineString, reference: LineString, tolerance_m: float) -> float:
    """Return a bounded directional coverage without round buffer end-cap inflation."""
    if source.length <= 0:
        return 0.0
    covered = source.intersection(reference.buffer(tolerance_m, cap_style=2)).length
    return min(1.0, max(0.0, float(covered / source.length)))


def _has_explicit_vertical_separation(first: NormalizedFeature, second: NormalizedFeature) -> bool:
    def active(value: object) -> bool:
        return str(value).strip().lower() not in {"", "0", "false", "no", "none"}

    first_layer = str(first.tags.get("layer", "0")).strip()
    second_layer = str(second.tags.get("layer", "0")).strip()
    if first_layer != second_layer:
        return True
    for key in ("bridge", "tunnel"):
        if active(first.tags.get(key)) != active(second.tags.get(key)):
            return True
    return False


def _rule_202(
    candidate: Sequence[NormalizedFeature], analysis_crs: str, tolerance_m: float
) -> list[ValidationIssue]:
    rule = _rule("RG202_NEAR_MISS_ENDPOINT")
    projected = _projected(candidate, analysis_crs)
    ids = sorted(projected)
    endpoints: list[tuple[str, int, Point]] = []
    for source_id in ids:
        line = projected[source_id][1]
        endpoints.extend(
            ((source_id, 0, Point(line.coords[0])), (source_id, 1, Point(line.coords[-1])))
        )
    if not endpoints:
        return []
    points = [item[2] for item in endpoints]
    tree = STRtree(points)
    issues: list[ValidationIssue] = []
    seen: set[tuple[str, str]] = set()
    for index, (source_id, _, point) in enumerate(endpoints):
        for other_index in _tree_indices(tree, point.buffer(tolerance_m)):
            if other_index <= index:
                continue
            other_id, _, other_point = endpoints[other_index]
            if source_id == other_id:
                continue
            pair: tuple[str, str] = (min(source_id, other_id), max(source_id, other_id))
            if pair in seen:
                continue
            seen.add(pair)
            first = projected[pair[0]][1]
            second = projected[pair[1]][1]
            distance = point.distance(other_point)
            if distance <= tolerance_m and first.distance(second) > 1e-9:
                issues.append(
                    _issue(
                        rule,
                        pair,
                        message="road endpoints are close but do not connect",
                        actual={"endpoint_distance_m": distance},
                        expected={"connected": True, "tolerance_m": tolerance_m},
                        evidence_geometry=unary_union(
                            [_geometry(projected[pair[0]][0]), _geometry(projected[pair[1]][0])]
                        ).wkb,
                    )
                )
    return issues


class _DisjointSet:
    def __init__(self, size: int) -> None:
        self.parent = list(range(size))

    def find(self, value: int) -> int:
        while self.parent[value] != value:
            self.parent[value] = self.parent[self.parent[value]]
            value = self.parent[value]
        return value

    def union(self, left: int, right: int) -> None:
        left_root, right_root = self.find(left), self.find(right)
        if left_root != right_root:
            self.parent[right_root] = left_root


def _component_stats(
    features: Sequence[NormalizedFeature], analysis_crs: str, tolerance_m: float
) -> tuple[int, float, list[set[str]]]:
    projected = _projected(features, analysis_crs)
    ids = sorted(projected)
    endpoints = [
        Point(projected[source_id][1].coords[index]) for source_id in ids for index in (0, -1)
    ]
    if not ids:
        return 0, 0.0, []
    endpoint_sets = _DisjointSet(len(endpoints))
    tree = STRtree(endpoints)
    for index, point in enumerate(endpoints):
        for other in _tree_indices(tree, point.buffer(tolerance_m)):
            if other > index:
                endpoint_sets.union(index, other)
    roots = sorted({endpoint_sets.find(index) for index in range(len(endpoints))})
    root_position = {root: index for index, root in enumerate(roots)}
    graph_sets = _DisjointSet(len(roots))
    for feature_index in range(len(ids)):
        left = root_position[endpoint_sets.find(feature_index * 2)]
        right = root_position[endpoint_sets.find(feature_index * 2 + 1)]
        graph_sets.union(left, right)
    components: dict[int, set[str]] = defaultdict(set)
    for feature_index, source_id in enumerate(ids):
        root = graph_sets.find(root_position[endpoint_sets.find(feature_index * 2)])
        components[root].add(source_id)
    groups = list(components.values())
    largest = max((len(group) for group in groups), default=0)
    return len(groups), largest / len(ids), groups


def _rule_203(
    baseline: Sequence[NormalizedFeature],
    candidate: Sequence[NormalizedFeature],
    analysis_crs: str,
    settings: ValidationSettings,
) -> list[ValidationIssue]:
    rule = _rule("RG203_COMPONENT_REGRESSION")
    before_count, before_largest, _ = _component_stats(
        baseline, analysis_crs, settings.near_miss_tolerance_m
    )
    after_count, after_largest, groups = _component_stats(
        candidate, analysis_crs, settings.near_miss_tolerance_m
    )
    if (
        after_count <= before_count
        and before_largest - after_largest < settings.component_ratio_drop
    ):
        return []
    feature_ids = tuple(sorted(item for group in groups for item in group))
    return [
        _issue(
            rule,
            feature_ids,
            message="candidate connectivity has regressed",
            actual={
                "baseline_component_count": before_count,
                "candidate_component_count": after_count,
                "baseline_largest_component_ratio": before_largest,
                "candidate_largest_component_ratio": after_largest,
            },
            expected={
                "candidate_component_count_max": before_count,
                "largest_component_ratio_drop_max": settings.component_ratio_drop,
            },
            evidence={"component_count": after_count},
        )
    ]


def validate_features(
    baseline: Sequence[NormalizedFeature],
    candidate: Sequence[NormalizedFeature],
    *,
    analysis_crs: str,
    settings: ValidationSettings | None = None,
    study_bbox: Sequence[float] | None = None,
) -> ValidationResult:
    """Run RG001-RG203 in stable rule and source-ID order."""
    active = settings or ValidationSettings()
    issues: list[ValidationIssue] = []
    issues.extend(_rule_001(candidate))
    issues.extend(_rule_002(candidate))
    issues.extend(_rule_003(candidate, analysis_crs, study_bbox, active.coordinate_buffer_m))
    issues.extend(_rule_004(baseline, candidate, active))
    issues.extend(_rule_101(candidate, active))
    issues.extend(_rule_102(baseline, candidate))
    issues.extend(_rule_103(baseline, candidate, active))
    issues.extend(_rule_201(candidate, analysis_crs, active))
    issues.extend(_rule_202(candidate, analysis_crs, active.near_miss_tolerance_m))
    issues.extend(_rule_203(baseline, candidate, analysis_crs, active))
    issues.sort(key=lambda item: (item.rule_id, item.feature_source_ids, str(item.id)))
    by_rule: dict[str, int] = defaultdict(int)
    by_severity: dict[str, int] = defaultdict(int)
    for issue in issues:
        by_rule[issue.rule_id] += 1
        by_severity[issue.severity] += 1
    summary = {
        "engine_version": VALIDATION_ENGINE_VERSION,
        "issue_count": len(issues),
        "rule_counts": dict(sorted(by_rule.items())),
        "severity_counts": dict(sorted(by_severity.items())),
        "candidate_feature_count": len(candidate),
        "baseline_feature_count": len(baseline),
    }
    return ValidationResult(
        settings=active, settings_sha256=active.sha256(), issues=tuple(issues), summary=summary
    )
