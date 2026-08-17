"""Deterministic, immutable GeoJSON fault injection for M5 evaluation."""

from __future__ import annotations

import hashlib
import json
import math
import shutil
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast
from uuid import UUID, uuid5

import networkx as nx  # type: ignore[import-untyped]
from pyproj import Transformer
from shapely.geometry import LineString, mapping, shape  # type: ignore[import-untyped]
from shapely.ops import transform  # type: ignore[import-untyped]

from roadguard.canonical import canonical_features, canonical_sha256, file_sha256
from roadguard.errors import ContractError, ReproducibilityError
from roadguard.geojson import load_feature_collection, write_feature_collection
from roadguard.graph import GraphSettings, build_road_graph
from roadguard.normalization import normalize_features

FAULT_INJECTOR_VERSION = "m5-fault-injector/v1"
FAULT_INJECTION_SCHEMA_VERSION = "m5-fault-injection/v1"
FAULT_NAMESPACE = UUID("102f065f-daf0-4735-bf23-46c78f2e5d43")

FaultType = Literal[
    "delete_critical_edge",
    "shift_endpoint",
    "duplicate_segment",
    "flip_oneway",
    "invalid_road_class",
    "remove_key_attribute",
    "displace_geometry",
]

FAULT_CATALOG: tuple[FaultType, ...] = (
    "delete_critical_edge",
    "shift_endpoint",
    "duplicate_segment",
    "flip_oneway",
    "invalid_road_class",
    "remove_key_attribute",
    "displace_geometry",
)
DEFAULT_COMBINATION: tuple[FaultType, ...] = ("shift_endpoint", "invalid_road_class")

_EXPECTED_RULES: dict[FaultType, tuple[str, ...]] = {
    "delete_critical_edge": ("RG303_SMALL_EDIT_LARGE_IMPACT",),
    "shift_endpoint": ("RG202_NEAR_MISS_ENDPOINT",),
    "duplicate_segment": ("RG201_DUPLICATE_SEGMENT",),
    "flip_oneway": ("RG102_ONEWAY_TRANSITION",),
    "invalid_road_class": ("RG101_ROAD_CLASS_VALID",),
    "remove_key_attribute": ("RG103_ATTRIBUTE_REGRESSION",),
    "displace_geometry": ("RG003_COORDINATE_BOUNDS",),
}


@dataclass(frozen=True)
class FaultSettings:
    seed: int = 20260817
    endpoint_shift_m: float = 0.75
    geometry_displacement_m: float = 50_000.0
    invalid_road_class: str = "roadguard-invalid"
    include_default_combination: bool = True
    attribute_completeness_drop: float = 0.10
    critical_sample_pair_count: int = 300

    def __post_init__(self) -> None:
        if self.seed < 0:
            raise ValueError("fault seed must be non-negative")
        if self.endpoint_shift_m <= 0 or self.geometry_displacement_m <= 0:
            raise ValueError("fault geometry distances must be positive")
        if not self.invalid_road_class.strip():
            raise ValueError("invalid_road_class must not be empty")
        if not 0 < self.attribute_completeness_drop <= 1:
            raise ValueError("attribute_completeness_drop must be in (0, 1]")
        if self.critical_sample_pair_count < 1:
            raise ValueError("critical_sample_pair_count must be positive")

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> FaultSettings:
        return cls(**dict(value))

    def contract_dict(self) -> dict[str, Any]:
        return {
            "engine_version": FAULT_INJECTOR_VERSION,
            "settings": {
                "seed": self.seed,
                "endpoint_shift_m": self.endpoint_shift_m,
                "geometry_displacement_m": self.geometry_displacement_m,
                "invalid_road_class": self.invalid_road_class,
                "include_default_combination": self.include_default_combination,
                "attribute_completeness_drop": self.attribute_completeness_drop,
                "critical_sample_pair_count": self.critical_sample_pair_count,
            },
        }

    def sha256(self) -> str:
        payload = json.dumps(self.contract_dict(), sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True)
