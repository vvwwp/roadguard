import json
from pathlib import Path

from roadguard.config import load_config
from roadguard.diff import DiffSettings
from roadguard.faults import FaultSettings, inject_faults
from roadguard.gate import GateSettings
from roadguard.graph import GraphSettings
from roadguard.reporting import benchmark_faults
from roadguard.validation import ValidationSettings


def test_m5_fault_evaluation_reports_detection_limits_and_performance(tmp_path: Path) -> None:
    config = load_config(Path("config/m0.yaml"))
    graph_settings = GraphSettings.from_mapping(config.graph.model_dump())
    fault_settings = FaultSettings(
        **config.fault_evaluation.model_dump(),
        attribute_completeness_drop=config.validation.attribute_completeness_drop,
    )
    fault_dir = tmp_path / "faults"
    inject_faults(
        Path("tests/fixtures/golden/candidate-normal.geojson"),
        fault_dir,
        analysis_crs="EPSG:32631",
        settings=fault_settings,
        graph_settings=graph_settings,
    )

    result = benchmark_faults(
        Path("tests/fixtures/golden/baseline.geojson"),
        fault_dir,
        tmp_path / "evaluation",
        source_crs="EPSG:4326",
        analysis_crs="EPSG:32631",
        study_bbox=(-0.01, -0.01, 0.03, 0.03),
        diff_settings=DiffSettings(**config.diff.model_dump()),
        validation_settings=ValidationSettings.from_mapping(config.validation.model_dump()),
        graph_settings=graph_settings,
        gate_settings=GateSettings.from_mapping(config.gate.model_dump()),
        manual_review_path=Path("tests/fixtures/golden/m5-normal-review.json"),
    )
    report = json.loads((tmp_path / "evaluation" / "summary.json").read_text())

    assert result["scenario_count"] == 8
    assert result["fault_occurrence_count"] == 9
    assert result["injection_issue_match_rate"] == 1.0
    assert result["normal_issue_count"] == 0
    assert report["summary"]["normal_rule_counts"] == {}
    assert report["summary"]["unmatched_faults"] == []
    assert set(report["summary"]["by_fault_type"]) == {
        "delete_critical_edge",
        "shift_endpoint",
        "duplicate_segment",
        "flip_oneway",
        "invalid_road_class",
        "remove_key_attribute",
        "displace_geometry",
    }
    assert report["false_positive_review"]["status"] == "not_required_no_findings"
    assert report["performance"]["python_tracemalloc_peak_bytes"] > 0
    assert report["performance"]["stage_totals_seconds"]["full_pipeline"] > 0
    assert report["performance"]["database_size"]["status"] == "not_measured"
    assert "precision/recall" in report["summary"]["claim_scope"]
    assert (tmp_path / "evaluation" / "results.csv").is_file()
    markdown = (tmp_path / "evaluation" / "report.md").read_text()
    assert "## Performance" in markdown
    assert "Known limits:" in markdown
