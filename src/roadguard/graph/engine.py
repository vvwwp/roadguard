"""Deterministic M4 road-graph construction and network-impact rules."""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from numbers import Integral
from typing import Any, Literal
from uuid import UUID, uuid5

import networkx as nx  # type: ignore[import-untyped]
from pyproj import Transformer
from shapely import from_wkb  # type: ignore[import-untyped]
from shapely.geometry import (  # type: ignore[import-untyped]
    GeometryCollection,
    LineString,
    MultiLineString,
    MultiPoint,
    Point,
)
from shapely.ops import substring, transform, unary_union  # type: ignore[import-untyped]
from shapely.strtree import STRtree  # type: ignore[import-untyped]

from roadguard.normalization import NormalizedFeature

GRAPH_ENGINE_VERSION = "m8-graph/v2"
GRAPH_ISSUE_NAMESPACE = UUID("10ff660b-47bb-4250-8516-f1f864168f7e")
Severity = Literal["error", "warning"]


@dataclass(frozen=True)
class GraphRuleDefinition:
    rule_id: str
    description: str
    severity: Severity


GRAPH_RULE_DEFINITIONS: tuple[GraphRuleDefinition, ...] = (
    GraphRuleDefinition(
        "RG301_REACHABILITY_LOSS",
        "a baseline-reachable sampled OD pair becomes unreachable",
        "error",
    ),
    GraphRuleDefinition(
        "RG302_ROUTE_STRETCH",
        "a sampled OD route exceeds the configured distance increase",
        "warning",
    ),
    GraphRuleDefinition(
        "RG303_SMALL_EDIT_LARGE_IMPACT",
        "one edited source feature affects an unusually large share of sampled routes",
        "error",
    ),
    GraphRuleDefinition(
        "RG304_SAMPLE_MAPPING_LOSS",
        "too many baseline OD anchors cannot be mapped into the candidate graph",
        "warning",
    ),
)


@dataclass(frozen=True)
class GraphSettings:
    endpoint_snap_tolerance_m: float = 0.5
    min_edge_length_m: float = 1.0
    sample_pair_count: int = 300
    sample_seed: int = 20260817
    sample_snap_tolerance_m: float = 1.0
    route_stretch_ratio: float = 0.25
    small_edit_max_ratio: float = 0.15
    large_impact_pair_ratio: float = 0.02
    mapping_loss_warn_ratio: float = 0.05

    def __post_init__(self) -> None:
        if self.endpoint_snap_tolerance_m <= 0 or self.sample_snap_tolerance_m <= 0:
            raise ValueError("graph snap tolerances must be positive")
        if self.min_edge_length_m < 0 or self.sample_pair_count <= 0 or self.sample_seed < 0:
            raise ValueError("invalid graph construction settings")
        if self.route_stretch_ratio <= 0:
            raise ValueError("route_stretch_ratio must be positive")
        if not 0 < self.small_edit_max_ratio <= 1:
            raise ValueError("small_edit_max_ratio must be in (0, 1]")
        if not 0 < self.large_impact_pair_ratio <= 1:
            raise ValueError("large_impact_pair_ratio must be in (0, 1]")
        if not 0 <= self.mapping_loss_warn_ratio <= 1:
            raise ValueError("mapping_loss_warn_ratio must be in [0, 1]")

    @classmethod
    def from_mapping(cls, value: dict[str, Any]) -> GraphSettings:
        return cls(**value)

    def contract_dict(self) -> dict[str, Any]:
        return {
            "engine_version": GRAPH_ENGINE_VERSION,
            "settings": {
                "endpoint_snap_tolerance_m": self.endpoint_snap_tolerance_m,
                "min_edge_length_m": self.min_edge_length_m,
                "sample_pair_count": self.sample_pair_count,
                "sample_seed": self.sample_seed,
                "sample_snap_tolerance_m": self.sample_snap_tolerance_m,
                "route_stretch_ratio": self.route_stretch_ratio,
                "small_edit_max_ratio": self.small_edit_max_ratio,
                "large_impact_pair_ratio": self.large_impact_pair_ratio,
                "mapping_loss_warn_ratio": self.mapping_loss_warn_ratio,
            },
        }

    def sha256(self) -> str:
        payload = json.dumps(self.contract_dict(), sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True)
