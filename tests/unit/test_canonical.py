from roadguard.canonical import canonical_features, canonical_sha256


def feature(osm_id: str, version: int) -> dict[str, object]:
    return {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": [[0, 0], [1, 1]]},
        "properties": {
            "@osmId": osm_id,
            "@validFrom": "2024-01-01T00:00:00Z",
            "@validTo": "2025-01-01T00:00:00Z",
            "@version": version,
            "highway": "primary",
        },
    }


def test_feature_order_does_not_change_canonical_hash() -> None:
    first = [feature("way/2", 1), feature("way/1", 1)]
    second = [feature("way/1", 1), feature("way/2", 1)]
    assert canonical_sha256(first) == canonical_sha256(second)
    assert canonical_features(first)[0]["properties"]["@osmId"] == "way/1"  # type: ignore[index]
