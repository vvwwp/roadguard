import hashlib
import json
from pathlib import Path


def test_golden_manifest_hashes_and_expected_counts() -> None:
    root = Path("tests/fixtures/golden")
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    entries = [manifest["baseline"], *manifest["candidates"].values()]
    for entry in entries:
        digest = hashlib.sha256((root / entry["path"]).read_bytes()).hexdigest()
        assert digest == entry["sha256"]
    assert manifest["expected"]["baseline_feature_count"] == 8
    assert manifest["expected"]["fault_feature_count"] == 8
    assert manifest["expected"]["network_fault_feature_count"] == 7
    assert manifest["expected"]["network_fault_gate"]["status"] == "FAIL"
