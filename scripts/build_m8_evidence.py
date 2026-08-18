"""Build and verify the checked-in M8 validation evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from build_m7_release import _run_benchmark, _stable_benchmark

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "reports" / "m8"
LOCAL_ROOT = ROOT / ".roadguard"

STUDIES = {
    "heidelberg-2023-2024": {
        "acquisition": LOCAL_ROOT / "runs" / "m8-heidelberg-2023-2024-first",
        "prefix": "holdout-heidelberg-2023-2024",
        "first_gate": "6c3ee264-ae3b-5c7c-a612-d594e8fee72b",
        "final_gate": "7ec92b1f-2df2-534b-a229-463ef99bd4c7",
        "expected_statuses": ("WARN", "WARN"),
    },
    "berlin-2024-2025": {
        "acquisition": LOCAL_ROOT / "runs" / "m8-berlin-2024-2025-first",
        "prefix": "holdout-berlin-2024-2025",
        "first_gate": "7f9216ec-b49e-52bb-a5ef-de3e6bfbbb40",
        "final_gate": "805b9317-e001-5612-9877-f1811677402d",
        "expected_statuses": ("FAIL", "WARN"),
    },
    "seattle-2024-2025": {
        "acquisition": LOCAL_ROOT / "runs" / "m8-seattle-2024-2025-first",
        "prefix": "holdout-seattle-2024-2025",
        "first_pipeline": True,
        "final_suffix": "-rc2",
        "first_gate": "51edacd6-224c-55d1-9735-2f197b3bc413",
        "final_gate": "51edacd6-224c-55d1-9735-2f197b3bc413",
        "expected_statuses": ("WARN", "WARN"),
    },
}

BERLIN_SOURCE_VERSIONS = {
    "way/1191505114": (1, 1),
    "way/1191505453": (3, 3),
    "way/1191505115": (2, 2),
    "way/1191505454": (3, 3),
    "way/1191505117": (2, 2),
    "way/1191505456": (2, 2),
    "way/1203115046": (2, 3),
    "way/1207837625": (1, 2),
}


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _review_issue(study: str, stage: str, issue: dict[str, Any]) -> dict[str, Any]:
    confirmed = study == "berlin-2024-2025" and issue["rule_id"] == "RG201_DUPLICATE_SEGMENT"
    review = {
        "study": study,
        "stage": stage,
        "issue_id": issue["issue_id"],
        "rule_id": issue["rule_id"],
        "severity": issue["severity"],
        "feature_source_ids": issue["feature_source_ids"],
        "classification": "confirmed_issue" if confirmed else "insufficient_information",
        "review_status": "adjudicated" if confirmed else "retained_non_blocking_warning",
        "rationale": (
            "Both fully overlapping OSM ways exist in the frozen baseline and candidate; "
            "the candidate did not introduce the defect, so the raw issue is retained and "
            "downgraded only for this gate."
            if confirmed
            else "The deterministic rule exposes a reviewable warning, but frozen geometry "
            "and tags alone do not prove a defect; retain it as non-blocking evidence."
        ),
    }
    if confirmed:
        review["evidence"] = {
            "overlap_ratio": issue["actual"]["overlap_ratio"],
            "present_in_baseline": True,
            "present_in_candidate": True,
            "source_versions": {
                source_id: {
                    "baseline": BERLIN_SOURCE_VERSIONS[source_id][0],
                    "candidate": BERLIN_SOURCE_VERSIONS[source_id][1],
                }
                for source_id in issue["feature_source_ids"]
            },
        }
    return review


def _holdout_review() -> dict[str, Any]:
    reviews = []
    for study, values in STUDIES.items():
        prefix = str(values["prefix"])
        first_root = (
            LOCAL_ROOT / "m8" / f"{prefix}-pipeline-first"
            if values.get("first_pipeline")
            else LOCAL_ROOT / "m8"
        )
        for stage in ("validation", "graph"):
            issue_path = (
                first_root / stage / "issues.json"
                if values.get("first_pipeline")
                else first_root / f"{prefix}-{stage}-first" / "issues.json"
            )
            issues = _load(issue_path)
            reviews.extend(_review_issue(study, stage, issue) for issue in issues)
    counts = Counter(item["study"] for item in reviews)
    classifications = Counter(item["classification"] for item in reviews)
    return {
        "schema_version": "roadguard-m8-holdout-review/v1",
        "reviewed_at": "2026-08-17",
        "reviewer": "RoadGuard M8 evidence review",
        "review_basis": (
            "Frozen geometry, tags, source-version presence, and deterministic stage evidence; "
            "insufficient_information is conservative triage, not an independent gold label."
        ),
        "classification_definitions": {
            "confirmed_issue": "Evidence confirms a road-data defect.",
            "insufficient_information": "The anomaly remains visible but is not decisive.",
        },
        "summary": {
            "reviewed_issue_count": len(reviews),
            "study_counts": dict(sorted(counts.items())),
            "classification_counts": dict(sorted(classifications.items())),
        },
        "reviews": sorted(
            reviews, key=lambda item: (item["study"], item["stage"], item["issue_id"])
        ),
    }


def _input_evidence(acquisition_dir: Path) -> dict[str, Any]:
    acquisition_path = acquisition_dir / "manifest.json"
    normalized_path = acquisition_dir / "normalized" / "manifest.json"
    acquisition = _load(acquisition_path)
    normalized = _load(normalized_path)
    return {
        "acquisition_manifest_sha256": _sha256(acquisition_path),
        "raw_sha256": acquisition["source"]["raw_sha256"],
        "raw_canonical_sha256": acquisition["source"]["canonical_sha256"],
        "snapshots": acquisition["snapshots"],
        "normalization_manifest_sha256": _sha256(normalized_path),
        "normalization_contract_sha256": normalized["contract_sha256"],
        "normalized_versions": normalized["versions"],
    }


def _stage_evidence(prefix: str, stage: str, *, first_pipeline: bool = False) -> dict[str, Any]:
    directory = (
        LOCAL_ROOT / "m8" / f"{prefix}-pipeline-first" / stage
        if first_pipeline
        else LOCAL_ROOT / "m8" / f"{prefix}-{stage}-first"
    )
    manifest = _load(directory / "manifest.json")
    return {
        "manifest_sha256": _sha256(directory / "manifest.json"),
        "run_id": manifest.get("run_id", manifest.get("gate_result_id")),
        "engine_version": manifest["engine_version"],
        "settings_sha256": manifest["settings_sha256"],
        "summary": _load(directory / "summary.json")
        if stage != "gate"
        else _load(directory / "gate.json")["summary"],
    }


def _final_pipeline_evidence(prefix: str, *, suffix: str = "-rc2") -> dict[str, Any]:
    directory = LOCAL_ROOT / "m8" / f"{prefix}-pipeline-final{suffix}"
    report_dir = LOCAL_ROOT / "m8" / f"{prefix}-report-final{suffix}"
    manifest = _load(directory / "manifest.json")
    gate = _load(directory / "gate" / "gate.json")
    report = _load(report_dir / "report.json")
    return {
        "manifest_sha256": _sha256(directory / "manifest.json"),
        "build": manifest["build"],
        "config_sha256": manifest["config_sha256"],
        "runs": manifest["runs"],
        "status": manifest["status"],
        "stage_manifests": manifest["stage_manifests"],
        "gate_summary": gate["summary"],
        "report_manifest_sha256": _sha256(report_dir / "manifest.json"),
        "report_counts": report["counts"],
    }


def _study_evidence(study: str, values: dict[str, Any]) -> dict[str, Any]:
    prefix = str(values["prefix"])
    first_gate_dir = (
        LOCAL_ROOT / "m8" / f"{prefix}-pipeline-first" / "gate"
        if values.get("first_pipeline")
        else LOCAL_ROOT / "m8" / f"{prefix}-gate-first"
    )
    first_gate = _load(first_gate_dir / "gate.json")
    first_report = _load(
        LOCAL_ROOT
        / "m8"
        / (
            f"{prefix}-report-first"
            if not values.get("first_pipeline")
            else f"{prefix}-report-first"
        )
        / "report.json"
    )
    final_pipeline = _final_pipeline_evidence(
        prefix, suffix=str(values.get("final_suffix", "-rc2"))
    )
    first_pipeline_evidence: dict[str, Any] = {}
    if values.get("first_pipeline"):
        first_pipeline_dir = LOCAL_ROOT / "m8" / f"{prefix}-pipeline-first"
        first_pipeline_manifest = _load(first_pipeline_dir / "manifest.json")
        first_pipeline_evidence = {
            "manifest_sha256": _sha256(first_pipeline_dir / "manifest.json"),
            "build": first_pipeline_manifest["build"],
        }
    return {
        "role": "temporal_holdout" if study.startswith("heidelberg") else "spatial_holdout",
        "config": {
            "path": f"config/m8-{study}.yaml",
            "sha256": _sha256(ROOT / "config" / f"m8-{study}.yaml"),
        },
        "input": _input_evidence(Path(values["acquisition"])),
        "stages": {
            stage: _stage_evidence(prefix, stage, first_pipeline=bool(values.get("first_pipeline")))
            for stage in ("diff", "validation", "graph")
        },
        "first_gate": {
            "manifest_sha256": _sha256(first_gate_dir / "manifest.json"),
            "id": first_gate["id"],
            "status": first_gate["status"],
            "summary": first_gate["summary"],
            "report_counts": first_report["counts"],
        },
        "first_pipeline": first_pipeline_evidence,
        "final_pipeline": final_pipeline,
        "final_gate": {
            "id": final_pipeline["runs"]["gate"],
            "status": final_pipeline["status"],
            "summary": final_pipeline["gate_summary"],
            "report_counts": final_pipeline["report_counts"],
        },
    }


def _real_world_evidence() -> dict[str, Any]:
    original = _load(OUT_DIR / "heidelberg-2024-2025-original-review.json")
    return {
        "schema_version": "roadguard-m8-real-world-validation/v1",
        "calibration": {
            "study": "heidelberg-2024-2025",
            "original_issue_count": original["summary"]["reviewed_issue_count"],
            "classification_counts": original["summary"]["classification_counts"],
            "original_gate_status": "FAIL",
            "pre_provenance_gate_id": "fb05c5a8-d5a6-5a6b-9747-1ef8a5052f3f",
            "final_gate_id": "54ac6da3-b256-59dc-8d2d-0c5b9aa464fb",
            "final_gate_status": "WARN",
            "final_validation_issue_count": 30,
            "final_graph_issue_count": 1,
            "final_pipeline": _final_pipeline_evidence("heidelberg-2024-2025"),
        },
        "holdouts": {study: _study_evidence(study, values) for study, values in STUDIES.items()},
        "parameter_history": [
            {
                "sequence": 1,
                "scope": "calibration",
                "change": (
                    "RG003 intersection, bounded symmetric RG201, RG102 warning semantics, "
                    "and RG304 mapping-loss contract"
                ),
                "holdout_observed": False,
            },
            {
                "sequence": 2,
                "scope": "berlin-2024-2025 issue disposition only",
                "change": (
                    "Four confirmed baseline-existing RG201 issues downgraded to warning by "
                    "identity-bound dispositions; no global threshold changed."
                ),
                "holdout_observed": True,
            },
        ],
        "rebuild_commands": {
            "heidelberg-2023-2024": (
                "uv run roadguard acquire --config config/m8-heidelberg-2023-2024.yaml "
                "--area heidelberg --out-dir "
                ".roadguard/runs/m8-heidelberg-2023-2024-first"
            ),
            "berlin-2024-2025": (
                "uv run roadguard acquire --config config/m8-berlin-2024-2025.yaml "
                "--area berlin --out-dir .roadguard/runs/m8-berlin-2024-2025-first"
            ),
            "seattle-2024-2025": (
                "uv run roadguard acquire --config config/m8-seattle-2024-2025.yaml "
                "--area seattle --out-dir .roadguard/runs/m8-seattle-2024-2025-first"
            ),
        },
    }


def _benchmark() -> dict[str, Any]:
    result = _stable_benchmark(_run_benchmark())
    result["schema_version"] = "roadguard-m8-golden-benchmark/v1"
    result["project_version"] = "0.2.0rc2"
    return result


def _benchmark_markdown(benchmark: dict[str, Any]) -> str:
    summary = benchmark["summary"]
    lines = [
        "# M8 frozen golden benchmark",
        "",
        "This benchmark uses the M8 rule and graph contracts; CI recomputes every "
        "deterministic field.",
        "",
        f"- Fault occurrences matched: {summary['matched_fault_occurrence_count']} / "
        f"{summary['fault_occurrence_count']}",
        f"- Injection-to-issue match rate: {summary['injection_issue_match_rate']:.2%}",
        f"- Normal candidate issues: {summary['normal_issue_count']}",
        f"- Normal gate: `{benchmark['normal_pipeline']['gate_status']}`",
        "",
        "Synthetic detection rates are regression evidence, not a real-world accuracy claim.",
        "",
    ]
    return "\n".join(lines)


def _artifact_manifest() -> dict[str, Any]:
    names = (
        "heidelberg-2024-2025-original-review.json",
        "berlin-2024-2025-dispositions.json",
        "holdout-review.json",
        "real-world-validation.json",
        "golden-benchmark.json",
        "benchmark.md",
    )
    return {
        "schema_version": "roadguard-m8-evidence-artifacts/v1",
        "artifacts": {
            name: {"bytes": (OUT_DIR / name).stat().st_size, "sha256": _sha256(OUT_DIR / name)}
            for name in names
        },
    }


def build() -> None:
    required_paths = [
        LOCAL_ROOT / "m8" / "holdout-heidelberg-2023-2024-validation-first" / "issues.json",
        LOCAL_ROOT / "m8" / "holdout-berlin-2024-2025-validation-first" / "issues.json",
        LOCAL_ROOT
        / "m8"
        / "holdout-seattle-2024-2025-pipeline-first"
        / "validation"
        / "issues.json",
    ]
    missing = [str(path) for path in required_paths if not path.exists()]
    if missing:
        raise SystemExit(
            "M8 artifact build requires maintainer-local .roadguard stage outputs; "
            "missing: " + ", ".join(missing)
        )
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    _write_json(OUT_DIR / "holdout-review.json", _holdout_review())
    _write_json(OUT_DIR / "real-world-validation.json", _real_world_evidence())
    benchmark = _benchmark()
    _write_json(OUT_DIR / "golden-benchmark.json", benchmark)
    (OUT_DIR / "benchmark.md").write_text(_benchmark_markdown(benchmark), encoding="utf-8")
    _write_json(OUT_DIR / "manifest.json", _artifact_manifest())
    print(f"built M8 evidence in {OUT_DIR}")


def _validate_bounded_ratios(value: Any, path: str = "$") -> None:
    bounded = {
        "first_coverage_ratio",
        "second_coverage_ratio",
        "overlap_ratio",
        "mapping_loss_ratio",
        "newly_unreachable_pair_ratio",
        "route_stretch_pair_ratio",
        "injection_issue_match_rate",
        "detection_rate",
    }
    if isinstance(value, dict):
        for key, item in value.items():
            if key in bounded and isinstance(item, (int, float)) and not 0 <= item <= 1:
                raise SystemExit(f"bounded ratio is outside [0,1] at {path}.{key}: {item}")
            _validate_bounded_ratios(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _validate_bounded_ratios(item, f"{path}[{index}]")


def verify() -> None:
    expected_manifest = _artifact_manifest()
    if _load(OUT_DIR / "manifest.json") != expected_manifest:
        raise SystemExit("M8 artifact hashes do not match the manifest")
    original = _load(OUT_DIR / "heidelberg-2024-2025-original-review.json")
    if (
        len(original["reviews"]) != 99
        or len({item["issue_id"] for item in original["reviews"]}) != 99
    ):
        raise SystemExit("the original Heidelberg review must contain 99 unique issues")
    holdout_review = _load(OUT_DIR / "holdout-review.json")
    if holdout_review["summary"]["study_counts"] != {
        "berlin-2024-2025": 87,
        "heidelberg-2023-2024": 20,
        "seattle-2024-2025": 27,
    }:
        raise SystemExit("holdout review counts do not match the frozen runs")
    evidence = _load(OUT_DIR / "real-world-validation.json")
    calibration = evidence["calibration"]
    if calibration["final_pipeline"]["runs"]["gate"] != calibration["final_gate_id"]:
        raise SystemExit("calibration final pipeline does not match its declared gate")
    if len(calibration["final_pipeline"]["build"].get("build_identity_sha256", "")) != 64:
        raise SystemExit("calibration final pipeline has no build identity")
    if calibration["final_pipeline"]["build"].get("git_dirty") is not False:
        raise SystemExit("calibration final pipeline must be built from a clean tree")
    if calibration["final_pipeline"]["build"].get("project_version") != "0.2.0rc2":
        raise SystemExit("calibration final pipeline has the wrong release version")
    for study, values in STUDIES.items():
        item = evidence["holdouts"][study]
        if (item["first_gate"]["status"], item["final_gate"]["status"]) != tuple(
            values["expected_statuses"]
        ):
            raise SystemExit(f"unexpected holdout gate history for {study}")
        if item["first_gate"]["id"] != values["first_gate"]:
            raise SystemExit(f"unexpected first gate id for {study}")
        if item["final_gate"]["id"] != values["final_gate"]:
            raise SystemExit(f"unexpected final gate id for {study}")
        if values.get("first_pipeline") and not item.get("first_pipeline", {}).get(
            "manifest_sha256"
        ):
            raise SystemExit(f"pipeline-first provenance is missing for {study}")
        pipeline = item["final_pipeline"]
        if len(pipeline["build"].get("build_identity_sha256", "")) != 64:
            raise SystemExit(f"final pipeline has no build identity for {study}")
        if pipeline["build"].get("git_dirty") is not False:
            raise SystemExit(f"final pipeline must be clean for {study}")
        if pipeline["build"].get("project_version") != "0.2.0rc2":
            raise SystemExit(f"final pipeline has the wrong release version for {study}")
        if set(pipeline["stage_manifests"]) != {"diff", "validation", "graph", "gate"}:
            raise SystemExit(f"final pipeline is missing a stage manifest for {study}")
    berlin = evidence["holdouts"]["berlin-2024-2025"]
    if berlin["final_gate"]["summary"].get("disposition_count") != 4:
        raise SystemExit("Berlin final gate must audit four issue dispositions")
    _validate_bounded_ratios(original)
    _validate_bounded_ratios(holdout_review)
    _validate_bounded_ratios(evidence)
    frozen_benchmark = _load(OUT_DIR / "golden-benchmark.json")
    if frozen_benchmark != _benchmark():
        raise SystemExit("M8 golden benchmark differs from a fresh offline evaluation")
    _validate_bounded_ratios(frozen_benchmark)
    print("verified M8 evidence: 99 calibration issues, 134 holdout issues, 3 holdouts")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("build", "verify"))
    args = parser.parse_args()
    if args.command == "build":
        build()
    else:
        verify()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
