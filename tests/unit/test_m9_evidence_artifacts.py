import hashlib
import json
from pathlib import Path


def test_m9_evidence_manifest_matches_checked_in_files() -> None:
    root = Path("reports/m9")
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))

    assert manifest["schema_version"] == "roadguard-m9-evidence-artifacts/v1"
    for name, metadata in manifest["artifacts"].items():
        content = (root / name).read_bytes()
        assert metadata == {
            "bytes": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        }


def test_m9_graph_sensitivity_retains_small_budget_miss_and_default_stability() -> None:
    report = json.loads(Path("reports/m9/graph-sensitivity.json").read_text(encoding="utf-8"))

    assert report["schema_version"] == "roadguard-m9-graph-sensitivity/v1"
    assert report["summary"] == {
        "default_300_selected_pair_count": 56,
        "golden_fixture_all_seed_rg303_floor": 25,
        "matrix_run_count": 50,
        "sample_pair_count_count": 5,
        "seed_count": 5,
        "ten_pair_missed_seed_count": 1,
    }
    assert report["by_sample_pair_count"]["10"]["rg303_detection_rate"] == 0.8
    assert report["by_sample_pair_count"]["300"]["rg303_detection_rate"] == 1.0
    assert "not evidence" in report["claim_scope"]
