import json
from pathlib import Path

from roadguard.canonical import file_sha256
from roadguard.faults import FAULT_CATALOG, FaultSettings, inject_faults
from roadguard.graph import GraphSettings


def test_fault_injection_is_complete_immutable_and_repeatable(tmp_path: Path) -> None:
    source = Path("tests/fixtures/golden/candidate-normal.geojson")
    source_hash = file_sha256(str(source))
    settings = FaultSettings(
        seed=20260817,
        attribute_completeness_drop=0.10,
        critical_sample_pair_count=300,
    )

    first = inject_faults(
        source,
        tmp_path / "faults-first",
        analysis_crs="EPSG:32631",
        settings=settings,
        graph_settings=GraphSettings(),
    )
    second = inject_faults(
        source,
        tmp_path / "faults-second",
        analysis_crs="EPSG:32631",
        settings=settings,
        graph_settings=GraphSettings(),
    )

    assert source_hash == file_sha256(str(source))
    assert first == {**second, "out_dir": str(tmp_path / "faults-first")}
    assert first["single_fault_type_count"] == 7
    assert first["combination_count"] == 1
    assert first["scenario_count"] == 8

    first_manifest = json.loads((tmp_path / "faults-first" / "manifest.json").read_text())
    second_manifest = json.loads((tmp_path / "faults-second" / "manifest.json").read_text())
    assert first_manifest == second_manifest
    singles = [item for item in first_manifest["scenarios"] if item["kind"] == "single"]
    assert {item["faults"][0]["fault_type"] for item in singles} == set(FAULT_CATALOG)
    assert all(item["faults"][0]["target_source_ids"] for item in singles)
    assert all(item["faults"][0]["expected_rule_ids"] for item in singles)
    for scenario in first_manifest["scenarios"]:
        assert (tmp_path / "faults-first" / scenario["path"]).read_bytes() == (
            tmp_path / "faults-second" / scenario["path"]
        ).read_bytes()


def test_fault_injection_can_disable_combinations(tmp_path: Path) -> None:
    result = inject_faults(
        Path("tests/fixtures/golden/candidate-normal.geojson"),
        tmp_path / "faults",
        analysis_crs="EPSG:32631",
        settings=FaultSettings(include_default_combination=False),
    )

    assert result["scenario_count"] == len(FAULT_CATALOG)
    assert result["combination_count"] == 0