class FaultRecord:
    id: UUID
    fault_type: FaultType
    seed: int
    target_source_ids: tuple[str, ...]
    generated_source_ids: tuple[str, ...]
    expected_rule_ids: tuple[str, ...]
    parameters: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "fault_type": self.fault_type,
            "seed": self.seed,
            "target_source_ids": list(self.target_source_ids),
            "generated_source_ids": list(self.generated_source_ids),
            "expected_rule_ids": list(self.expected_rule_ids),
            "parameters": self.parameters,
        }


def _copy_features(features: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return cast(list[dict[str, Any]], json.loads(json.dumps(list(features), ensure_ascii=False)))


def _source_id(feature: Mapping[str, Any]) -> str:
    properties = feature.get("properties")
    if not isinstance(properties, Mapping) or not properties.get("@osmId"):
        raise ContractError("fault input feature has no @osmId")
    return str(properties["@osmId"])


def _stable_rank(seed: int, namespace: str, *values: object) -> str:
    text = "|".join((str(seed), namespace, *(str(value) for value in values)))
    return hashlib.sha256(text.encode()).hexdigest()


def _ordered_features(
    features: Sequence[dict[str, Any]], seed: int, namespace: str
) -> list[dict[str, Any]]:
    return sorted(
        features,
        key=lambda feature: (
            _stable_rank(seed, namespace, _source_id(feature)),
            _source_id(feature),
        ),
    )


def _properties(feature: dict[str, Any]) -> dict[str, Any]:
    properties = feature.get("properties")
    if not isinstance(properties, dict):
        raise ContractError(f"feature {_source_id(feature)} properties must be an object")
    return properties


def _mark_changed(feature: dict[str, Any]) -> None:
    properties = _properties(feature)
    try:
        properties["@version"] = int(properties.get("@version", 0)) + 1
    except (TypeError, ValueError):
        properties["@version"] = 1


def _line(feature: Mapping[str, Any]) -> LineString:
    geometry = feature.get("geometry")
    try:
        value = shape(geometry)
    except (TypeError, ValueError) as exc:
        raise ContractError(f"feature {_source_id(feature)} has invalid geometry") from exc
    if not isinstance(value, LineString) or value.is_empty or len(value.coords) < 2:
        raise ContractError(f"feature {_source_id(feature)} must be a non-empty LineString")
    return value


def _fault_id(
    input_sha256: str,
    fault_type: FaultType,
    seed: int,
    targets: Sequence[str],
    parameters: Mapping[str, Any],
) -> UUID:
    identity = json.dumps(
        {
            "input_sha256": input_sha256,
            "fault_type": fault_type,
            "seed": seed,
            "targets": sorted(targets),
            "parameters": parameters,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return uuid5(FAULT_NAMESPACE, identity)


def _record(
    input_sha256: str,
    fault_type: FaultType,
    settings: FaultSettings,
    targets: Sequence[str],
    parameters: dict[str, Any],
    generated: Sequence[str] = (),
) -> FaultRecord:
    fault_id = _fault_id(input_sha256, fault_type, settings.seed, targets, parameters)
    return FaultRecord(
        id=fault_id,
        fault_type=fault_type,
        seed=settings.seed,
        target_source_ids=tuple(sorted(targets)),
        generated_source_ids=tuple(sorted(generated)),
        expected_rule_ids=_EXPECTED_RULES[fault_type],
        parameters=parameters,
    )


def _critical_source_id(
    features: Sequence[dict[str, Any]],
    analysis_crs: str,
    settings: FaultSettings,
    graph_settings: GraphSettings,
) -> str:
    normalized = normalize_features(features, source_crs="EPSG:4326", analysis_crs=analysis_crs)
    road_graph = build_road_graph(
        normalized, analysis_crs=analysis_crs, settings=graph_settings
    ).graph
    nodes = sorted(str(node) for node in road_graph.nodes)
    sample_width = max(2, math.ceil(math.sqrt(settings.critical_sample_pair_count)))
    origins = sorted(
        nodes,
        key=lambda node: (_stable_rank(settings.seed, "critical-origin", node), node),
    )[:sample_width]
    destinations = sorted(
        nodes,
        key=lambda node: (_stable_rank(settings.seed, "critical-destination", node), node),
    )[:sample_width]
    pairs = sorted(
        ((left, right) for left in origins for right in destinations if left != right),
        key=lambda pair: (_stable_rank(settings.seed, "critical-pair", *pair), pair),
    )[: settings.critical_sample_pair_count]
    counts: Counter[str] = Counter()
    selected = 0
    for origin, destination in pairs:
        if selected >= settings.critical_sample_pair_count:
            break
        try:
            path = nx.shortest_path(road_graph, origin, destination, weight="length_m")
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            continue
        selected += 1
        for left, right in zip(path, path[1:], strict=False):
            edge_data = road_graph.get_edge_data(left, right)
            if not edge_data:
                continue
            _, values = min(
                edge_data.items(),
                key=lambda item: (float(item[1].get("length_m", math.inf)), str(item[0])),
            )
            counts[str(values["source_id"])] += 1
    if counts:
        return min(
            counts,
            key=lambda source_id: (
                -counts[source_id],
                _stable_rank(settings.seed, "critical-source", source_id),
                source_id,
            ),
        )
    return _source_id(_ordered_features(features, settings.seed, "critical-fallback")[0])


def _delete_critical_edge(
    features: list[dict[str, Any]],
    *,
    input_sha256: str,
    analysis_crs: str,
    settings: FaultSettings,
    graph_settings: GraphSettings,
) -> tuple[list[dict[str, Any]], FaultRecord]:
    target = _critical_source_id(features, analysis_crs, settings, graph_settings)
    output = [feature for feature in features if _source_id(feature) != target]
    parameters = {"selection": "fixed-OD shortest-path frequency"}
    return output, _record(input_sha256, "delete_critical_edge", settings, (target,), parameters)


def _shared_endpoint_target(
    features: Sequence[dict[str, Any]], analysis_crs: str, seed: int
) -> tuple[str, int]:
    transformer = Transformer.from_crs("EPSG:4326", analysis_crs, always_xy=True)
    endpoints: list[tuple[str, int, tuple[float, float]]] = []
    for feature in features:
        projected = transform(transformer.transform, _line(feature))
        endpoints.extend(
            [
                (_source_id(feature), 0, tuple(projected.coords[0])),
                (_source_id(feature), -1, tuple(projected.coords[-1])),
            ]
        )
    candidates: list[tuple[str, int]] = []
    for index, (source_id, position, point) in enumerate(endpoints):
        if any(
            other_id != source_id and math.dist(point, other_point) <= 0.05
            for other_id, _, other_point in endpoints[index + 1 :] + endpoints[:index]
        ):
            candidates.append((source_id, position))
    if not candidates:
        raise ContractError("shift_endpoint requires at least one shared road endpoint")
    return min(
        set(candidates),
        key=lambda item: (_stable_rank(seed, "shared-endpoint", *item), item),
    )


def _shift_endpoint(
    features: list[dict[str, Any]],
    *,
    input_sha256: str,
    analysis_crs: str,
    settings: FaultSettings,
) -> tuple[list[dict[str, Any]], FaultRecord]:
    target, position = _shared_endpoint_target(features, analysis_crs, settings.seed)
    forward = Transformer.from_crs("EPSG:4326", analysis_crs, always_xy=True)
    inverse = Transformer.from_crs(analysis_crs, "EPSG:4326", always_xy=True)
    for feature in features:
        if _source_id(feature) != target:
            continue
        projected = transform(forward.transform, _line(feature))
        coordinates = list(projected.coords)
        endpoint_index = 0 if position == 0 else len(coordinates) - 1
        neighbor_index = 1 if position == 0 else len(coordinates) - 2
        endpoint = coordinates[endpoint_index]
        neighbor = coordinates[neighbor_index]
        dx, dy = endpoint[0] - neighbor[0], endpoint[1] - neighbor[1]
        length = math.hypot(dx, dy)
        if length <= 0:
            raise ContractError(f"cannot shift zero-length endpoint on {target}")
        # A perpendicular nudge creates a genuine near miss without letting the
        # moved segment cross a neighboring road on its way out of the junction.
        normal_x, normal_y = -dy / length, dx / length
        sign = 1 if int(_stable_rank(settings.seed, "endpoint-side", target)[:2], 16) % 2 else -1
        coordinates[endpoint_index] = (
            endpoint[0] + sign * settings.endpoint_shift_m * normal_x,
            endpoint[1] + sign * settings.endpoint_shift_m * normal_y,
        )
        shifted = transform(inverse.transform, LineString(coordinates))
        feature["geometry"] = mapping(shifted)
        _mark_changed(feature)
        break
    parameters = {
        "endpoint": "start" if position == 0 else "end",
        "shift_m": settings.endpoint_shift_m,
    }
    return features, _record(input_sha256, "shift_endpoint", settings, (target,), parameters)


def _duplicate_segment(
    features: list[dict[str, Any]], *, input_sha256: str, settings: FaultSettings
) -> tuple[list[dict[str, Any]], FaultRecord]:
    source = _ordered_features(features, settings.seed, "duplicate-segment")[0]
    target = _source_id(source)
    parameters = {"geometry": "exact copy"}
    fault_id = _fault_id(input_sha256, "duplicate_segment", settings.seed, (target,), parameters)
    generated_id = f"way/rgfault-{fault_id.hex[:12]}"
    duplicate = _copy_features((source,))[0]
    properties = _properties(duplicate)
    properties["@osmId"] = generated_id
    properties["name"] = f"{properties.get('name') or target} fault copy"
    features.append(duplicate)
    return features, FaultRecord(
        id=fault_id,
        fault_type="duplicate_segment",
        seed=settings.seed,
        target_source_ids=(target,),
        generated_source_ids=(generated_id,),
        expected_rule_ids=_EXPECTED_RULES["duplicate_segment"],
        parameters=parameters,
    )


def _flip_oneway(
    features: list[dict[str, Any]], *, input_sha256: str, settings: FaultSettings
) -> tuple[list[dict[str, Any]], FaultRecord]:
    eligible = [
        feature
        for feature in features
        if str(_properties(feature).get("oneway", "")).strip().lower()
        in {"yes", "true", "1", "-1", "reverse", "no", "false", "0"}
    ]
    if not eligible:
        raise ContractError("flip_oneway requires an explicit oneway attribute")
    feature = _ordered_features(eligible, settings.seed, "flip-oneway")[0]
    target = _source_id(feature)
    properties = _properties(feature)
    before = str(properties["oneway"])
    normalized = before.strip().lower()
    after = "-1" if normalized in {"yes", "true", "1"} else "yes"
    properties["oneway"] = after
    _mark_changed(feature)
    parameters = {"before": before, "after": after}
    return features, _record(input_sha256, "flip_oneway", settings, (target,), parameters)


def _invalid_road_class(
    features: list[dict[str, Any]], *, input_sha256: str, settings: FaultSettings
) -> tuple[list[dict[str, Any]], FaultRecord]:
    feature = _ordered_features(features, settings.seed, "invalid-road-class")[0]
    target = _source_id(feature)
    properties = _properties(feature)
    before = properties.get("highway")
    properties["highway"] = settings.invalid_road_class
    _mark_changed(feature)
    parameters = {"before": before, "after": settings.invalid_road_class}
    return features, _record(input_sha256, "invalid_road_class", settings, (target,), parameters)


def _remove_key_attribute(
    features: list[dict[str, Any]], *, input_sha256: str, settings: FaultSettings
) -> tuple[list[dict[str, Any]], FaultRecord]:
    needed = math.ceil(len(features) * 4 * settings.attribute_completeness_drop)
    candidates = [
        (feature, key)
        for feature in features
        for key in ("name", "oneway", "maxspeed")
        if _properties(feature).get(key) not in (None, "")
    ]
    candidates.sort(
        key=lambda item: (
            _stable_rank(settings.seed, "remove-key-attribute", _source_id(item[0]), item[1]),
            _source_id(item[0]),
            item[1],
        )
    )
    if len(candidates) < needed:
        raise ContractError(
            "remove_key_attribute cannot reach the configured completeness-drop threshold"
        )
    removed: dict[str, list[str]] = {}
    for feature, key in candidates[:needed]:
        source_id = _source_id(feature)
        _properties(feature).pop(key, None)
        _mark_changed(feature)
        removed.setdefault(source_id, []).append(key)
    parameters = {
        "removed_fields": {key: sorted(value) for key, value in sorted(removed.items())},
        "target_drop_ratio": settings.attribute_completeness_drop,
    }
    return features, _record(
        input_sha256,
        "remove_key_attribute",
        settings,
        tuple(removed),
        parameters,
    )


def _displace_geometry(
    features: list[dict[str, Any]],
    *,
    input_sha256: str,
    analysis_crs: str,
    settings: FaultSettings,
) -> tuple[list[dict[str, Any]], FaultRecord]:
    feature = _ordered_features(features, settings.seed, "displace-geometry")[0]
    target = _source_id(feature)
    forward = Transformer.from_crs("EPSG:4326", analysis_crs, always_xy=True)
    inverse = Transformer.from_crs(analysis_crs, "EPSG:4326", always_xy=True)
    projected = transform(forward.transform, _line(feature))
    angle_rank = int(_stable_rank(settings.seed, "displacement-angle", target)[:8], 16)
    angle = angle_rank / 0xFFFFFFFF * math.tau
    dx = math.cos(angle) * settings.geometry_displacement_m
    dy = math.sin(angle) * settings.geometry_displacement_m
    displaced = LineString([(x + dx, y + dy) for x, y in projected.coords])
    feature["geometry"] = mapping(transform(inverse.transform, displaced))
    _mark_changed(feature)
    parameters = {
        "displacement_m": settings.geometry_displacement_m,
        "angle_degrees": angle * 180 / math.pi,
    }
    return features, _record(input_sha256, "displace_geometry", settings, (target,), parameters)


def _apply_fault(
    features: list[dict[str, Any]],
    fault_type: FaultType,
    *,
    input_sha256: str,
    analysis_crs: str,
    settings: FaultSettings,
    graph_settings: GraphSettings,
) -> tuple[list[dict[str, Any]], FaultRecord]:
    if fault_type == "delete_critical_edge":
        return _delete_critical_edge(
            features,
            input_sha256=input_sha256,
            analysis_crs=analysis_crs,
            settings=settings,
            graph_settings=graph_settings,
        )
    if fault_type == "shift_endpoint":
        return _shift_endpoint(
            features,
            input_sha256=input_sha256,
            analysis_crs=analysis_crs,
            settings=settings,
        )
    if fault_type == "duplicate_segment":
        return _duplicate_segment(features, input_sha256=input_sha256, settings=settings)
    if fault_type == "flip_oneway":
        return _flip_oneway(features, input_sha256=input_sha256, settings=settings)
    if fault_type == "invalid_road_class":
        return _invalid_road_class(features, input_sha256=input_sha256, settings=settings)
    if fault_type == "remove_key_attribute":
        return _remove_key_attribute(features, input_sha256=input_sha256, settings=settings)
    if fault_type == "displace_geometry":
        return _displace_geometry(
            features,
            input_sha256=input_sha256,
            analysis_crs=analysis_crs,
            settings=settings,
        )
    raise ContractError(f"unsupported fault type: {fault_type}")


def _scenario_id(input_sha256: str, faults: Sequence[FaultRecord]) -> UUID:
    identity = f"{input_sha256}|" + "|".join(str(fault.id) for fault in faults)
    return uuid5(FAULT_NAMESPACE, identity)


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def inject_faults(
    candidate_path: Path,
    out_dir: Path,
    *,
    analysis_crs: str,
    settings: FaultSettings | None = None,
    graph_settings: GraphSettings | None = None,
    fault_types: Sequence[FaultType] = FAULT_CATALOG,
    combinations: Sequence[Sequence[FaultType]] | None = None,
) -> dict[str, Any]:
    """Generate immutable single-fault and bounded combination scenarios."""
    if out_dir.exists():
        raise ReproducibilityError(f"fault output directory already exists: {out_dir}")
    active = settings or FaultSettings()
    active_graph = graph_settings or GraphSettings()
    requested = tuple(fault_types)
    if not requested or len(set(requested)) != len(requested):
        raise ContractError("fault_types must be non-empty and unique")
    unknown = sorted(set(requested) - set(FAULT_CATALOG))
    if unknown:
        raise ContractError(f"unsupported fault types: {', '.join(unknown)}")
    active_combinations = (
        tuple(tuple(item) for item in combinations)
        if combinations is not None
        else (DEFAULT_COMBINATION,)
        if active.include_default_combination
        else ()
    )
    if any(len(item) < 2 or len(item) > 3 for item in active_combinations):
        raise ContractError("fault combinations must contain two or three fault types")

    if not candidate_path.is_file():
        raise ContractError(f"candidate GeoJSON does not exist: {candidate_path}")
    source_file_sha256 = file_sha256(str(candidate_path))
    document = load_feature_collection(candidate_path)
    source_features = cast(list[dict[str, Any]], document["features"])
    if not source_features:
        raise ContractError("fault input candidate must contain at least one feature")
    input_sha256 = canonical_sha256(source_features)
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    partial = out_dir.parent / f".{out_dir.name}.partial"
    if partial.exists():
        shutil.rmtree(partial)
    partial.mkdir()
    try:
        write_feature_collection(partial / "normal.geojson", canonical_features(source_features))
        scenarios: list[dict[str, Any]] = []
        definitions: list[tuple[str, tuple[FaultType, ...]]] = [
            (f"single-{fault_type.replace('_', '-')}", (fault_type,)) for fault_type in requested
        ]
        definitions.extend(
            (
                "combined-" + "-and-".join(item.replace("_", "-") for item in combination),
                combination,
            )
            for combination in active_combinations
        )
        for name, scenario_faults in definitions:
            features = _copy_features(source_features)
            records: list[FaultRecord] = []
            for fault_type in scenario_faults:
                features, record = _apply_fault(
                    features,
                    fault_type,
                    input_sha256=input_sha256,
                    analysis_crs=analysis_crs,
                    settings=active,
                    graph_settings=active_graph,
                )
                records.append(record)
            filename = f"{name}.geojson"
            write_feature_collection(partial / filename, canonical_features(features))
            scenarios.append(
                {
                    "id": str(_scenario_id(input_sha256, records)),
                    "name": name,
                    "path": filename,
                    "kind": "single" if len(records) == 1 else "combination",
                    "feature_count": len(features),
                    "canonical_sha256": canonical_sha256(features),
                    "file_sha256": file_sha256(str(partial / filename)),
                    "faults": [record.as_dict() for record in records],
                }
            )
        normal_path = partial / "normal.geojson"
        manifest = {
            "schema_version": FAULT_INJECTION_SCHEMA_VERSION,
            "engine_version": FAULT_INJECTOR_VERSION,
            "analysis_crs": analysis_crs,
            "settings": active.contract_dict()["settings"],
            "settings_sha256": active.sha256(),
            "source": {
                "name": candidate_path.name,
                "file_sha256": source_file_sha256,
                "canonical_sha256": input_sha256,
                "feature_count": len(source_features),
            },
            "normal": {
                "path": normal_path.name,
                "file_sha256": file_sha256(str(normal_path)),
                "canonical_sha256": canonical_sha256(source_features),
                "feature_count": len(source_features),
            },
            "scenarios": scenarios,
        }
        _write_json(partial / "manifest.json", manifest)
        if file_sha256(str(candidate_path)) != source_file_sha256:
            raise ReproducibilityError("source candidate changed during fault injection")
        partial.rename(out_dir)
        return {
            "out_dir": str(out_dir),
            "scenario_count": len(scenarios),
            "single_fault_type_count": len(requested),
            "combination_count": len(active_combinations),
            "settings_sha256": active.sha256(),
        }
    except Exception:
        shutil.rmtree(partial, ignore_errors=True)
        raise
