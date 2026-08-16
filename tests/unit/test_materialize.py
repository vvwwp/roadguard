import json
from datetime import UTC, datetime
from pathlib import Path

from roadguard.materialize import materialize


def load(name: str) -> list[dict[str, object]]:
    path = Path("tests/fixtures/golden") / name
    return json.loads(path.read_text(encoding="utf-8"))["features"]


def test_half_open_intervals_materialize_each_snapshot() -> None:
    features = load("baseline.geojson") + load("candidate-normal.geojson")
    baseline = materialize(features, datetime(2024, 1, 1, tzinfo=UTC))
    candidate = materialize(features, datetime(2025, 1, 1, tzinfo=UTC))
    assert len(baseline) == 8
    assert len(candidate) == 9
    ids = {feature["properties"]["@osmId"] for feature in candidate}  # type: ignore[index]
    assert "way/1009" in ids