class GraphIssue:
    id: UUID
    rule_id: str
    severity: Severity
    feature_source_ids: tuple[str, ...]
    message: str
    actual: dict[str, Any]
    expected: dict[str, Any]
    evidence: dict[str, Any]
    evidence_geometry: bytes | None = None


@dataclass(frozen=True)
class MetricValue:
    name: str
    value: float
    unit: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class RoadGraph:
    graph: Any
    node_positions: dict[str, tuple[float, float]]
    source_edge_ids: dict[str, tuple[str, ...]]


@dataclass(frozen=True)
class GraphAnalysisResult:
    settings: GraphSettings
    settings_sha256: str
    baseline_graph: RoadGraph
    candidate_graph: RoadGraph
    summary: dict[str, Any]
    metrics: tuple[MetricValue, ...]
    samples: tuple[dict[str, Any], ...]
    issues: tuple[GraphIssue, ...]


@dataclass(frozen=True)
class _ProjectedFeature:
    feature: NormalizedFeature
    geometry: LineString


@dataclass(frozen=True)
class _Segment:
    source_id: str
    segment_index: int
    oneway_direction: str
    geometry: LineString


@dataclass(frozen=True)
class _AnchorPair:
    id: str
    origin: tuple[float, float]
    destination: tuple[float, float]
    baseline_origin_node: str
    baseline_destination_node: str


@dataclass(frozen=True)
class _Route:
    distance_m: float
    source_ids: tuple[str, ...]
    edge_ids: tuple[str, ...]
    geometry: bytes | None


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


def _tree_indices(tree: STRtree, geometry: Any) -> Iterable[int]:
    for value in tree.query(geometry):
        if not isinstance(value, Integral):
            raise TypeError("Shapely 2 STRtree must return integer indices")
        yield int(value)


def _intersection_points(geometry: Any) -> list[Point]:
    if isinstance(geometry, Point):
        return [] if geometry.is_empty else [geometry]
    if isinstance(geometry, MultiPoint):
        return [point for point in geometry.geoms if not point.is_empty]
    if isinstance(geometry, (LineString, MultiLineString)):
        return _intersection_points(geometry.boundary)
    if isinstance(geometry, GeometryCollection):
        return [point for item in geometry.geoms for point in _intersection_points(item)]
    return []


def _project_features(
    features: Sequence[NormalizedFeature], analysis_crs: str
) -> list[_ProjectedFeature]:
    transformer = Transformer.from_crs("EPSG:4326", analysis_crs, always_xy=True)
    projected: list[_ProjectedFeature] = []
    for feature in sorted(features, key=lambda item: str(item.source_id)):
        geometry = from_wkb(feature.geometry)
        if not isinstance(geometry, LineString) or geometry.is_empty or not geometry.is_valid:
            continue
        line = transform(transformer.transform, geometry)
        if isinstance(line, LineString) and not line.is_empty:
            projected.append(_ProjectedFeature(feature=feature, geometry=line))
    return projected


def _split_segments(
    projected: Sequence[_ProjectedFeature], min_edge_length_m: float
) -> list[_Segment]:
    geometries = [item.geometry for item in projected]
    if not geometries:
        return []
    split_distances: list[set[float]] = [
        {0.0, round(float(geometry.length), 9)} for geometry in geometries
    ]
    tree = STRtree(geometries)
    for index, line in enumerate(geometries):
        for other_index in _tree_indices(tree, line):
            if other_index <= index:
                continue
            other = geometries[other_index]
            if not line.intersects(other):
                continue
            for point in _intersection_points(line.intersection(other)):
                split_distances[index].add(round(float(line.project(point)), 9))
                split_distances[other_index].add(round(float(other.project(point)), 9))

    segments: list[_Segment] = []
    for item, distances in zip(projected, split_distances, strict=True):
        ordered = sorted(distances)
        segment_index = 0
        for start, end in zip(ordered, ordered[1:], strict=False):
            if end - start < min_edge_length_m:
                continue
            segment = substring(item.geometry, start, end)
            if not isinstance(segment, LineString) or segment.is_empty:
                continue
            segments.append(
                _Segment(
                    source_id=str(item.feature.source_id),
                    segment_index=segment_index,
                    oneway_direction=str(item.feature.oneway_direction),
                    geometry=segment,
                )
            )
            segment_index += 1
    return segments


