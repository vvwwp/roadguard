"""M0 probe, acquisition, materialization and manifest generation."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from roadguard.build import build_identity
from roadguard.canonical import canonical_features, canonical_sha256, file_sha256
from roadguard.config import M0Config
from roadguard.errors import ContractError, ReproducibilityError
from roadguard.geojson import write_feature_collection
from roadguard.materialize import materialize
from roadguard.source import OhsomeClient, aggregate_value


def utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _iso(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _probe_area(config: M0Config, client: OhsomeClient, area_id: str) -> dict[str, Any]:
    area = config.area(area_id)
    timestamp_query = f"{_iso(config.snapshots.baseline)},{_iso(config.snapshots.candidate)}"
    counts = client.aggregate("count", area, timestamp_query)
    lengths = client.aggregate("length", area, timestamp_query)
    contributions = client.contributions(area)
    count_values = [aggregate_value(counts, index) for index in range(2)]
    length_values = [aggregate_value(lengths, index) for index in range(2)]
    contribution_values = [aggregate_value(contributions)]
    return {
        "area_id": area.id,
        "name": area.name,
        "bbox": list(area.bbox),
        "counts": {
            _iso(config.snapshots.baseline): count_values[0],
            _iso(config.snapshots.candidate): count_values[1],
        },
        "length_m": {
            _iso(config.snapshots.baseline): length_values[0],
            _iso(config.snapshots.candidate): length_values[1],
        },
        "contributions": {
            "interval": f"{_iso(config.snapshots.baseline)}/{_iso(config.snapshots.candidate)}",
            "count": contribution_values[0],
        },
        "responses": {
            "count_api_version": counts.get("apiVersion"),
            "length_api_version": lengths.get("apiVersion"),
            "contributions_api_version": contributions.get("apiVersion"),
        },
    }


def probe_data(config: M0Config, output: Path) -> dict[str, Any]:
    """Run the three-area read-only feasibility probe and write JSON."""
    started_at = utc_now()
    with OhsomeClient(config) as client:
        metadata = client.metadata()
        areas = [_probe_area(config, client, area.id) for area in config.areas]
    report = {
        "schema_version": "m0-probe/v1",
        "generated_at": started_at,
        "source": {
            "base_url": config.source.base_url,
            "history_endpoint": config.source.history_endpoint,
            "road_filter": config.road_filter,
            "snapshot_times": {
                "baseline": _iso(config.snapshots.baseline),
                "candidate": _iso(config.snapshots.candidate),
            },
        },
        "source_metadata": metadata,
        "areas": areas,
        "license": config.license.model_dump(mode="json"),
        "selected_area": "heidelberg",
        "known_limitations": [
            "The ohsome /elements/geometry endpoint returned HTTP 403 during M0 probing.",
            "FullHistory is the selected immutable source for M0 and is not silently replaced.",
        ],
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def acquire(config: M0Config, area_id: str, out_dir: Path) -> dict[str, Any]:
    """Fetch, validate, hash and materialize one immutable M0 history run."""
    if out_dir.exists():
        raise ReproducibilityError(f"output directory already exists: {out_dir}")
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    partial = out_dir.parent / f".{out_dir.name}.partial"
    if partial.exists():
        shutil.rmtree(partial)
    partial.mkdir(parents=True)
    try:
        area = config.area(area_id)
        with OhsomeClient(config) as client:
            metadata = client.metadata()
            raw_payload, document = client.full_history(area)
        features = document.get("features")
        if not isinstance(features, list):
            raise ContractError("FullHistory response has no features list")
        raw_path = partial / "raw" / "ohsome-full-history.geojson"
        raw_path.parent.mkdir(parents=True)
        raw_path.write_bytes(raw_payload)

        baseline_features = materialize(features, config.snapshots.baseline)
        candidate_features = materialize(features, config.snapshots.candidate)
        if len(baseline_features) < 1000 or len(candidate_features) < 1000:
            raise ReproducibilityError(
                "selected area has fewer than 1000 materialized road features"
            )

        snapshots_dir = partial / "snapshots"
        snapshots_dir.mkdir()
        common_metadata = {
            "attribution": document.get("attribution", config.license.attribution_text),
            "apiVersion": document.get("apiVersion"),
        }
        baseline_path = snapshots_dir / "baseline.geojson"
        candidate_path = snapshots_dir / "candidate.geojson"
        write_feature_collection(
            baseline_path,
            canonical_features(baseline_features),
            **common_metadata,
        )
        write_feature_collection(
            candidate_path,
            canonical_features(candidate_features),
            **common_metadata,
        )

        raw_sha = file_sha256(str(raw_path))
        canonical_sha = canonical_sha256(features)
        manifest: dict[str, Any] = {
            "schema_version": "m0-acquisition/v1",
            "build": build_identity(),
            "run_id": out_dir.name,
            "generated_at": utc_now(),
            "area": {
                "id": area.id,
                "name": area.name,
                "bbox": list(area.bbox),
                "coordinate_reference_system": config.coordinate_reference_system,
                "analysis_crs": area.analysis_crs,
            },
            "source": {
                "base_url": config.source.base_url,
                "endpoint": config.source.history_endpoint,
                "request": {
                    "time": (
                        f"{_iso(config.snapshots.baseline)},"
                        f"{_iso(config.snapshots.history_query_end)}"
                    ),
                    "bboxes": ",".join(str(value) for value in area.bbox),
                    "filter": config.road_filter,
                    "properties": config.source.properties,
                    "clipGeometry": config.source.clip_geometry,
                },
                "api_version": document.get("apiVersion"),
                "metadata": metadata,
                "raw_file": "raw/ohsome-full-history.geojson",
                "raw_bytes": raw_path.stat().st_size,
                "raw_sha256": raw_sha,
                "canonical_sha256": canonical_sha,
            },
            "snapshots": {
                "baseline": {
                    "timestamp": _iso(config.snapshots.baseline),
                    "path": "snapshots/baseline.geojson",
                    "feature_count": len(baseline_features),
                    "file_sha256": file_sha256(str(baseline_path)),
                    "canonical_sha256": canonical_sha256(baseline_features),
                },
                "candidate": {
                    "timestamp": _iso(config.snapshots.candidate),
                    "path": "snapshots/candidate.geojson",
                    "feature_count": len(candidate_features),
                    "file_sha256": file_sha256(str(candidate_path)),
                    "canonical_sha256": canonical_sha256(candidate_features),
                },
            },
            "license": config.license.model_dump(mode="json"),
            "materializer": {
                "validity_rule": "validFrom <= timestamp < validTo",
                "history_query_end": _iso(config.snapshots.history_query_end),
            },
        }
        (partial / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        partial.rename(out_dir)
        return manifest
    except Exception:
        shutil.rmtree(partial, ignore_errors=True)
        raise
