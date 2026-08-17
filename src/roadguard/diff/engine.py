"""Deterministic, projection-aware road feature differencing."""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID, uuid5

from pyproj import Transformer
from shapely import from_wkb  # type: ignore[import-untyped]
from shapely.geometry import LineString, MultiLineString, Point  # type: ignore[import-untyped]
from shapely.ops import transform, unary_union  # type: ignore[import-untyped]
from shapely.strtree import STRtree  # type: ignore[import-untyped]

from roadguard.normalization import NormalizedFeature

ChangeType = Literal[
    "added",
    "removed",
    "geometry_changed",
    "attribute_changed",
    "geometry_and_attribute_changed",
    "split",
    "merge",
    "unchanged",
]
MatchLevel = Literal["id_match", "geometry_overlap", "unmatched"]
MatchDirection = Literal[
    "one_to_one",
    "one_to_many",
    "many_to_one",
    "baseline_only",
    "candidate_only",
]

CHANGE_NAMESPACE = UUID("52b5122d-b5ad-4bed-8ff6-38e2fd9496fd")
DIFF_ENGINE_VERSION = "m2-diff-engine/v1"
_NORMALIZED_TAGS = {"highway", "name", "oneway", "maxspeed"}


@dataclass(frozen=True)
class DiffSettings:
    geometry_tolerance_m: float = 3.0
    overlap_buffer_m: float = 3.0
    overlap_ratio: float = 0.8
    grid_size_m: float = 500.0

    def __post_init__(self) -> None:
        if self.geometry_tolerance_m <= 0:
            raise ValueError("geometry_tolerance_m must be positive")
        if self.overlap_buffer_m <= 0:
            raise ValueError("overlap_buffer_m must be positive")
        if not 0 < self.overlap_ratio <= 1:
            raise ValueError("overlap_ratio must be in (0, 1]")
        if self.grid_size_m <= 0:
            raise ValueError("grid_size_m must be positive")

    def as_dict(self) -> dict[str, float]:
        return {
            "geometry_tolerance_m": self.geometry_tolerance_m,
            "overlap_buffer_m": self.overlap_buffer_m,
            "overlap_ratio": self.overlap_ratio,
            "grid_size_m": self.grid_size_m,
        }

    def sha256(self) -> str:
        payload = json.dumps(self.contract_dict(), sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(payload).hexdigest()

    def contract_dict(self) -> dict[str, Any]:
        return {"engine_version": DIFF_ENGINE_VERSION, "settings": self.as_dict()}


@dataclass(frozen=True)
class RoadChange:
    id: UUID
    match_group_id: UUID
    change_type: ChangeType
    match_level: MatchLevel
    match_direction: MatchDirection
    baseline_ids: tuple[str, ...]
    candidate_ids: tuple[str, ...]
    changed_fields: dict[str, dict[str, Any]]
    hausdorff_distance_m: float | None
    length_change_ratio: float | None
    grid_cell: str
    before_geometry: bytes | None
    after_geometry: bytes | None
    evidence: dict[str, Any]


@dataclass(frozen=True)
class DiffResult:
    settings: DiffSettings
    settings_sha256: str
    changes: tuple[RoadChange, ...]
    summary: dict[str, Any]


@dataclass(frozen=True)
class _FeatureGeometry:
    feature: NormalizedFeature
    wgs84: LineString
    projected: LineString


@dataclass(frozen=True)
class _Proposal:
    change_type: Literal["split", "merge"]
    baseline_ids: tuple[str, ...]
    candidate_ids: tuple[str, ...]
    score: float
    evidence: dict[str, Any]


def _coverage(line: LineString, reference: LineString | MultiLineString, buffer_m: float) -> float:
    if line.length == 0:
        return 0.0
    return float(line.intersection(reference.buffer(buffer_m)).length / line.length)


def _as_multiline(lines: list[LineString]) -> MultiLineString:
    return MultiLineString([list(line.coords) for line in lines])


def _group_value(features: list[NormalizedFeature], field: str) -> Any:
    if field.startswith("tag:"):
        key = field.split(":", 1)[1]
        values = [feature.tags.get(key) for feature in features]
    else:
        values = [getattr(feature, field) for feature in features]
    unique = sorted({json.dumps(value, ensure_ascii=False, sort_keys=True) for value in values})
    decoded = [json.loads(value) for value in unique]
    return decoded[0] if len(decoded) == 1 else decoded


def _attribute_changes(
    baseline: list[NormalizedFeature],
    candidate: list[NormalizedFeature],
    *,
    include_source_id: bool = False,
) -> dict[str, dict[str, Any]]:
    fields = ["road_class", "name", "oneway_direction", "maxspeed_raw"]
    tag_keys = sorted(
        set().union(*(feature.tags for feature in baseline + candidate)) - _NORMALIZED_TAGS
    )
    fields.extend(f"tag:{key}" for key in tag_keys)
    if include_source_id:
        fields.insert(0, "source_id")
    changed: dict[str, dict[str, Any]] = {}
    for field in fields:
        before = _group_value(baseline, field)
        after = _group_value(candidate, field)
        if before != after:
            changed[field] = {"before": before, "after": after}
    return changed


def _geometry_metrics(
    baseline: list[_FeatureGeometry], candidate: list[_FeatureGeometry]
) -> tuple[float | None, float | None, MultiLineString | None, MultiLineString | None]:
    before_wgs84 = _as_multiline([item.wgs84 for item in baseline]) if baseline else None
    after_wgs84 = _as_multiline([item.wgs84 for item in candidate]) if candidate else None
    if not baseline or not candidate:
        return None, None, before_wgs84, after_wgs84
    before = _as_multiline([item.projected for item in baseline])
    after = _as_multiline([item.projected for item in candidate])
    baseline_length = math.fsum(item.projected.length for item in baseline)
    candidate_length = math.fsum(item.projected.length for item in candidate)
    length_ratio = (
        (candidate_length - baseline_length) / baseline_length if baseline_length else None
    )
    return float(before.hausdorff_distance(after)), length_ratio, before_wgs84, after_wgs84


def _orientation_reversed(
    baseline: _FeatureGeometry,
    candidate: _FeatureGeometry,
    tolerance_m: float,
) -> bool:
    old_start = Point(baseline.projected.coords[0])
    old_end = Point(baseline.projected.coords[-1])
    new_start = Point(candidate.projected.coords[0])
    new_end = Point(candidate.projected.coords[-1])
    same_direction = max(old_start.distance(new_start), old_end.distance(new_end))
    reverse_direction = max(old_start.distance(new_end), old_end.distance(new_start))
    return bool(reverse_direction <= tolerance_m and reverse_direction < same_direction)


def _grid_cell(
    baseline: list[_FeatureGeometry],
    candidate: list[_FeatureGeometry],
    analysis_crs: str,
    grid_size_m: float,
) -> str:
    geometry = unary_union(
        [item.projected for item in baseline] + [item.projected for item in candidate]
    )
    centroid = geometry.centroid
    x = math.floor(centroid.x / grid_size_m)
    y = math.floor(centroid.y / grid_size_m)
    return f"{analysis_crs}:{x}:{y}"


def _change_id(
    identity: str,
    change_type: ChangeType,
    baseline_ids: tuple[str, ...],
    candidate_ids: tuple[str, ...],
) -> UUID:
    value = "|".join((identity, change_type, ",".join(baseline_ids), ",".join(candidate_ids)))
    return uuid5(CHANGE_NAMESPACE, value)


def _build_change(
    *,
    identity: str,
    change_type: ChangeType,
    match_level: MatchLevel,
    match_direction: MatchDirection,
    baseline: list[_FeatureGeometry],
    candidate: list[_FeatureGeometry],
    analysis_crs: str,
    settings: DiffSettings,
    evidence: dict[str, Any] | None = None,
    include_source_id: bool = False,
) -> RoadChange:
    baseline_ids = tuple(sorted(item.feature.source_id for item in baseline))
    candidate_ids = tuple(sorted(item.feature.source_id for item in candidate))
    hausdorff, length_ratio, before, after = _geometry_metrics(baseline, candidate)
    changed_fields = (
        _attribute_changes(
            [item.feature for item in baseline],
            [item.feature for item in candidate],
            include_source_id=include_source_id,
        )
        if baseline and candidate
        else {}
    )
    change_id = _change_id(identity, change_type, baseline_ids, candidate_ids)
    return RoadChange(
        id=change_id,
        match_group_id=change_id,
        change_type=change_type,
        match_level=match_level,
        match_direction=match_direction,
        baseline_ids=baseline_ids,
        candidate_ids=candidate_ids,
        changed_fields=changed_fields,
        hausdorff_distance_m=hausdorff,
        length_change_ratio=length_ratio,
        grid_cell=_grid_cell(baseline, candidate, analysis_crs, settings.grid_size_m),
        before_geometry=None if before is None else before.wkb,
        after_geometry=None if after is None else after.wkb,
        evidence=evidence or {},
    )


def _project_features(
    features: list[NormalizedFeature], transformer: Transformer
) -> dict[str, _FeatureGeometry]:
    projected: dict[str, _FeatureGeometry] = {}
    for feature in features:
        if feature.source_id in projected:
            raise ValueError(f"duplicate source_id in diff input: {feature.source_id}")
        geometry = from_wkb(feature.geometry)
        if not isinstance(geometry, LineString):
            raise ValueError(f"feature {feature.source_id} is not a LineString")
        projected[feature.source_id] = _FeatureGeometry(
            feature=feature,
            wgs84=geometry,
            projected=transform(transformer.transform, geometry),
        )
    return projected


def _anchor_proposals(
    common: list[str],
    baseline: dict[str, _FeatureGeometry],
    candidate: dict[str, _FeatureGeometry],
    removed: dict[str, _FeatureGeometry],
    added: dict[str, _FeatureGeometry],
    settings: DiffSettings,
) -> list[_Proposal]:
    removed_ids = sorted(removed)
    added_ids = sorted(added)
    removed_geometries = [removed[key].projected for key in removed_ids]
    added_geometries = [added[key].projected for key in added_ids]
    removed_tree = STRtree(removed_geometries) if removed_geometries else None
    added_tree = STRtree(added_geometries) if added_geometries else None
    proposals: list[_Proposal] = []

    for source_id in common:
        old = baseline[source_id]
        new = candidate[source_id]
        if old.projected.hausdorff_distance(new.projected) <= settings.geometry_tolerance_m:
            continue

        anchor_coverage = _coverage(new.projected, old.projected, settings.overlap_buffer_m)
        split_extras: list[str] = []
        if anchor_coverage >= settings.overlap_ratio and added_tree is not None:
            for index in added_tree.query(old.projected.buffer(settings.overlap_buffer_m)):
                extra_id = added_ids[int(index)]
                extra = added[extra_id]
                if extra.feature.road_class != old.feature.road_class:
                    continue
                if (
                    _coverage(extra.projected, old.projected, settings.overlap_buffer_m)
                    >= settings.overlap_ratio
                ):
                    split_extras.append(extra_id)
        if split_extras:
            new_union = unary_union(
                [new.projected] + [added[key].projected for key in split_extras]
            )
            group_coverage = _coverage(old.projected, new_union, settings.overlap_buffer_m)
            if group_coverage >= settings.overlap_ratio:
                score = min(group_coverage, anchor_coverage)
                proposals.append(
                    _Proposal(
                        change_type="split",
                        baseline_ids=(source_id,),
                        candidate_ids=tuple(sorted((source_id, *split_extras))),
                        score=score,
                        evidence={
                            "anchor_id": source_id,
                            "baseline_coverage": group_coverage,
                            "anchor_coverage": anchor_coverage,
                        },
                    )
                )

        anchor_coverage = _coverage(old.projected, new.projected, settings.overlap_buffer_m)
        merge_extras: list[str] = []
        if anchor_coverage >= settings.overlap_ratio and removed_tree is not None:
            for index in removed_tree.query(new.projected.buffer(settings.overlap_buffer_m)):
                extra_id = removed_ids[int(index)]
                extra = removed[extra_id]
                if extra.feature.road_class != new.feature.road_class:
                    continue
                if (
                    _coverage(extra.projected, new.projected, settings.overlap_buffer_m)
                    >= settings.overlap_ratio
                ):
                    merge_extras.append(extra_id)
        if merge_extras:
            old_union = unary_union(
                [old.projected] + [removed[key].projected for key in merge_extras]
            )
            group_coverage = _coverage(new.projected, old_union, settings.overlap_buffer_m)
            if group_coverage >= settings.overlap_ratio:
                score = min(group_coverage, anchor_coverage)
                proposals.append(
                    _Proposal(
                        change_type="merge",
                        baseline_ids=tuple(sorted((source_id, *merge_extras))),
                        candidate_ids=(source_id,),
                        score=score,
                        evidence={
                            "anchor_id": source_id,
                            "candidate_coverage": group_coverage,
                            "anchor_coverage": anchor_coverage,
                        },
                    )
                )
    return proposals


def _select_anchor_proposals(
    proposals: list[_Proposal], common: set[str]
) -> tuple[list[_Proposal], set[str], set[str], set[str]]:
    selected: list[_Proposal] = []
    used_common: set[str] = set()
    used_removed: set[str] = set()
    used_added: set[str] = set()
    ordered = sorted(
        proposals,
        key=lambda item: (
            -item.score,
            item.change_type,
            item.baseline_ids,
            item.candidate_ids,
        ),
    )
    for proposal in ordered:
        proposal_common = (set(proposal.baseline_ids) | set(proposal.candidate_ids)) & common
        proposal_removed = set(proposal.baseline_ids) - common
        proposal_added = set(proposal.candidate_ids) - common
        if (
            proposal_common & used_common
            or proposal_removed & used_removed
            or proposal_added & used_added
        ):
            continue
        selected.append(proposal)
        used_common.update(proposal_common)
        used_removed.update(proposal_removed)
        used_added.update(proposal_added)
    return selected, used_common, used_removed, used_added


def _unmatched_components(
    removed: dict[str, _FeatureGeometry],
    added: dict[str, _FeatureGeometry],
    settings: DiffSettings,
) -> list[tuple[tuple[str, ...], tuple[str, ...], dict[tuple[str, str], tuple[float, float]]]]:
    removed_ids = sorted(removed)
    added_ids = sorted(added)
    if not removed_ids or not added_ids:
        return []
    added_geometries = [added[key].projected for key in added_ids]
    tree = STRtree(added_geometries)
    edges: dict[tuple[str, str], tuple[float, float]] = {}
    adjacency: dict[str, set[str]] = defaultdict(set)
    for old_id in removed_ids:
        old = removed[old_id]
        for index in tree.query(old.projected.buffer(settings.overlap_buffer_m)):
            new_id = added_ids[int(index)]
            new = added[new_id]
            if old.feature.road_class != new.feature.road_class:
                continue
            old_coverage = _coverage(old.projected, new.projected, settings.overlap_buffer_m)
            new_coverage = _coverage(new.projected, old.projected, settings.overlap_buffer_m)
            if max(old_coverage, new_coverage) < settings.overlap_ratio:
                continue
            edges[(old_id, new_id)] = (old_coverage, new_coverage)
            adjacency[f"b:{old_id}"].add(f"c:{new_id}")
            adjacency[f"c:{new_id}"].add(f"b:{old_id}")

    components: list[
        tuple[tuple[str, ...], tuple[str, ...], dict[tuple[str, str], tuple[float, float]]]
    ] = []
    visited: set[str] = set()
    for start in sorted(adjacency):
        if start in visited:
            continue
        queue = deque([start])
        old_component: set[str] = set()
        new_component: set[str] = set()
        while queue:
            node = queue.popleft()
            if node in visited:
                continue
            visited.add(node)
            side, source_id = node.split(":", 1)
            (old_component if side == "b" else new_component).add(source_id)
            queue.extend(sorted(adjacency[node] - visited))
        component_edges = {
            pair: coverage
            for pair, coverage in edges.items()
            if pair[0] in old_component and pair[1] in new_component
        }
        components.append(
            (tuple(sorted(old_component)), tuple(sorted(new_component)), component_edges)
        )
    return components


def _dataset_metrics(features: list[_FeatureGeometry]) -> dict[str, Any]:
    count = len(features)
    class_counts: Counter[str] = Counter()
    class_lengths: dict[str, float] = defaultdict(float)
    duplicate_keys: Counter[str] = Counter()
    valid_count = 0
    oneway_count = 0
    maxspeed_count = 0
    name_count = 0
    total_length = 0.0
    for item in features:
        feature = item.feature
        class_counts[feature.road_class] += 1
        class_lengths[feature.road_class] += feature.length_m
        total_length += feature.length_m
        duplicate_keys[item.projected.normalize().wkb_hex] += 1
        valid_count += int(item.projected.is_valid and not item.projected.is_empty)
        oneway_count += int(feature.oneway_direction in {"forward", "reverse"})
        maxspeed_count += int(feature.maxspeed_raw is not None)
        name_count += int(feature.name is not None)
    duplicate_count = sum(value - 1 for value in duplicate_keys.values() if value > 1)

    def ratio(value: int) -> float:
        return value / count if count else 0.0

    return {
        "feature_count": count,
        "total_length_m": total_length,
        "road_class_counts": dict(sorted(class_counts.items())),
        "road_class_length_m": dict(sorted(class_lengths.items())),
        "oneway_ratio": ratio(oneway_count),
        "maxspeed_present_ratio": ratio(maxspeed_count),
        "name_present_ratio": ratio(name_count),
        "missing_name_ratio": ratio(count - name_count),
        "missing_maxspeed_ratio": ratio(count - maxspeed_count),
        "unknown_oneway_ratio": ratio(count - oneway_count),
        "geometry_invalid_ratio": ratio(count - valid_count),
        "exact_duplicate_ratio": ratio(duplicate_count),
    }


def _summary(
    changes: list[RoadChange],
    baseline: list[_FeatureGeometry],
    candidate: list[_FeatureGeometry],
) -> dict[str, Any]:
    type_counts = Counter(change.change_type for change in changes)
    match_counts = Counter(change.match_level for change in changes)
    changed_count = len(changes) - type_counts["unchanged"]
    split_merge_count = type_counts["split"] + type_counts["merge"]
    baseline_metrics = _dataset_metrics(baseline)
    candidate_metrics = _dataset_metrics(candidate)
    all_classes = sorted(
        set(baseline_metrics["road_class_counts"]) | set(candidate_metrics["road_class_counts"])
    )
    road_classes: dict[str, dict[str, float | int]] = {}
    for road_class in all_classes:
        baseline_count = int(baseline_metrics["road_class_counts"].get(road_class, 0))
        candidate_count = int(candidate_metrics["road_class_counts"].get(road_class, 0))
        baseline_length = float(baseline_metrics["road_class_length_m"].get(road_class, 0.0))
        candidate_length = float(candidate_metrics["road_class_length_m"].get(road_class, 0.0))
        road_classes[road_class] = {
            "baseline_count": baseline_count,
            "candidate_count": candidate_count,
            "count_delta": candidate_count - baseline_count,
            "baseline_length_m": baseline_length,
            "candidate_length_m": candidate_length,
            "length_delta_m": candidate_length - baseline_length,
        }
    grid_counts = Counter(
        change.grid_cell for change in changes if change.change_type != "unchanged"
    )
    ordered_types: tuple[ChangeType, ...] = (
        "added",
        "removed",
        "geometry_changed",
        "attribute_changed",
        "geometry_and_attribute_changed",
        "split",
        "merge",
        "unchanged",
    )
    ordered_levels: tuple[MatchLevel, ...] = (
        "id_match",
        "geometry_overlap",
        "unmatched",
    )
    modified_types: tuple[ChangeType, ...] = (
        "geometry_changed",
        "attribute_changed",
        "geometry_and_attribute_changed",
        "split",
        "merge",
    )
    total_groups = len(changes)
    baseline_length = float(baseline_metrics["total_length_m"])
    candidate_length = float(candidate_metrics["total_length_m"])
    return {
        "total_match_groups": total_groups,
        "changed_match_groups": changed_count,
        "change_counts": {key: type_counts[key] for key in ordered_types},
        "change_proportions": {
            key: (type_counts[key] / total_groups if total_groups else 0.0) for key in ordered_types
        },
        "match_level_counts": {key: match_counts[key] for key in ordered_levels},
        "modified_count": sum(type_counts[key] for key in modified_types),
        "split_merge": {
            "group_count": split_merge_count,
            "share_of_changed_groups": (
                split_merge_count / changed_count if changed_count else 0.0
            ),
        },
        "baseline": baseline_metrics,
        "candidate": candidate_metrics,
        "total_length_delta_m": candidate_length - baseline_length,
        "total_length_change_ratio": (
            (candidate_length - baseline_length) / baseline_length if baseline_length else None
        ),
        "road_classes": road_classes,
        "change_density_by_grid": dict(sorted(grid_counts.items())),
    }


def compute_diff(
    baseline_features: list[NormalizedFeature],
    candidate_features: list[NormalizedFeature],
    *,
    analysis_crs: str,
    settings: DiffSettings | None = None,
    identity: str = "roadguard-diff",
) -> DiffResult:
    """Compare two normalized snapshots without relying on database row ids."""
    active_settings = settings or DiffSettings()
    transformer = Transformer.from_crs("EPSG:4326", analysis_crs, always_xy=True)
    baseline = _project_features(baseline_features, transformer)
    candidate = _project_features(candidate_features, transformer)
    common = sorted(set(baseline) & set(candidate))
    removed = {key: baseline[key] for key in sorted(set(baseline) - set(candidate))}
    added = {key: candidate[key] for key in sorted(set(candidate) - set(baseline))}
    proposals = _anchor_proposals(common, baseline, candidate, removed, added, active_settings)
    selected, used_common, used_removed, used_added = _select_anchor_proposals(
        proposals, set(common)
    )
    changes: list[RoadChange] = []
    for proposal in selected:
        changes.append(
            _build_change(
                identity=identity,
                change_type=proposal.change_type,
                match_level="geometry_overlap",
                match_direction=(
                    "one_to_many" if proposal.change_type == "split" else "many_to_one"
                ),
                baseline=[baseline[key] for key in proposal.baseline_ids],
                candidate=[candidate[key] for key in proposal.candidate_ids],
                analysis_crs=analysis_crs,
                settings=active_settings,
                evidence=proposal.evidence,
            )
        )

    remaining_removed = {key: value for key, value in removed.items() if key not in used_removed}
    remaining_added = {key: value for key, value in added.items() if key not in used_added}
    geometrically_matched_removed: set[str] = set()
    geometrically_matched_added: set[str] = set()
    for old_ids, new_ids, edge_coverage in _unmatched_components(
        remaining_removed, remaining_added, active_settings
    ):
        old_group = [remaining_removed[key] for key in old_ids]
        new_group = [remaining_added[key] for key in new_ids]
        change_type: ChangeType | None = None
        direction: MatchDirection = "one_to_one"
        evidence: dict[str, Any] = {
            "pair_coverage": {
                f"{old_id}->{new_id}": {
                    "baseline": coverage[0],
                    "candidate": coverage[1],
                }
                for (old_id, new_id), coverage in sorted(edge_coverage.items())
            }
        }
        if len(old_ids) == 1 and len(new_ids) == 1:
            coverage = edge_coverage[(old_ids[0], new_ids[0])]
            if min(coverage) >= active_settings.overlap_ratio:
                attribute_changes = _attribute_changes(
                    [old_group[0].feature],
                    [new_group[0].feature],
                    include_source_id=True,
                )
                hausdorff = old_group[0].projected.hausdorff_distance(new_group[0].projected)
                reversed_direction = _orientation_reversed(
                    old_group[0], new_group[0], active_settings.geometry_tolerance_m
                )
                directional = any(
                    item.feature.oneway_direction in {"forward", "reverse"}
                    for item in (*old_group, *new_group)
                )
                geometry_changed = hausdorff > active_settings.geometry_tolerance_m or (
                    reversed_direction and directional
                )
                if reversed_direction:
                    evidence["orientation_reversed"] = True
                change_type = (
                    "geometry_and_attribute_changed"
                    if geometry_changed and attribute_changes
                    else "geometry_changed"
                    if geometry_changed
                    else "attribute_changed"
                )
        elif len(old_ids) == 1:
            union = unary_union([item.projected for item in new_group])
            group_coverage = _coverage(
                old_group[0].projected, union, active_settings.overlap_buffer_m
            )
            member_coverage = [
                _coverage(item.projected, old_group[0].projected, active_settings.overlap_buffer_m)
                for item in new_group
            ]
            if group_coverage >= active_settings.overlap_ratio and all(
                value >= active_settings.overlap_ratio for value in member_coverage
            ):
                change_type = "split"
                direction = "one_to_many"
                evidence["baseline_coverage"] = group_coverage
        elif len(new_ids) == 1:
            union = unary_union([item.projected for item in old_group])
            group_coverage = _coverage(
                new_group[0].projected, union, active_settings.overlap_buffer_m
            )
            member_coverage = [
                _coverage(item.projected, new_group[0].projected, active_settings.overlap_buffer_m)
                for item in old_group
            ]
            if group_coverage >= active_settings.overlap_ratio and all(
                value >= active_settings.overlap_ratio for value in member_coverage
            ):
                change_type = "merge"
                direction = "many_to_one"
                evidence["candidate_coverage"] = group_coverage
        if change_type is None:
            continue
        geometrically_matched_removed.update(old_ids)
        geometrically_matched_added.update(new_ids)
        changes.append(
            _build_change(
                identity=identity,
                change_type=change_type,
                match_level="geometry_overlap",
                match_direction=direction,
                baseline=old_group,
                candidate=new_group,
                analysis_crs=analysis_crs,
                settings=active_settings,
                evidence=evidence,
                include_source_id=len(old_ids) == len(new_ids) == 1,
            )
        )

    for source_id in common:
        if source_id in used_common:
            continue
        old = baseline[source_id]
        new = candidate[source_id]
        attribute_changes = _attribute_changes([old.feature], [new.feature])
        hausdorff = old.projected.hausdorff_distance(new.projected)
        reversed_direction = _orientation_reversed(old, new, active_settings.geometry_tolerance_m)
        directional = any(
            item.feature.oneway_direction in {"forward", "reverse"} for item in (old, new)
        )
        geometry_changed = hausdorff > active_settings.geometry_tolerance_m or (
            reversed_direction and directional
        )
        change_type = (
            "geometry_and_attribute_changed"
            if geometry_changed and attribute_changes
            else "geometry_changed"
            if geometry_changed
            else "attribute_changed"
            if attribute_changes
            else "unchanged"
        )
        changes.append(
            _build_change(
                identity=identity,
                change_type=change_type,
                match_level="id_match",
                match_direction="one_to_one",
                baseline=[old],
                candidate=[new],
                analysis_crs=analysis_crs,
                settings=active_settings,
                evidence={"orientation_reversed": True} if reversed_direction else None,
            )
        )

    for source_id in sorted(set(remaining_removed) - geometrically_matched_removed):
        changes.append(
            _build_change(
                identity=identity,
                change_type="removed",
                match_level="unmatched",
                match_direction="baseline_only",
                baseline=[remaining_removed[source_id]],
                candidate=[],
                analysis_crs=analysis_crs,
                settings=active_settings,
            )
        )
    for source_id in sorted(set(remaining_added) - geometrically_matched_added):
        changes.append(
            _build_change(
                identity=identity,
                change_type="added",
                match_level="unmatched",
                match_direction="candidate_only",
                baseline=[],
                candidate=[remaining_added[source_id]],
                analysis_crs=analysis_crs,
                settings=active_settings,
            )
        )
    changes.sort(
        key=lambda change: (
            change.change_type,
            change.baseline_ids,
            change.candidate_ids,
        )
    )
    return DiffResult(
        settings=active_settings,
        settings_sha256=active_settings.sha256(),
        changes=tuple(changes),
        summary=_summary(changes, list(baseline.values()), list(candidate.values())),
    )