def _cluster_endpoints(
    segments: Sequence[_Segment], tolerance_m: float
) -> tuple[dict[int, str], dict[str, tuple[float, float]]]:
    endpoints = [
        Point(segment.geometry.coords[position]) for segment in segments for position in (0, -1)
    ]
    if not endpoints:
        return {}, {}
    sets = _DisjointSet(len(endpoints))
    tree = STRtree(endpoints)
    for index, point in enumerate(endpoints):
        for other in _tree_indices(tree, point.buffer(tolerance_m)):
            if other > index and point.distance(endpoints[other]) <= tolerance_m:
                sets.union(index, other)
    groups: dict[int, list[int]] = defaultdict(list)
    for index in range(len(endpoints)):
        groups[sets.find(index)].append(index)
    positioned = []
    for indices in groups.values():
        x = sum(float(endpoints[index].x) for index in indices) / len(indices)
        y = sum(float(endpoints[index].y) for index in indices) / len(indices)
        positioned.append(((round(x, 9), round(y, 9)), sorted(indices)))
    positioned.sort(key=lambda item: (item[0][0], item[0][1], item[1]))
    endpoint_nodes: dict[int, str] = {}
    node_positions: dict[str, tuple[float, float]] = {}
    for node_index, (position, indices) in enumerate(positioned):
        node_id = f"n{node_index:06d}"
        node_positions[node_id] = position
        for endpoint_index in indices:
            endpoint_nodes[endpoint_index] = node_id
    return endpoint_nodes, node_positions


def build_road_graph(
    features: Sequence[NormalizedFeature],
    *,
    analysis_crs: str,
    settings: GraphSettings | None = None,
) -> RoadGraph:
    """Build a directed multigraph while retaining source-feature edge identity."""
    active = settings or GraphSettings()
    projected = _project_features(features, analysis_crs)
    segments = _split_segments(projected, active.min_edge_length_m)
    endpoint_nodes, node_positions = _cluster_endpoints(segments, active.endpoint_snap_tolerance_m)
    graph = nx.MultiDiGraph()
    for node_id, (x, y) in node_positions.items():
        graph.add_node(node_id, x=x, y=y)
    source_edges: dict[str, list[str]] = defaultdict(list)
    for index, segment in enumerate(segments):
        origin = endpoint_nodes[index * 2]
        destination = endpoint_nodes[index * 2 + 1]
        if origin == destination:
            continue
        length_m = float(segment.geometry.length)
        directions: tuple[tuple[str, str, str, LineString], ...]
        if segment.oneway_direction == "reverse":
            directions = (
                ("reverse", destination, origin, LineString(list(segment.geometry.coords)[::-1])),
            )
        elif segment.oneway_direction == "forward":
            directions = (("forward", origin, destination, segment.geometry),)
        else:
            directions = (
                ("forward", origin, destination, segment.geometry),
                ("reverse", destination, origin, LineString(list(segment.geometry.coords)[::-1])),
            )
        for direction, start, end, geometry in directions:
            edge_id = f"{segment.source_id}:{segment.segment_index}:{direction}"
            graph.add_edge(
                start,
                end,
                key=edge_id,
                edge_id=edge_id,
                source_id=segment.source_id,
                direction=direction,
                length_m=length_m,
                geometry=geometry,
            )
            source_edges[segment.source_id].append(edge_id)
    return RoadGraph(
        graph=graph,
        node_positions=node_positions,
        source_edge_ids={key: tuple(sorted(value)) for key, value in sorted(source_edges.items())},
    )


def _stable_rank(seed: int, *values: object) -> str:
    payload = "|".join((str(seed), *(str(value) for value in values))).encode()
    return hashlib.sha256(payload).hexdigest()


