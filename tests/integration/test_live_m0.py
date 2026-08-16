import json
import os
from pathlib import Path

import pytest

from roadguard.config import load_config
from roadguard.pipeline import acquire, probe_data

pytestmark = pytest.mark.skipif(
    os.environ.get("ROADGUARD_LIVE") != "1", reason="set ROADGUARD_LIVE=1 to use ohsome"
)


def test_live_probe_and_repeatable_acquisition(tmp_path: Path) -> None:
    config = load_config(Path("config/m0.yaml"))
    report = probe_data(config, tmp_path / "probe.json")
    assert len(report["areas"]) == 3
    assert all(area["counts"] for area in report["areas"])

    first = acquire(config, "heidelberg", tmp_path / "first")
    second = acquire(config, "heidelberg", tmp_path / "second")
    assert first["source"]["canonical_sha256"] == second["source"]["canonical_sha256"]
    for snapshot in ("baseline", "candidate"):
        first_snapshot = first["snapshots"][snapshot]
        second_snapshot = second["snapshots"][snapshot]
        assert first_snapshot["feature_count"] >= 1000
        assert first_snapshot["feature_count"] == second_snapshot["feature_count"]
        assert first_snapshot["file_sha256"] == second_snapshot["file_sha256"]
        assert first_snapshot["canonical_sha256"] == second_snapshot["canonical_sha256"]
        first_path = tmp_path / "first" / first_snapshot["path"]
        second_path = tmp_path / "second" / second_snapshot["path"]
        assert first_path.read_bytes() == second_path.read_bytes()

    raw = json.loads((tmp_path / "first/raw/ohsome-full-history.geojson").read_text())
    by_id: dict[str, set[str]] = {}
    for feature in raw["features"]:
        properties = feature["properties"]
        by_id.setdefault(properties["@osmId"], set()).add(
            f"{properties['@validFrom']}|{properties['@validTo']}|{properties.get('@version', 0)}"
        )
    assert sum(len(versions) > 1 for versions in by_id.values()) >= 50
