"""Input adapters for non-ohsome source data."""

from roadguard.adapters.geojson_pair import (
    GEOJSON_ADAPTER_SCHEMA_VERSION,
    prepare_geojson_pair,
)

__all__ = ["GEOJSON_ADAPTER_SCHEMA_VERSION", "prepare_geojson_pair"]
