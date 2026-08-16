from roadguard.config import load_config
from roadguard.source import OhsomeClient


def test_probe_request_uses_frozen_filter_and_endpoint() -> None:
    config = load_config(__import__("pathlib").Path("config/m0.yaml"))
    with OhsomeClient(config) as client:
        area = config.area("heidelberg")
        assert client.config.source.history_endpoint == "/elementsFullHistory/geometry"
        assert area.id == "heidelberg"
        assert "service=alley" in client.config.road_filter