def _sample_pairs(graph: RoadGraph, settings: GraphSettings) -> list[_AnchorPair]:
    nodes = sorted(
        graph.node_positions,
        key=lambda node: (
            _stable_rank(settings.sample_seed, *graph.node_positions[node]),
            graph.node_positions[node],
        ),
    )
    if len(nodes) < 2:
        return []
    quota = max(1, math.ceil(settings.sample_pair_count / len(nodes)))
    pairs: list[_AnchorPair] = []
    seen: set[tuple[str, str]] = set()
    for pass_index in range(len(nodes)):
        remaining = False
        for origin in nodes:
            reachable = sorted(
                nx.descendants(graph.graph, origin),
                key=lambda destination: (
                    _stable_rank(
                        settings.sample_seed,
                        pass_index,
                        *graph.node_positions[origin],
                        *graph.node_positions[destination],
                    ),
                    graph.node_positions[destination],
                ),
            )
            added = 0
            for destination in reachable:
                pair_key = (origin, destination)
                if pair_key in seen:
                    continue
                remaining = True
                seen.add(pair_key)
                origin_position = graph.node_positions[origin]
                destination_position = graph.node_positions[destination]
                pair_digest = _stable_rank(
                    settings.sample_seed, *origin_position, *destination_position
                )[:24]
                pairs.append(
                    _AnchorPair(
                        id=f"od-{pair_digest}",
                        origin=origin_position,
                        destination=destination_position,
                        baseline_origin_node=origin,
                        baseline_destination_node=destination,
                    )
                )
                added += 1
                if len(pairs) >= settings.sample_pair_count or added >= quota:
                    break
            if len(pairs) >= settings.sample_pair_count:
                return pairs
        if not remaining:
            break
    return pairs


def _nearest_node(graph: RoadGraph, anchor: tuple[float, float], tolerance_m: float) -> str | None:
    nearest: tuple[float, tuple[float, float], str] | None = None
    for node_id, position in graph.node_positions.items():
        distance = math.hypot(anchor[0] - position[0], anchor[1] - position[1])
        candidate = (distance, position, node_id)
        if nearest is None or candidate < nearest:
            nearest = candidate
    if nearest is None or nearest[0] > tolerance_m:
        return None
    return nearest[2]


def _route(graph: RoadGraph, origin: str, destination: str, inverse: Transformer) -> _Route | None:
    try:
        nodes = nx.shortest_path(graph.graph, origin, destination, weight="length_m")
    except (nx.NetworkXNoPath, nx.NodeNotFound):
        return None
    source_ids: list[str] = []
    edge_ids: list[str] = []
    geometries: list[LineString] = []
    distance_m = 0.0
    for start, end in zip(nodes, nodes[1:], strict=False):
        edge_map = graph.graph.get_edge_data(start, end)
        if not edge_map:
            return None
        _, edge = min(
            edge_map.items(),
            key=lambda item: (float(item[1]["length_m"]), str(item[0])),
        )
        source_ids.append(str(edge["source_id"]))
        edge_ids.append(str(edge["edge_id"]))
        distance_m += float(edge["length_m"])
        geometry = edge["geometry"]
        if isinstance(geometry, LineString):
            geometries.append(geometry)
    evidence_geometry: bytes | None = None
    if geometries:
        wgs84 = transform(inverse.transform, unary_union(geometries))
        evidence_geometry = wgs84.wkb
    return _Route(
        distance_m=distance_m,
        source_ids=tuple(source_ids),
        edge_ids=tuple(edge_ids),
        geometry=evidence_geometry,
    )


def _changed_sources(
    baseline: Sequence[NormalizedFeature], candidate: Sequence[NormalizedFeature]
) -> set[str]:
    def comparable(feature: NormalizedFeature) -> tuple[Any, ...]:
        return (
            feature.road_class,
            feature.name,
            feature.oneway_direction,
            feature.maxspeed_raw,
            feature.tags,
            feature.geometry,
        )

    before = {str(feature.source_id): comparable(feature) for feature in baseline}
    after = {str(feature.source_id): comparable(feature) for feature in candidate}
    return {
        source_id
        for source_id in before.keys() | after.keys()
        if before.get(source_id) != after.get(source_id)
    }


