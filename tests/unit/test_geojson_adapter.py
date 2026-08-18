import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from roadguard.adapters import prepare_geojson_pair
from roadguard.cli import app
from roadguard.config import load_config
from roadguard.errors import ContractError
from roadguard.normalization import normalize_run, read_normalized_parquet


def _write_mapped_fixture(root: Path, name: str, source_name: str) -> Path:
    fixture = json.loads((Path("tests/fixtures/golden") / source_name).read_text(encoding="utf-8"))
    for feature in fixture["features"]:
        props = feature["properties"]
        feature["properties"] = {
            "road_id": props["@osmId"],
            "version": props.get("@version", 0),
            "class": props.get("highway"),
            "label": props.get("name"),
            "direction": props.get("oneway"),
            "speed": props.get("maxspeed"),
        }
    path = root / name
    path.write_text(json.dumps(fixture, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def test_prepare_generic_pair_is_normalizable_and_maps_fields(tmp_path: Path) -> None:
    baseline = _write_mapped_fixture(tmp_path, "baseline.geojson", "baseline.geojson")
    candidate = _write_mapped_fixture(tmp_path, "candidate.geojson", "candidate-normal.geojson")
    config = load_config(Path("config/m0.yaml"))

    manifest = prepare_geojson_pair(
        baseline,
        candidate,
        tmp_path / "run",
        config=config,
        area_id="heidelberg",
        id_property="road_id",
        version_property="version",
        road_class_property="class",
        name_property="label",
        oneway_property="direction",
        maxspeed_property="speed",
    )
    assert manifest["schema_version"] == "m0-acquisition/v1"
    assert manifest["source"]["kind"] == "roadguard-geojson-pair/v1"
    assert manifest["snapshots"]["baseline"]["feature_count"] == 8
    assert manifest["license"]["data_license"] == "user-provided"

    report = normalize_run(config, tmp_path / "run")
    normalized = read_normalized_parquet(tmp_path / "run/normalized/candidate.parquet")
    bridge = next(feature for feature in normalized if feature.source_id == "way/1001")
    assert report["area"]["analysis_crs"] == "EPSG:32632"
    assert bridge.road_class == "primary"
    assert bridge.name == "Bridge Road"
    assert bridge.oneway_direction == "both"
    assert bridge.tags["class"] == "primary"
    assert bridge.tags["highway"] == "primary"


def test_prepare_pair_output_snapshots_are_order_stable(tmp_path: Path) -> None:
    baseline = _write_mapped_fixture(tmp_path, "baseline.geojson", "baseline.geojson")
    candidate = _write_mapped_fixture(tmp_path, "candidate.geojson", "candidate-normal.geojson")
    config = load_config(Path("config/m0.yaml"))
    first = tmp_path / "first"
    second = tmp_path / "second"
    prepare_geojson_pair(
        baseline,
        candidate,
        first,
        config=config,
        area_id="heidelberg",
        id_property="road_id",
        road_class_property="class",
        name_property="label",
        oneway_property="direction",
        maxspeed_property="speed",
    )
    reversed_candidate = json.loads(candidate.read_text(encoding="utf-8"))
    reversed_candidate["features"].reverse()
    candidate.write_text(json.dumps(reversed_candidate) + "\n", encoding="utf-8")
    prepare_geojson_pair(
        baseline,
        candidate,
        second,
        config=config,
        area_id="heidelberg",
        id_property="road_id",
        road_class_property="class",
        name_property="label",
        oneway_property="direction",
        maxspeed_property="speed",
    )
    for snapshot in ("baseline", "candidate"):
        first_bytes = (first / f"snapshots/{snapshot}.geojson").read_bytes()
        second_bytes = (second / f"snapshots/{snapshot}.geojson").read_bytes()
        assert first_bytes == second_bytes


def test_prepare_pair_rejects_duplicate_id_and_multiline(tmp_path: Path) -> None:
    baseline = _write_mapped_fixture(tmp_path, "baseline.geojson", "baseline.geojson")
    candidate = _write_mapped_fixture(tmp_path, "candidate.geojson", "candidate-normal.geojson")
    document = json.loads(candidate.read_text(encoding="utf-8"))
    document["features"][1]["properties"]["road_id"] = document["features"][0]["properties"][
        "road_id"
    ]
    candidate.write_text(json.dumps(document) + "\n", encoding="utf-8")
    config = load_config(Path("config/m0.yaml"))
    with pytest.raises(ContractError, match="duplicate stable id"):
        prepare_geojson_pair(
            baseline,
            candidate,
            tmp_path / "duplicate",
            config=config,
            area_id="heidelberg",
            id_property="road_id",
            road_class_property="class",
        )
    assert not (tmp_path / ".duplicate.partial").exists()

    multiline = _write_mapped_fixture(tmp_path, "multiline.geojson", "candidate-normal.geojson")
    multiline_document = json.loads(multiline.read_text(encoding="utf-8"))
    multiline_document["features"][0]["geometry"] = {
        "type": "MultiLineString",
        "coordinates": [[[0, 0], [1, 1]]],
    }
    multiline.write_text(json.dumps(multiline_document) + "\n", encoding="utf-8")
    with pytest.raises(ContractError, match="only LineString"):
        prepare_geojson_pair(
            baseline,
            multiline,
            tmp_path / "multiline-run",
            config=config,
            area_id="heidelberg",
            id_property="road_id",
            road_class_property="class",
        )

    with pytest.raises(ContractError, match="invalid CRS mapping"):
        prepare_geojson_pair(
            baseline,
            _write_mapped_fixture(tmp_path, "invalid-crs.geojson", "candidate-normal.geojson"),
            tmp_path / "invalid-crs-run",
            config=config,
            area_id="heidelberg",
            id_property="road_id",
            road_class_property="class",
            input_crs="EPSG:not-real",
        )


def test_prepare_geojson_cli_reports_existing_output(tmp_path: Path) -> None:
    baseline = _write_mapped_fixture(tmp_path, "baseline.geojson", "baseline.geojson")
    candidate = _write_mapped_fixture(tmp_path, "candidate.geojson", "candidate-normal.geojson")
    output = tmp_path / "run"
    runner = CliRunner()
    args = [
        "prepare-geojson",
        "--baseline",
        str(baseline),
        "--candidate",
        str(candidate),
        "--out-dir",
        str(output),
        "--area",
        "heidelberg",
        "--id-property",
        "road_id",
        "--road-class-property",
        "class",
    ]
    first = runner.invoke(app, args)
    assert first.exit_code == 0, first.stderr
    second = runner.invoke(app, args)
    assert second.exit_code == 4
    assert "already exists" in second.stderr
