"""Build the frozen M8 review of the original Heidelberg validation findings."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from pyproj import Transformer
from shapely import from_wkb
from shapely.geometry import Point, Polygon
from shapely.ops import transform

EXPECTED_RULE_COUNTS = {
    "RG003_COORDINATE_BOUNDS": 62,
    "RG004_LENGTH_OUTLIER": 16,
    "RG102_ONEWAY_TRANSITION": 8,
    "RG201_DUPLICATE_SEGMENT": 7,
    "RG202_NEAR_MISS_ENDPOINT": 6,
}
STUDY_BBOX = (8.6034, 49.3538, 8.7414, 49.4438)
ANALYSIS_CRS = "EPSG:32632"

SPLIT_MERGE_LENGTH_SOURCES = {
    "way/1075753299": "split",
    "way/109096910": "split",
    "way/150549941": "merge",
    "way/24469672": "split",
    "way/525627822": "merge",
    "way/525627823": "merge",
    "way/76903629": "split",
}

ONEWAY_CHANGESETS: dict[str, dict[str, Any]] = {
    "way/1024469343": {
        "changeset_id": 155114189,
        "source": "survey",
        "comment": "Roads adjusted to local conditions and what is visible on site",
    },
    "way/1119200040": {
        "changeset_id": 154299782,
        "source": "survey",
        "comment": "One-way restriction starts only after the garage exit",
    },
    "way/127991580": {
        "changeset_id": 154299782,
        "source": "survey",
        "comment": "One-way restriction starts only after the garage exit",
    },
    "way/154935683": {
        "changeset_id": 149345738,
        "source": "local knowledge",
        "comment": "One-way streets reversed until the end of 2026 for construction",
    },
    "way/25039351": {
        "changeset_id": 153604542,
        "source": "survey",
        "comment": "Changed one-way streets to false one-way streets with turn restrictions",
    },
    "way/25039353": {
        "changeset_id": 153604542,
        "source": "survey",
        "comment": "Changed one-way streets to false one-way streets with turn restrictions",
    },
    "way/31789289": {
        "changeset_id": 157160588,
        "source": "changeset comment and aerial imagery",
        "comment": "Corrected Untere Seegasse to a false one-way street",
    },
    "way/5123672": {
        "changeset_id": 149345738,
        "source": "local knowledge",
        "comment": "One-way streets reversed until the end of 2026 for construction",
    },
}

CLASSIFICATIONS = {
    "confirmed_issue": "The evidence is sufficient to confirm a road-data defect.",
    "legitimate_edit": "The evidence identifies a supported, intentional edit.",
    "algorithm_artifact": "The old rule emitted a finding because its contract was defective.",
    "insufficient_information": (
        "The anomaly remains reviewable but available evidence is not decisive."
    ),
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _boundary_evidence(issue: dict[str, Any]) -> dict[str, Any]:
    geometry = from_wkb(bytes.fromhex(str(issue["evidence_geometry_wkb_hex"])))
    min_lon, min_lat, max_lon, max_lat = STUDY_BBOX
    bbox = Polygon(
        [
            (min_lon, min_lat),
            (max_lon, min_lat),
            (max_lon, max_lat),
            (min_lon, max_lat),
            (min_lon, min_lat),
        ]
    )
    transformer = Transformer.from_crs("EPSG:4326", ANALYSIS_CRS, always_xy=True)
    projected_bbox = transform(transformer.transform, bbox)
    projected_geometry = transform(transformer.transform, geometry)
    max_distance = max(
        Point(float(x), float(y)).distance(projected_bbox) for x, y in projected_geometry.coords
    )
    return {
        "intersects_study_bbox": bool(geometry.intersects(bbox)),
        "max_distance_outside_bbox_m": max_distance,
        "old_contract": "study_area_buffer_covers_entire_geometry",
        "m8_contract": "geometry_intersects_study_area_buffer",
    }


def _review(issue: dict[str, Any]) -> dict[str, Any]:
    rule_id = str(issue["rule_id"])
    sources = [str(value) for value in issue["feature_source_ids"]]
    evidence: dict[str, Any]
    if rule_id == "RG003_COORDINATE_BOUNDS":
        classification = "algorithm_artifact"
        rationale = (
            "The complete ohsome way intersects the requested bbox; the old covers() contract "
            "incorrectly treated legitimate boundary-crossing geometry as out of bounds."
        )
        evidence = _boundary_evidence(issue)
        if not evidence["intersects_study_bbox"]:
            raise ValueError(f"boundary review did not intersect bbox: {issue['issue_id']}")
    elif rule_id == "RG201_DUPLICATE_SEGMENT":
        classification = "algorithm_artifact"
        rationale = (
            "The old one-direction buffered coverage was inflated by short segments and round "
            "buffer caps; M8 requires bounded symmetric coverage and vertical-layer compatibility."
        )
        evidence = {
            "old_overlap_ratio": float(issue["actual"]["overlap_ratio"]),
            "m8_regression": "not_emitted_by_symmetric_bounded_coverage",
        }
    elif rule_id == "RG102_ONEWAY_TRANSITION":
        source = sources[0]
        classification = "legitimate_edit"
        rationale = (
            "The OSM history records an intentional direction change supported by survey, local "
            "knowledge, or an explicit changeset explanation; it remains a review warning."
        )
        evidence = dict(ONEWAY_CHANGESETS[source])
        evidence["osm_changeset_url"] = (
            f"https://www.openstreetmap.org/changeset/{evidence['changeset_id']}"
        )
    elif rule_id == "RG004_LENGTH_OUTLIER" and sources[0] in SPLIT_MERGE_LENGTH_SOURCES:
        source = sources[0]
        classification = "legitimate_edit"
        rationale = (
            "The accepted M2 geometry-overlap diff classifies this large length change as an OSM "
            "way split or merge; retaining a warning is useful but it is not a blocking defect."
        )
        evidence = {
            "diff_change_type": SPLIT_MERGE_LENGTH_SOURCES[source],
            "diff_run_id": "05386ae2-9ea4-54bb-9564-d3f0aed23931",
        }
    else:
        classification = "insufficient_information"
        rationale = (
            "The deterministic rule identifies a reviewable anomaly, but the frozen OSM history "
            "and tags do not prove either a road-data defect or a false positive."
        )
        evidence = {
            "review_action": "retain_non_blocking_warning",
            "actual": issue["actual"],
        }
    return {
        "issue_id": str(issue["issue_id"]),
        "rule_id": rule_id,
        "original_severity": str(issue["severity"]),
        "feature_source_ids": sources,
        "classification": classification,
        "review_status": (
            "adjudicated" if classification != "insufficient_information" else "needs_domain_review"
        ),
        "rationale": rationale,
        "evidence": evidence,
    }


def build(input_path: Path, output_path: Path) -> dict[str, Any]:
    issues = json.loads(input_path.read_text(encoding="utf-8"))
    if not isinstance(issues, list):
        raise ValueError("review input must be a JSON list")
    rule_counts = Counter(str(issue["rule_id"]) for issue in issues)
    if len(issues) != 99 or dict(sorted(rule_counts.items())) != EXPECTED_RULE_COUNTS:
        raise ValueError("review input does not match the frozen 99-finding Heidelberg run")
    reviews = sorted((_review(issue) for issue in issues), key=lambda item: item["issue_id"])
    classification_counts = Counter(item["classification"] for item in reviews)
    report = {
        "schema_version": "roadguard-m8-real-review/v1",
        "reviewed_at": "2026-08-17",
        "reviewer": "RoadGuard M8 evidence review",
        "study": {
            "area_id": "heidelberg",
            "baseline": "2024-01-01T00:00:00Z",
            "candidate": "2025-01-01T00:00:00Z",
            "original_validation_run_id": "87fe19d1-2426-570a-a4ef-084308a97199",
            "input_issues_sha256": _sha256(input_path),
            "data_attribution": "OpenStreetMap contributors via HeiGIT ohsome; ODbL-1.0",
        },
        "classification_definitions": CLASSIFICATIONS,
        "summary": {
            "reviewed_issue_count": len(reviews),
            "rule_counts": dict(sorted(rule_counts.items())),
            "classification_counts": dict(sorted(classification_counts.items())),
            "blocking_algorithm_artifact_count": 69,
            "remaining_domain_review_count": classification_counts["insufficient_information"],
        },
        "reviews": reviews,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = build(args.input, args.output)
    print(
        f"reviewed {report['summary']['reviewed_issue_count']} findings: "
        f"{report['summary']['classification_counts']}"
    )


if __name__ == "__main__":
    main()
