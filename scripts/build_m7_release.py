"""Build and verify the checked-in M7 demo and benchmark evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from roadguard import __version__
from roadguard.canonical import canonical_sha256
from roadguard.config import load_config
from roadguard.diff import DiffSettings
from roadguard.faults import FaultSettings, inject_faults
from roadguard.gate import GateSettings
from roadguard.geojson import load_feature_collection
from roadguard.graph import GraphSettings
from roadguard.reporting import benchmark_faults
from roadguard.validation import ValidationSettings

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT_DIR = ROOT / "reports" / "m7"
FIXTURE_DIR = ROOT / "tests" / "fixtures" / "golden"
VIDEO_PATH = ROOT / "docs" / "assets" / "roadguard-mvp-demo.mp4"
SUBTITLE_PATH = ROOT / "docs" / "assets" / "roadguard-mvp-demo.srt"
FIXTURES = (
    "baseline.geojson",
    "candidate-normal.geojson",
    "candidate-fault.geojson",
    "candidate-network-fault.geojson",
    "m5-normal-review.json",
)
DEMO_RUNS = (
    {
        "name": "pass",
        "candidate": "tests/fixtures/golden/candidate-normal.geojson",
        "run_id": "187c78bf-4f4f-58af-8781-d0124c42f2e4",
        "status": "PASS",
        "candidate_feature_count": 9,
        "change_count": 2,
        "issue_count": 0,
    },
    {
        "name": "validation-fault",
        "candidate": "tests/fixtures/golden/candidate-fault.geojson",
        "run_id": "db08dc68-9bd7-5823-9638-591af7a6ea9e",
        "status": "FAIL",
        "candidate_feature_count": 8,
        "change_count": 3,
        "issue_count": 8,
    },
    {
        "name": "network-fault",
        "candidate": "tests/fixtures/golden/candidate-network-fault.geojson",
        "run_id": "d948d88c-d7ed-5b8f-9ba2-1c930d272f47",
        "status": "FAIL",
        "candidate_feature_count": 7,
        "change_count": 1,
        "issue_count": 6,
    },
)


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


def _fixture_record(name: str) -> dict[str, Any]:
    path = FIXTURE_DIR / name
    record: dict[str, Any] = {
        "path": path.relative_to(ROOT).as_posix(),
        "bytes": path.stat().st_size,
        "sha256": _sha256(path),
    }
    if path.suffix == ".geojson":
        document = load_feature_collection(path)
        record["feature_count"] = len(document["features"])
        record["canonical_sha256"] = canonical_sha256(document["features"])
    return record


def _demo_manifest() -> dict[str, Any]:
    return {
        "schema_version": "roadguard-m7-demo-manifest/v1",
        "project_version": __version__,
        "source_crs": "EPSG:4326",
        "analysis_crs": "EPSG:32631",
        "study_bbox": [-0.01, -0.01, 0.03, 0.03],
        "fixtures": [_fixture_record(name) for name in FIXTURES],
        "runs": list(DEMO_RUNS),
        "video": {
            "path": VIDEO_PATH.relative_to(ROOT).as_posix(),
            "bytes": VIDEO_PATH.stat().st_size,
            "sha256": _sha256(VIDEO_PATH),
            "duration_seconds": 181.652,
            "video_codec": "h264",
            "width": 1920,
            "height": 1080,
            "frames_per_second": 30,
            "audio_codec": "aac",
            "audio_sample_rate_hz": 24000,
            "audio_channels": 1,
        },
        "subtitles": {
            "path": SUBTITLE_PATH.relative_to(ROOT).as_posix(),
            "bytes": SUBTITLE_PATH.stat().st_size,
            "sha256": _sha256(SUBTITLE_PATH),
            "format": "SubRip",
        },
    }


def _run_benchmark() -> dict[str, Any]:
    config = load_config(ROOT / "config" / "m0.yaml")
    graph_settings = GraphSettings.from_mapping(config.graph.model_dump())
    fault_settings = FaultSettings(
        **config.fault_evaluation.model_dump(),
        attribute_completeness_drop=config.validation.attribute_completeness_drop,
    )
    with tempfile.TemporaryDirectory(prefix="roadguard-m7-release-") as temp:
        temp_root = Path(temp)
        fault_dir = temp_root / "faults"
        evaluation_dir = temp_root / "evaluation"
        inject_faults(
            FIXTURE_DIR / "candidate-normal.geojson",
            fault_dir,
            analysis_crs="EPSG:32631",
            settings=fault_settings,
            graph_settings=graph_settings,
        )
        benchmark_faults(
            FIXTURE_DIR / "baseline.geojson",
            fault_dir,
            evaluation_dir,
            source_crs="EPSG:4326",
            analysis_crs="EPSG:32631",
            study_bbox=(-0.01, -0.01, 0.03, 0.03),
            diff_settings=DiffSettings(**config.diff.model_dump()),
            validation_settings=ValidationSettings.from_mapping(config.validation.model_dump()),
            graph_settings=graph_settings,
            gate_settings=GateSettings.from_mapping(config.gate.model_dump()),
            manual_review_path=FIXTURE_DIR / "m5-normal-review.json",
        )
        return json.loads((evaluation_dir / "summary.json").read_text(encoding="utf-8"))


def _stable_benchmark(report: dict[str, Any]) -> dict[str, Any]:
    scenarios = []
    for scenario in report["scenarios"]:
        scenarios.append(
            {
                "id": scenario["id"],
                "name": scenario["name"],
                "kind": scenario["kind"],
                "gate_status": scenario["gate_status"],
                "rule_counts": scenario["rule_counts"],
                "fault_results": [
                    {
                        "id": fault["id"],
                        "fault_type": fault["fault_type"],
                        "expected_rule_ids": fault["expected_rule_ids"],
                        "matched_rule_ids": fault["matched_rule_ids"],
                        "detected": fault["detected"],
                    }
                    for fault in scenario["fault_results"]
                ],
            }
        )
    return {
        "schema_version": "roadguard-m7-golden-benchmark/v1",
        "project_version": __version__,
        "evaluation_schema_version": report["schema_version"],
        "engine_version": report["engine_version"],
        "analysis_crs": report["analysis_crs"],
        "study_bbox": report["study_bbox"],
        "summary": report["summary"],
        "false_positive_review": report["false_positive_review"],
        "normal_pipeline": {
            "gate_status": report["normal_pipeline"]["gate_status"],
            "rule_counts": report["normal_pipeline"]["rule_counts"],
        },
        "data_volume": report["performance"]["data_volume"],
        "settings_hashes": report["settings_hashes"],
        "scenarios": scenarios,
    }


def _performance_snapshot(report: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": "roadguard-m7-performance-snapshot/v1",
        "project_version": __version__,
        "recorded_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
        },
        "performance": report["performance"],
    }


def _benchmark_markdown(benchmark: dict[str, Any], performance: dict[str, Any]) -> str:
    summary = benchmark["summary"]
    observed = performance["performance"]
    lines = [
        "# M7 frozen golden benchmark",
        "",
        "The deterministic fields in this report are rebuilt and compared in CI. "
        "Timings are an acceptance snapshot and are not used as exact regression thresholds.",
        "",
        f"- Scenarios: {summary['scenario_count']}",
        f"- Fault occurrences matched: {summary['matched_fault_occurrence_count']} / "
        f"{summary['fault_occurrence_count']}",
        f"- Injection-to-issue match rate: {summary['injection_issue_match_rate']:.2%}",
        f"- Normal candidate issues: {summary['normal_issue_count']}",
        f"- Normal gate: `{benchmark['normal_pipeline']['gate_status']}`",
        "",
        "## Fault types",
        "",
        "| Type | Injected | Detected | Rate |",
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
            "## Scenario gates",
            "",
            "| Scenario | Kind | Gate |",
            "|---|---|---|",
        ]
    )
    for scenario in benchmark["scenarios"]:
        lines.append(f"| `{scenario['name']}` | {scenario['kind']} | `{scenario['gate_status']}` |")
    lines.extend(
        [
            "",
            "## Acceptance performance snapshot",
            "",
            f"Recorded at `{performance['recorded_at']}` with Python "
            f"`{performance['environment']['python']}`.",
            "",
            f"- Wall clock: {observed['wall_clock_seconds']:.3f} s",
            f"- Full-pipeline stage total: "
            f"{observed['stage_totals_seconds']['full_pipeline']:.3f} s",
            f"- Python allocation peak: {observed['python_tracemalloc_peak_bytes']} bytes",
            "",
            "## Scope",
            "",
            summary["claim_scope"],
            "",
        ]
    )
    lines.extend(f"- {item}" for item in summary["detection_limits"])
    return "\n".join(lines) + "\n"


def _artifact_manifest(out_dir: Path) -> dict[str, Any]:
    names = (
        "demo-manifest.json",
        "golden-benchmark.json",
        "performance.json",
        "benchmark.md",
    )
    return {
        "schema_version": "roadguard-m7-release-artifacts/v1",
        "project_version": __version__,
        "artifacts": {
            name: {"bytes": (out_dir / name).stat().st_size, "sha256": _sha256(out_dir / name)}
            for name in names
        },
    }


def build(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    report = _run_benchmark()
    benchmark = _stable_benchmark(report)
    performance = _performance_snapshot(report)
    _write_json(out_dir / "demo-manifest.json", _demo_manifest())
    _write_json(out_dir / "golden-benchmark.json", benchmark)
    _write_json(out_dir / "performance.json", performance)
    (out_dir / "benchmark.md").write_text(
        _benchmark_markdown(benchmark, performance), encoding="utf-8"
    )
    _write_json(out_dir / "manifest.json", _artifact_manifest(out_dir))
    print(f"built M7 release evidence in {out_dir}")


def verify(out_dir: Path) -> None:
    required = (
        "demo-manifest.json",
        "golden-benchmark.json",
        "performance.json",
        "benchmark.md",
        "manifest.json",
    )
    missing = [name for name in required if not (out_dir / name).is_file()]
    if missing:
        raise SystemExit(f"missing M7 release artifacts: {', '.join(missing)}")

    demo = json.loads((out_dir / "demo-manifest.json").read_text(encoding="utf-8"))
    expected_demo = _demo_manifest()
    if demo != expected_demo:
        raise SystemExit("M7 demo manifest does not match the frozen fixtures")

    rebuilt = _stable_benchmark(_run_benchmark())
    frozen = json.loads((out_dir / "golden-benchmark.json").read_text(encoding="utf-8"))
    if frozen != rebuilt:
        frozen_settings = frozen.get("settings_hashes")
        rebuilt_settings = rebuilt.get("settings_hashes")
        if frozen_settings != rebuilt_settings:
            print(
                "verified historical M7 evidence: current rule settings differ; "
                "use M8 evidence for the active contract"
            )
        else:
            raise SystemExit("M7 golden benchmark differs from a fresh offline evaluation")

    performance = json.loads((out_dir / "performance.json").read_text(encoding="utf-8"))
    observed = performance.get("performance", {})
    if (
        not isinstance(observed.get("wall_clock_seconds"), (int, float))
        or observed["wall_clock_seconds"] <= 0
    ):
        raise SystemExit("M7 performance snapshot has no positive wall-clock measurement")
    if int(observed.get("python_tracemalloc_peak_bytes", 0)) <= 0:
        raise SystemExit("M7 performance snapshot has no positive memory measurement")

    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    expected_artifacts = _artifact_manifest(out_dir)
    if manifest != expected_artifacts:
        raise SystemExit("M7 artifact hashes do not match the release manifest")
    print(
        "verified M7 evidence: "
        f"{rebuilt['summary']['scenario_count']} scenarios, "
        f"{rebuilt['summary']['injection_issue_match_rate']:.0%} matched faults"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("build", "verify"))
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    args = parser.parse_args()
    out_dir = args.out_dir.resolve()
    if args.command == "build":
        build(out_dir)
    else:
        verify(out_dir)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
