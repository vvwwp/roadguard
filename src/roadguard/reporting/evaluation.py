"""Offline M5 fault-detection evaluation and performance reporting."""

from __future__ import annotations

import csv
import json
import shutil
import time
import tracemalloc
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO, cast

from sqlalchemy import text

from roadguard.canonical import canonical_sha256, file_sha256
from roadguard.diff import DiffSettings, compute_diff
from roadguard.errors import ContractError, ReproducibilityError, StorageError
from roadguard.gate import GateFinding, GateSettings, evaluate_gate
from roadguard.geojson import load_feature_collection
from roadguard.graph import GraphSettings, analyze_graph_versions
from roadguard.normalization import NormalizedFeature, normalize_features
from roadguard.storage import create_db_engine
from roadguard.validation import ValidationSettings, validate_features

EVALUATION_VERSION = "m5-fault-evaluation/v1"
EVALUATION_SCHEMA_VERSION = "m5-fault-evaluation-report/v1"


@dataclass(frozen=True)
class _PipelineResult:
    gate_status: str
    rule_counts: dict[str, int]
    issues: tuple[dict[str, Any], ...]
    timings_seconds: dict[str, float]
    diff_summary: dict[str, Any]
    validation_summary: dict[str, Any]
    graph_summary: dict[str, Any]


def _timed(function: Any) -> tuple[Any, float]:
    start = time.perf_counter()
    result = function()
    return result, time.perf_counter() - start


def _gate_findings(issues: Sequence[Mapping[str, Any]]) -> tuple[GateFinding, ...]:
    counts: Counter[tuple[str, str, str]] = Counter(
        (str(issue["stage"]), str(issue["rule_id"]), str(issue["severity"])) for issue in issues
    )
    return tuple(
        GateFinding(
            stage=cast(Any, stage),
            rule_id=rule_id,
            severity=cast(Any, severity),
            count=count,
        )
        for (stage, rule_id, severity), count in sorted(counts.items())
    )


def _run_pipeline(
    baseline: list[NormalizedFeature],
    candidate: list[NormalizedFeature],
    *,
    analysis_crs: str,
    study_bbox: Sequence[float],
    identity: str,
    diff_settings: DiffSettings,
    validation_settings: ValidationSettings,
    graph_settings: GraphSettings,
    gate_settings: GateSettings,
) -> _PipelineResult:
    diff, diff_seconds = _timed(
        lambda: compute_diff(
            baseline,
            candidate,
            analysis_crs=analysis_crs,
            settings=diff_settings,
            identity=identity,
        )
    )
    validation, validation_seconds = _timed(
        lambda: validate_features(
            baseline,
            candidate,
            analysis_crs=analysis_crs,
            settings=validation_settings,
            study_bbox=study_bbox,
        )
    )
    graph, graph_seconds = _timed(
        lambda: analyze_graph_versions(
            baseline,
            candidate,
            analysis_crs=analysis_crs,
            settings=graph_settings,
            identity=identity,
        )
    )
    issues = tuple(
        [
            {
                "stage": "validation",
                "rule_id": issue.rule_id,
                "severity": issue.severity,
                "feature_source_ids": list(issue.feature_source_ids),
                "issue_id": str(issue.id),
            }
            for issue in validation.issues
        ]
        + [
            {
                "stage": "graph",
                "rule_id": issue.rule_id,
                "severity": issue.severity,
                "feature_source_ids": list(issue.feature_source_ids),
                "issue_id": str(issue.id),
            }
            for issue in graph.issues
        ]
    )
    gate, gate_seconds = _timed(lambda: evaluate_gate(_gate_findings(issues), gate_settings))
    rule_counts = dict(sorted(Counter(str(issue["rule_id"]) for issue in issues).items()))
    timings = {
        "diff": diff_seconds,
        "validation": validation_seconds,
        "graph": graph_seconds,
        "gate": gate_seconds,
    }
    timings["full_pipeline"] = sum(timings.values())
    return _PipelineResult(
        gate_status=gate.status,
        rule_counts=rule_counts,
        issues=issues,
        timings_seconds=timings,
        diff_summary=diff.summary,
        validation_summary=validation.summary,
        graph_summary=graph.summary,
    )


