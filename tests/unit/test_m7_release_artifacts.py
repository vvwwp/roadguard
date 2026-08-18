import json
from pathlib import Path

from roadguard.canonical import file_sha256


def test_m7_release_artifact_manifest_matches_checked_in_files() -> None:
    root = Path("reports/m7")
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))

    assert manifest["schema_version"] == "roadguard-m7-release-artifacts/v1"
    for name, record in manifest["artifacts"].items():
        path = root / name
        assert path.stat().st_size == record["bytes"]
        assert file_sha256(str(path)) == record["sha256"]


def test_m7_golden_benchmark_freezes_the_mvp_claims() -> None:
    report = json.loads(Path("reports/m7/golden-benchmark.json").read_text(encoding="utf-8"))

    assert report["summary"]["scenario_count"] == 8
    assert report["summary"]["fault_occurrence_count"] == 9
    assert report["summary"]["injection_issue_match_rate"] == 1.0
    assert report["summary"]["normal_issue_count"] == 0
    assert report["normal_pipeline"]["gate_status"] == "PASS"
    assert {scenario["gate_status"] for scenario in report["scenarios"]} == {
        "WARN",
        "FAIL",
    }


def test_m7_demo_manifest_contains_only_reproducible_repository_inputs() -> None:
    manifest = json.loads(Path("reports/m7/demo-manifest.json").read_text(encoding="utf-8"))

    assert manifest["schema_version"] == "roadguard-m7-demo-manifest/v2"
    assert "video" not in manifest
    assert "subtitles" not in manifest
    for record in manifest["fixtures"]:
        path = Path(record["path"])
        assert path.stat().st_size == record["bytes"]
        assert file_sha256(str(path)) == record["sha256"]