def _network_changed_sources(
    baseline: Sequence[NormalizedFeature], candidate: Sequence[NormalizedFeature]
) -> set[str]:
    """Return edits that can change the distance-weighted directed graph."""

    def comparable(feature: NormalizedFeature) -> tuple[Any, ...]:
        return (feature.oneway_direction, feature.geometry)

    before = {str(feature.source_id): comparable(feature) for feature in baseline}
    after = {str(feature.source_id): comparable(feature) for feature in candidate}
    return {
        source_id
        for source_id in before.keys() | after.keys()
        if before.get(source_id) != after.get(source_id)
    }


def _issue(
    rule_id: str,
    feature_source_ids: Sequence[str],
    *,
    identity: str,
    message: str,
    actual: dict[str, Any],
    expected: dict[str, Any],
    evidence: dict[str, Any],
    evidence_geometry: bytes | None = None,
) -> GraphIssue:
    rule = next(item for item in GRAPH_RULE_DEFINITIONS if item.rule_id == rule_id)
    stable_sources = tuple(sorted(set(feature_source_ids)))
    payload = json.dumps(
        {
            "identity": identity,
            "rule_id": rule_id,
            "feature_source_ids": stable_sources,
            "actual": actual,
            "expected": expected,
            "evidence": evidence,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return GraphIssue(
        id=uuid5(GRAPH_ISSUE_NAMESPACE, payload),
        rule_id=rule_id,
        severity=rule.severity,
        feature_source_ids=stable_sources,
        message=message,
        actual=actual,
        expected=expected,
        evidence=evidence,
        evidence_geometry=evidence_geometry,
    )


def _metric(name: str, value: float, unit: str, settings: GraphSettings) -> MetricValue:
    return MetricValue(
        name=name,
        value=float(value),
        unit=unit,
        parameters={"settings_sha256": settings.sha256()},
    )


def analyze_graph_versions(
    baseline: Sequence[NormalizedFeature],
    candidate: Sequence[NormalizedFeature],
    *,
    analysis_crs: str,
    settings: GraphSettings | None = None,
    identity: str = "standalone",
) -> GraphAnalysisResult:
    """Compare fixed baseline OD samples and return RG301-RG304 evidence."""
    active = settings or GraphSettings()
    baseline_graph = build_road_graph(baseline, analysis_crs=analysis_crs, settings=active)
    candidate_graph = build_road_graph(candidate, analysis_crs=analysis_crs, settings=active)
    inverse = Transformer.from_crs(analysis_crs, "EPSG:4326", always_xy=True)
    samples = _sample_pairs(baseline_graph, active)
    changed_sources = _changed_sources(baseline, candidate)
    network_changed_sources = _network_changed_sources(baseline, candidate)
    baseline_by_id = {str(feature.source_id): feature for feature in baseline}

    issues: list[GraphIssue] = []
    sample_records: list[dict[str, Any]] = []
    source_impacts: dict[str, set[str]] = defaultdict(set)
    mapped_count = 0
    excluded_count = 0
    unreachable_count = 0
    stretch_count = 0
    max_stretch = 0.0

    for sample in samples:
        baseline_route = _route(
            baseline_graph,
            sample.baseline_origin_node,
            sample.baseline_destination_node,
            inverse,
        )
        if baseline_route is None:
            continue
        candidate_origin = _nearest_node(
            candidate_graph, sample.origin, active.sample_snap_tolerance_m
        )
        candidate_destination = _nearest_node(
            candidate_graph, sample.destination, active.sample_snap_tolerance_m
        )
        origin_wgs = inverse.transform(*sample.origin)
        destination_wgs = inverse.transform(*sample.destination)
        record: dict[str, Any] = {
            "sample_id": sample.id,
            "origin": [float(origin_wgs[0]), float(origin_wgs[1])],
            "destination": [float(destination_wgs[0]), float(destination_wgs[1])],
            "baseline_distance_m": baseline_route.distance_m,
            "baseline_source_ids": list(baseline_route.source_ids),
        }
        if candidate_origin is None or candidate_destination is None:
            excluded_count += 1
            record.update(
                {
                    "status": "excluded",
                    "exclusion_reason": "candidate endpoint node could not be mapped",
                    "candidate_distance_m": None,
                    "candidate_source_ids": [],
                    "stretch_ratio": None,
                }
            )
            sample_records.append(record)
            continue
        mapped_count += 1
        candidate_route = _route(candidate_graph, candidate_origin, candidate_destination, inverse)
        relevant_changes = sorted(network_changed_sources & set(baseline_route.source_ids))
        if candidate_route is None:
            unreachable_count += 1
            record.update(
                {
                    "status": "newly_unreachable",
                    "candidate_distance_m": None,
                    "candidate_source_ids": [],
                    "stretch_ratio": None,
                }
            )
            for source_id in relevant_changes:
                source_impacts[source_id].add(sample.id)
            issues.append(
                _issue(
                    "RG301_REACHABILITY_LOSS",
                    relevant_changes or baseline_route.source_ids,
                    identity=identity,
                    message="a baseline-reachable sampled OD pair is unreachable in the candidate",
                    actual={"candidate_reachable": False},
                    expected={"candidate_reachable": True},
                    evidence={
                        "sample_id": sample.id,
                        "baseline_distance_m": baseline_route.distance_m,
                        "baseline_source_ids": list(baseline_route.source_ids),
                    },
                    evidence_geometry=baseline_route.geometry,
                )
            )
            sample_records.append(record)
            continue

        stretch_ratio = (
            (candidate_route.distance_m - baseline_route.distance_m) / baseline_route.distance_m
            if baseline_route.distance_m > 0
            else 0.0
        )
        max_stretch = max(max_stretch, stretch_ratio)
        record.update(
            {
                "status": "reachable",
                "candidate_distance_m": candidate_route.distance_m,
                "candidate_source_ids": list(candidate_route.source_ids),
                "stretch_ratio": stretch_ratio,
            }
        )
        if stretch_ratio > active.route_stretch_ratio:
            stretch_count += 1
            for source_id in relevant_changes:
                source_impacts[source_id].add(sample.id)
            involved = sorted(
                relevant_changes
                or (set(baseline_route.source_ids) | set(candidate_route.source_ids))
            )
            issues.append(
                _issue(
                    "RG302_ROUTE_STRETCH",
                    involved,
                    identity=identity,
                    message="candidate shortest-path distance exceeds the configured stretch ratio",
                    actual={
                        "baseline_distance_m": baseline_route.distance_m,
                        "candidate_distance_m": candidate_route.distance_m,
                        "stretch_ratio": stretch_ratio,
                    },
                    expected={"max_stretch_ratio": active.route_stretch_ratio},
                    evidence={
                        "sample_id": sample.id,
                        "baseline_source_ids": list(baseline_route.source_ids),
                        "candidate_source_ids": list(candidate_route.source_ids),
                    },
                    evidence_geometry=candidate_route.geometry,
                )
            )
        sample_records.append(record)

    sample_denominator = max(1, len(samples))
    mapping_loss_ratio = excluded_count / sample_denominator
    if mapping_loss_ratio > active.mapping_loss_warn_ratio:
        excluded_sample_ids = [
            str(record["sample_id"])
            for record in sample_records
            if record.get("status") == "excluded"
        ]
        issues.append(
            _issue(
                "RG304_SAMPLE_MAPPING_LOSS",
                (),
                identity=identity,
                message="candidate graph cannot map enough frozen baseline OD anchors",
                actual={
                    "excluded_pair_count": excluded_count,
                    "mapping_loss_ratio": mapping_loss_ratio,
                },
                expected={"max_mapping_loss_ratio": active.mapping_loss_warn_ratio},
                evidence={"excluded_sample_ids": excluded_sample_ids},
            )
        )

    affected_denominator = max(1, mapped_count)
    edit_denominator = max(1, len(baseline), len(candidate))
    for source_id, impacted_samples in sorted(source_impacts.items()):
        edit_ratio = 1 / edit_denominator
        impact_ratio = len(impacted_samples) / affected_denominator
        if (
            edit_ratio <= active.small_edit_max_ratio
            and impact_ratio >= active.large_impact_pair_ratio
        ):
            feature = baseline_by_id.get(source_id)
            issues.append(
                _issue(
                    "RG303_SMALL_EDIT_LARGE_IMPACT",
                    (source_id,),
                    identity=identity,
                    message="one edited source feature affects a large share of fixed OD samples",
                    actual={
                        "single_source_edit_ratio": edit_ratio,
                        "affected_pair_count": len(impacted_samples),
                        "affected_pair_ratio": impact_ratio,
                    },
                    expected={
                        "max_small_edit_ratio": active.small_edit_max_ratio,
                        "max_affected_pair_ratio": active.large_impact_pair_ratio,
                    },
                    evidence={
                        "source_id": source_id,
                        "sample_ids": sorted(impacted_samples),
                        "attribution": (
                            "network-affecting edit appears on the impacted baseline shortest path"
                        ),
                    },
                    evidence_geometry=None if feature is None else feature.geometry,
                )
            )

    ordered_issues = tuple(
        sorted(issues, key=lambda item: (item.rule_id, item.feature_source_ids, str(item.id)))
    )
    rule_counts = dict(sorted(Counter(issue.rule_id for issue in ordered_issues).items()))
    metrics = (
        _metric("baseline_node_count", baseline_graph.graph.number_of_nodes(), "nodes", active),
        _metric("candidate_node_count", candidate_graph.graph.number_of_nodes(), "nodes", active),
        _metric(
            "baseline_edge_count",
            baseline_graph.graph.number_of_edges(),
            "directed_edges",
            active,
        ),
        _metric(
            "candidate_edge_count",
            candidate_graph.graph.number_of_edges(),
            "directed_edges",
            active,
        ),
        _metric("sample_pair_count", len(samples), "pairs", active),
        _metric("mapped_pair_count", mapped_count, "pairs", active),
        _metric("excluded_pair_count", excluded_count, "pairs", active),
        _metric("mapping_loss_pair_ratio", mapping_loss_ratio, "ratio", active),
        _metric("newly_unreachable_pair_count", unreachable_count, "pairs", active),
        _metric(
            "newly_unreachable_pair_ratio",
            unreachable_count / affected_denominator,
            "ratio",
            active,
        ),
        _metric("route_stretch_pair_count", stretch_count, "pairs", active),
        _metric("route_stretch_pair_ratio", stretch_count / affected_denominator, "ratio", active),
        _metric("max_route_stretch_ratio", max_stretch, "ratio", active),
        _metric("changed_source_count", len(changed_sources), "features", active),
    )
    summary = {
        "baseline": {
            "node_count": baseline_graph.graph.number_of_nodes(),
            "directed_edge_count": baseline_graph.graph.number_of_edges(),
            "mapped_source_count": len(baseline_graph.source_edge_ids),
        },
        "candidate": {
            "node_count": candidate_graph.graph.number_of_nodes(),
            "directed_edge_count": candidate_graph.graph.number_of_edges(),
            "mapped_source_count": len(candidate_graph.source_edge_ids),
        },
        "sampling": {
            "requested_pair_count": active.sample_pair_count,
            "selected_pair_count": len(samples),
            "mapped_pair_count": mapped_count,
            "excluded_pair_count": excluded_count,
            "mapping_loss_ratio": mapping_loss_ratio,
            "seed": active.sample_seed,
        },
        "impact": {
            "changed_source_count": len(changed_sources),
            "newly_unreachable_pair_count": unreachable_count,
            "newly_unreachable_pair_ratio": unreachable_count / affected_denominator,
            "route_stretch_pair_count": stretch_count,
            "route_stretch_pair_ratio": stretch_count / affected_denominator,
            "max_route_stretch_ratio": max_stretch,
        },
        "issue_count": len(ordered_issues),
        "rule_counts": rule_counts,
        "severity_counts": dict(
            sorted(Counter(issue.severity for issue in ordered_issues).items())
        ),
    }
    return GraphAnalysisResult(
        settings=active,
        settings_sha256=active.sha256(),
        baseline_graph=baseline_graph,
        candidate_graph=candidate_graph,
        summary=summary,
        metrics=metrics,
        samples=tuple(sorted(sample_records, key=lambda item: str(item["sample_id"]))),
        issues=ordered_issues,
    )
