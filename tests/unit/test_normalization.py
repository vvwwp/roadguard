import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from roadguard.canonical import canonical_sha256, file_sha256
from roadguard.cli import app
from roadguard.config import load_config
from roadguard.errors import ContractError, ReproducibilityError
from roadguard.normalization import normalize_run, read_normalized_parquet


def build_m0_run(
    root: Path,
    *,
    candidate_name: str = "candidate-normal.geojson",
    reverse_features: bool = False,
) -> Path:
    run_dir = root / "run"
    snapshots = run_dir / "snapshots"
    snapshots.mkdir(parents=True)
    fixture_root = Path("tests/fixtures/golden")
    versions: dict[str, dict[str, object]] = {}
    for snapshot, fixture_name, timestamp in (
        ("baseline", "baseline.geojson", "2024-01-01T00:00:00Z"),
        ("candidate", candidate_name, "2025-01-01T00:00:00Z"),
    ):
        document = json.loads((fixture_root / fixture_name).read_text(encoding="utf-8"))
        if reverse_features:
            document["features"].reverse()
        path = snapshots / f"{snapshot}.geojson"
        path.write_text(json.dumps(document, ensure_ascii=False) + "\n", encoding="utf-8")
        versions[snapshot] = {
            "timestamp": timestamp,
            "path": f"snapshots/{snapshot}.geojson",
            "feature_count": len(document["features"]),
            "file_sha256": file_sha256(str(path)),
            "canonical_sha256": canonical_sha256(document["features"]),
        }
    manifest = {
        "schema_version": "m0-acquisition/v1",
        "run_id": "golden-m1",
        "area": {
            "id": "heidelberg",
            "name": "Heidelberg",
            "bbox": [8.6034, 49.3538, 8.7414, 49.4438],
            "coordinate_reference_system": "EPSG:4326",
        },
        "snapshots": versions,
    }
    (run_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return run_dir


def refresh_snapshot_manifest(run_dir: Path, snapshot: str) -> None:
    manifest_path = run_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    path = run_dir / manifest["snapshots"][snapshot]["path"]
    document = json.loads(path.read_text(encoding="utf-8"))
    manifest["snapshots"][snapshot].update(
        {
            "feature_count": len(document["features"]),
            "file_sha256": file_sha256(str(path)),
            "canonical_sha256": canonical_sha256(document["features"]),
        }
    )
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def test_normalize_golden_run_is_stable_and_preserves_tags(tmp_path: Path) -> None:
    config = load_config(Path("config/m0.yaml"))
    run_dir = build_m0_run(tmp_path)
    report = normalize_run(config, run_dir)

    baseline = read_normalized_parquet(run_dir / "normalized/baseline.parquet")
    assert len(baseline) == 8
    assert report["versions"]["baseline"]["feature_count"] == 8
    assert report["versions"]["candidate"]["feature_count"] == 9
    assert report["area"]["analysis_crs"] == "EPSG:32632"
    bridge = next(feature for feature in baseline if feature.source_id == "way/1001")
    assert bridge.normalized_id == "osm:way/1001"
    assert bridge.oneway_direction == "both"
    assert bridge.tags["highway"] == "primary"
    assert bridge.length_m > 0

    with pytest.raises(ReproducibilityError, match="already exists"):
        normalize_run(config, run_dir)


def test_normalized_content_hash_ignores_source_feature_order(tmp_path: Path) -> None:
    config = load_config(Path("config/m0.yaml"))
    first = build_m0_run(tmp_path / "first")
    second = build_m0_run(tmp_path / "second", reverse_features=True)
    first_report = normalize_run(config, first)
    second_report = normalize_run(config, second)
    for snapshot in ("baseline", "candidate"):
        assert (
            first_report["versions"][snapshot]["content_sha256"]
            == second_report["versions"][snapshot]["content_sha256"]
        )
        assert (
            first_report["versions"][snapshot]["file_sha256"]
            == second_report["versions"][snapshot]["file_sha256"]
        )


def test_unknown_road_class_is_preserved_for_later_validation(tmp_path: Path) -> None:
    run_dir = build_m0_run(tmp_path, candidate_name="candidate-fault.geojson")
    normalize_run(load_config(Path("config/m0.yaml")), run_dir)
    candidate = read_normalized_parquet(run_dir / "normalized/candidate.parquet")
    assert "not-a-road" in {feature.road_class for feature in candidate}


def test_tampered_snapshot_is_rejected(tmp_path: Path) -> None:
    run_dir = build_m0_run(tmp_path)
    path = run_dir / "snapshots/baseline.geojson"
    path.write_text(path.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(ReproducibilityError, match="file hash mismatch"):
        normalize_run(load_config(Path("config/m0.yaml")), run_dir)
    assert not (run_dir / ".normalized.partial").exists()


def test_duplicate_id_and_invalid_geometry_clean_partial_output(tmp_path: Path) -> None:
    config = load_config(Path("config/m0.yaml"))
    duplicate_run = build_m0_run(tmp_path / "duplicate")
    candidate_path = duplicate_run / "snapshots/candidate.geojson"
    document = json.loads(candidate_path.read_text(encoding="utf-8"))
    document["features"].append(document["features"][0])
    candidate_path.write_text(json.dumps(document) + "\n", encoding="utf-8")
    refresh_snapshot_manifest(duplicate_run, "candidate")
    with pytest.raises(ContractError, match="duplicate source_id"):
        normalize_run(config, duplicate_run)
    assert not (duplicate_run / ".normalized.partial").exists()

    invalid_run = build_m0_run(tmp_path / "invalid")
    invalid_path = invalid_run / "snapshots/candidate.geojson"
    invalid = json.loads(invalid_path.read_text(encoding="utf-8"))
    invalid["features"][0]["geometry"]["coordinates"] = [[8.6, 49.4]]
    invalid_path.write_text(json.dumps(invalid) + "\n", encoding="utf-8")
    refresh_snapshot_manifest(invalid_run, "candidate")
    with pytest.raises(ContractError, match="invalid geometry"):
        normalize_run(config, invalid_run)
    assert not (invalid_run / ".normalized.partial").exists()


def test_normalize_cli_reports_missing_run(tmp_path: Path) -> None:
    runner = CliRunner()
    result = runner.invoke(app, ["normalize", "--run-dir", str(tmp_path / "missing")])
    assert result.exit_code == 3
    assert "cannot read M0 manifest" in result.stderr