def _load_and_normalize(
    path: Path, *, source_crs: str, analysis_crs: str
) -> tuple[dict[str, Any], list[NormalizedFeature], float]:
    document = load_feature_collection(path)
    features = cast(list[dict[str, Any]], document["features"])
    normalized, seconds = _timed(
        lambda: normalize_features(features, source_crs=source_crs, analysis_crs=analysis_crs)
    )
    return document, normalized, seconds


def _match_fault(fault: Mapping[str, Any], issues: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    expected = {str(item) for item in fault.get("expected_rule_ids", [])}
    affected = {
        str(item)
        for key in ("target_source_ids", "generated_source_ids")
        for item in fault.get(key, [])
    }
    matching_issue_ids: list[str] = []
    matched_rules: set[str] = set()
    for issue in issues:
        rule_id = str(issue["rule_id"])
        issue_sources = {str(item) for item in issue.get("feature_source_ids", [])}
        if rule_id in expected and affected & issue_sources:
            matching_issue_ids.append(str(issue["issue_id"]))
            matched_rules.add(rule_id)
    return {
        **dict(fault),
        "detected": bool(matching_issue_ids),
        "matched_rule_ids": sorted(matched_rules),
        "matching_issue_ids": sorted(matching_issue_ids),
    }


def _load_review(path: Path | None, issue_count: int) -> dict[str, Any]:
    if path is None:
        return {
            "status": "not_required_no_findings" if issue_count == 0 else "not_performed",
            "reviewed_issue_count": 0,
            "confirmed_false_positive_count": 0,
            "notes": (
                "The frozen normal version produced no candidate issues."
                if issue_count == 0
                else "No manual review summary was supplied."
            ),
        }
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContractError(f"cannot read manual review summary {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ContractError("manual review summary must be a JSON object")
    required = {"status", "reviewed_issue_count", "confirmed_false_positive_count", "notes"}
    missing = sorted(required - set(value))
    if missing:
        raise ContractError(f"manual review summary is missing: {', '.join(missing)}")
    reviewed = int(value["reviewed_issue_count"])
    false_positives = int(value["confirmed_false_positive_count"])
    if reviewed < 0 or reviewed > issue_count or false_positives < 0 or false_positives > reviewed:
        raise ContractError("manual review counts are inconsistent with normal-version findings")
    return {
        "status": str(value["status"]),
        "reviewed_issue_count": reviewed,
        "confirmed_false_positive_count": false_positives,
        "notes": str(value["notes"]),
    }


def _database_size(database_url: str | None) -> dict[str, Any]:
    if database_url is None:
        return {
            "status": "not_measured",
            "bytes": None,
            "reason": "offline evaluation did not receive a database URL",
        }
    engine = create_db_engine(database_url)
    try:
        with engine.connect() as connection:
            size = int(
                connection.execute(text("SELECT pg_database_size(current_database())")).scalar_one()
            )
        return {"status": "measured", "bytes": size, "reason": None}
    except Exception as exc:
        raise StorageError("could not measure the configured PostgreSQL database size") from exc
    finally:
        engine.dispose()


def _aggregate(
    scenario_results: Sequence[Mapping[str, Any]], normal: _PipelineResult
) -> dict[str, Any]:
    fault_results = [
        fault
        for scenario in scenario_results
        for fault in cast(list[dict[str, Any]], scenario["fault_results"])
    ]
    detected_count = sum(bool(fault["detected"]) for fault in fault_results)
    by_type: dict[str, dict[str, Any]] = {}
    for fault_type in sorted({str(fault["fault_type"]) for fault in fault_results}):
        values = [fault for fault in fault_results if fault["fault_type"] == fault_type]
        detected = sum(bool(fault["detected"]) for fault in values)
        by_type[fault_type] = {
            "injected_count": len(values),
            "detected_count": detected,
            "detection_rate": detected / len(values),
        }
    rule_expected: Counter[str] = Counter()
    rule_detected: Counter[str] = Counter()
    for fault in fault_results:
        for rule_id in fault["expected_rule_ids"]:
            rule_expected[str(rule_id)] += 1
        for rule_id in fault["matched_rule_ids"]:
            rule_detected[str(rule_id)] += 1
    by_rule = {
        rule_id: {
            "expected_count": count,
            "detected_count": rule_detected[rule_id],
            "detection_rate": rule_detected[rule_id] / count,
        }
        for rule_id, count in sorted(rule_expected.items())
    }
    unmatched = [
        {"fault_id": fault["id"], "fault_type": fault["fault_type"]}
        for fault in fault_results
        if not fault["detected"]
    ]
    return {
        "scenario_count": len(scenario_results),
        "fault_occurrence_count": len(fault_results),
        "matched_fault_occurrence_count": detected_count,
        "injection_issue_match_rate": (
            detected_count / len(fault_results) if fault_results else 0.0
        ),
        "by_fault_type": by_type,
        "by_expected_rule": by_rule,
        "unmatched_faults": unmatched,
        "normal_issue_count": len(normal.issues),
        "normal_rule_counts": normal.rule_counts,
        "claim_scope": (
            "Synthetic faults test known degradations; these rates are not precision/recall "
            "estimates for all real road-data errors."
        ),
        "detection_limits": [
            "A match requires the declared expected rule and overlap with a target source ID.",
            "Undeclared fault types and real-world edit intent are outside this evaluation.",
            "A diff-only change is not an M3/M4 issue unless a rule emits evidence.",
        ],
    }


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _write_csv(path: Path, scenarios: Sequence[Mapping[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            cast(TextIO, handle),
            fieldnames=[
                "scenario",
                "gate_status",
                "fault_id",
                "fault_type",
                "target_source_ids",
                "expected_rule_ids",
                "matched_rule_ids",
                "detected",
            ],
        )
        writer.writeheader()
        for scenario in scenarios:
            for fault in scenario["fault_results"]:
                writer.writerow(
                    {
                        "scenario": scenario["name"],
                        "gate_status": scenario["gate_status"],
                        "fault_id": fault["id"],
                        "fault_type": fault["fault_type"],
                        "target_source_ids": ";".join(fault["target_source_ids"]),
                        "expected_rule_ids": ";".join(fault["expected_rule_ids"]),
                        "matched_rule_ids": ";".join(fault["matched_rule_ids"]),
                        "detected": str(bool(fault["detected"])).lower(),
                    }
                )


def _write_markdown(path: Path, report: Mapping[str, Any]) -> None:
    summary = cast(dict[str, Any], report["summary"])
    review = cast(dict[str, Any], report["false_positive_review"])
    performance = cast(dict[str, Any], report["performance"])
    data_volume = cast(dict[str, Any], performance["data_volume"])
    database_size = cast(dict[str, Any], performance["database_size"])
    lines = [
        "# M5 fault evaluation",
        "",
        f"- Scenarios: {summary['scenario_count']}",
        "- Fault occurrences matched: "
        f"{summary['matched_fault_occurrence_count']} / {summary['fault_occurrence_count']}",
        f"- Injection-to-issue match rate: {summary['injection_issue_match_rate']:.2%}",
        f"- Frozen normal-version issues: {summary['normal_issue_count']}",
        "",
        "## Detection by fault type",
        "",
        "| Fault type | Injected | Detected | Rate |",
        "|---|---:|---:|---:|",
    ]
    for fault_type, values in summary["by_fault_type"].items():
        lines.append(
            f"| `{fault_type}` | {values['injected_count']} | "
            f"{values['detected_count']} | {values['detection_rate']:.2%} |"
        )
    lines.extend(
        [
            "",
            "## Detection by expected rule",
            "",
            "| Rule | Expected | Detected | Rate |",
            "|---|---:|---:|---:|",
        ]
    )
    for rule_id, values in summary["by_expected_rule"].items():
        lines.append(
            f"| `{rule_id}` | {values['expected_count']} | "
            f"{values['detected_count']} | {values['detection_rate']:.2%} |"
        )
    lines.extend(
        [
            "",
            "## False-positive review",
            "",
            f"Status: `{review['status']}`. Reviewed {review['reviewed_issue_count']} of "
            f"{review['candidate_issue_count']} candidate issues; "
            f"{review['confirmed_false_positive_count']} were confirmed false positives.",
            "",
            str(review["notes"]),
            "",
            "## Performance",
            "",
            "| Stage | Total seconds |",
            "|---|---:|",
        ]
    )
    for stage, seconds in performance["stage_totals_seconds"].items():
        lines.append(f"| `{stage}` | {seconds:.6f} |")
    lines.extend(
        [
            "",
            f"- Python allocation peak: {performance['python_tracemalloc_peak_bytes']} bytes",
            f"- Baseline / normal features: {data_volume['baseline_feature_count']} / "
            f"{data_volume['normal_feature_count']}",
            f"- Scenario input volume: {data_volume['scenario_input_bytes']} bytes",
            (
                f"- PostgreSQL database size: {database_size['bytes']} bytes"
                if database_size["status"] == "measured"
                else f"- PostgreSQL database size: `{database_size['status']}`"
            ),
            "",
            "## Scope",
            "",
            str(summary["claim_scope"]),
            "",
            "Known limits:",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in summary["detection_limits"])
    if summary["unmatched_faults"]:
        lines.extend(["", "Unmatched injected faults are listed in `summary.json`."])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def benchmark_faults(
    baseline_path: Path,
    injection_dir: Path,
    out_dir: Path,
    *,
    source_crs: str,
    analysis_crs: str,
    study_bbox: Sequence[float],
    diff_settings: DiffSettings | None = None,
    validation_settings: ValidationSettings | None = None,
    graph_settings: GraphSettings | None = None,
    gate_settings: GateSettings | None = None,
    manual_review_path: Path | None = None,
    database_url: str | None = None,
) -> dict[str, Any]:
    """Evaluate generated faults with M2-M4 engines and write M5 reports."""
    if out_dir.exists():
        raise ReproducibilityError(f"benchmark output directory already exists: {out_dir}")
    if not baseline_path.is_file():
        raise ContractError(f"baseline GeoJSON does not exist: {baseline_path}")
    try:
        manifest = json.loads((injection_dir / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContractError(f"cannot read fault manifest in {injection_dir}: {exc}") from exc
    if manifest.get("schema_version") != "m5-fault-injection/v1":
        raise ContractError("unsupported fault-injection manifest schema")
    normal_meta = manifest.get("normal")
    scenarios_meta = manifest.get("scenarios")
    if not isinstance(normal_meta, dict) or not isinstance(scenarios_meta, list):
        raise ContractError("fault manifest is missing normal or scenario records")
    normal_path = injection_dir / str(normal_meta["path"])
    if file_sha256(str(normal_path)) != normal_meta.get("file_sha256"):
        raise ReproducibilityError("normal candidate file hash does not match fault manifest")

    active_diff = diff_settings or DiffSettings()
    active_validation = validation_settings or ValidationSettings()
    active_graph = graph_settings or GraphSettings()
    active_gate = gate_settings or GateSettings()
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    partial = out_dir.parent / f".{out_dir.name}.partial"
    if partial.exists():
        shutil.rmtree(partial)
    partial.mkdir()
    tracemalloc.start()
    started = time.perf_counter()
    try:
        baseline_document, baseline, baseline_normalization = _load_and_normalize(
            baseline_path, source_crs=source_crs, analysis_crs=analysis_crs
        )
        normal_document, normal_features, normal_normalization = _load_and_normalize(
            normal_path, source_crs=source_crs, analysis_crs=analysis_crs
        )
        if canonical_sha256(normal_document["features"]) != normal_meta.get("canonical_sha256"):
            raise ReproducibilityError("normal candidate canonical hash does not match manifest")
        normal_result = _run_pipeline(
            baseline,
            normal_features,
            analysis_crs=analysis_crs,
            study_bbox=study_bbox,
            identity="m5-normal",
            diff_settings=active_diff,
            validation_settings=active_validation,
            graph_settings=active_graph,
            gate_settings=active_gate,
        )
        review = _load_review(manual_review_path, len(normal_result.issues))
        scenario_results: list[dict[str, Any]] = []
        stage_totals: defaultdict[str, float] = defaultdict(float)
        stage_totals["normalization"] += baseline_normalization + normal_normalization
        normal_timings = {
            "normalization": normal_normalization,
            **normal_result.timings_seconds,
        }
        normal_timings["full_pipeline"] = baseline_normalization + normal_timings["full_pipeline"]
        stage_totals["full_pipeline"] += normal_timings["full_pipeline"]
        for stage, seconds in normal_result.timings_seconds.items():
            if stage == "full_pipeline":
                continue
            stage_totals[stage] += seconds
        scenario_bytes = 0
        for scenario in scenarios_meta:
            if not isinstance(scenario, dict):
                raise ContractError("fault scenario manifest entry must be an object")
            path = injection_dir / str(scenario["path"])
            if file_sha256(str(path)) != scenario.get("file_sha256"):
                raise ReproducibilityError(f"fault scenario file hash mismatch: {path.name}")
            document, candidate, normalization_seconds = _load_and_normalize(
                path, source_crs=source_crs, analysis_crs=analysis_crs
            )
            if canonical_sha256(document["features"]) != scenario.get("canonical_sha256"):
                raise ReproducibilityError(f"fault scenario canonical hash mismatch: {path.name}")
            pipeline = _run_pipeline(
                baseline,
                candidate,
                analysis_crs=analysis_crs,
                study_bbox=study_bbox,
                identity=str(scenario["id"]),
                diff_settings=active_diff,
                validation_settings=active_validation,
                graph_settings=active_graph,
                gate_settings=active_gate,
            )
            timings = {"normalization": normalization_seconds, **pipeline.timings_seconds}
            timings["full_pipeline"] += normalization_seconds
            for stage, seconds in timings.items():
                stage_totals[stage] += seconds
            scenario_bytes += path.stat().st_size
            scenario_results.append(
                {
                    "id": str(scenario["id"]),
                    "name": str(scenario["name"]),
                    "kind": str(scenario["kind"]),
                    "feature_count": len(candidate),
                    "gate_status": pipeline.gate_status,
                    "rule_counts": pipeline.rule_counts,
                    "timings_seconds": timings,
                    "diff_summary": pipeline.diff_summary,
                    "validation_summary": pipeline.validation_summary,
                    "graph_summary": pipeline.graph_summary,
                    "fault_results": [
                        _match_fault(fault, pipeline.issues) for fault in scenario.get("faults", [])
                    ],
                }
            )
        _, peak_bytes = tracemalloc.get_traced_memory()
        elapsed = time.perf_counter() - started
        summary = _aggregate(scenario_results, normal_result)
        false_positive_review = {
            "candidate_issue_count": len(normal_result.issues),
            "rule_counts": normal_result.rule_counts,
            **review,
        }
        report = {
            "schema_version": EVALUATION_SCHEMA_VERSION,
            "engine_version": EVALUATION_VERSION,
            "analysis_crs": analysis_crs,
            "study_bbox": [float(item) for item in study_bbox],
            "summary": summary,
            "false_positive_review": false_positive_review,
            "normal_pipeline": {
                "gate_status": normal_result.gate_status,
                "rule_counts": normal_result.rule_counts,
                "timings_seconds": normal_timings,
            },
            "performance": {
                "wall_clock_seconds": elapsed,
                "stage_totals_seconds": dict(sorted(stage_totals.items())),
                "python_tracemalloc_peak_bytes": peak_bytes,
                "data_volume": {
                    "baseline_feature_count": len(baseline),
                    "normal_feature_count": len(normal_features),
                    "scenario_count": len(scenario_results),
                    "baseline_input_bytes": baseline_path.stat().st_size,
                    "normal_input_bytes": normal_path.stat().st_size,
                    "scenario_input_bytes": scenario_bytes,
                },
                "database_size": _database_size(database_url),
            },
            "settings_hashes": {
                "diff": active_diff.sha256(),
                "validation": active_validation.sha256(),
                "graph": active_graph.sha256(),
                "gate": active_gate.sha256(),
                "fault_injection": str(manifest.get("settings_sha256")),
            },
            "scenarios": scenario_results,
        }
        _write_json(partial / "summary.json", report)
        _write_csv(partial / "results.csv", scenario_results)
        _write_markdown(partial / "report.md", report)
        artifacts = ("summary.json", "results.csv", "report.md")
        _write_json(
            partial / "manifest.json",
            {
                "schema_version": EVALUATION_SCHEMA_VERSION,
                "engine_version": EVALUATION_VERSION,
                "baseline": {
                    "name": baseline_path.name,
                    "file_sha256": file_sha256(str(baseline_path)),
                    "canonical_sha256": canonical_sha256(baseline_document["features"]),
                },
                "fault_manifest_sha256": file_sha256(str(injection_dir / "manifest.json")),
                "artifacts": {
                    name: {"sha256": file_sha256(str(partial / name))} for name in artifacts
                },
            },
        )
        partial.rename(out_dir)
        return {
            "out_dir": str(out_dir),
            "scenario_count": summary["scenario_count"],
            "fault_occurrence_count": summary["fault_occurrence_count"],
            "injection_issue_match_rate": summary["injection_issue_match_rate"],
            "normal_issue_count": summary["normal_issue_count"],
        }
    except Exception:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    finally:
        if tracemalloc.is_tracing():
            tracemalloc.stop()
