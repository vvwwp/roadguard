import json
from pathlib import Path

import pytest

from roadguard.errors import ContractError
from roadguard.geojson import load_feature_collection


@pytest.mark.parametrize(
    "filename",
    ["baseline.geojson", "candidate-normal.geojson", "candidate-fault.geojson"],
)
def test_golden_files_are_line_feature_collections(filename: str) -> None:
    document = load_feature_collection(Path("tests/fixtures/golden") / filename)
    assert len(document["features"]) >= 8


def test_invalid_geometry_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "invalid.geojson"
    path.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [0, 0]},
                        "properties": {"@osmId": "way/1", "@validFrom": "a", "@validTo": "b"},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ContractError):
        load_feature_collection(path)
