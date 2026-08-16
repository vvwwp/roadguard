from pathlib import Path

import pytest

from roadguard.config import load_config
from roadguard.errors import SourceError
from roadguard.pipeline import acquire


class BrokenClient:
    def __enter__(self) -> "BrokenClient":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def metadata(self) -> dict[str, object]:
        raise SourceError("simulated source outage")


def test_failed_acquisition_removes_partial_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr("roadguard.pipeline.OhsomeClient", lambda config: BrokenClient())
    out_dir = tmp_path / "run"
    with pytest.raises(SourceError):
        acquire(load_config(Path("config/m0.yaml")), "heidelberg", out_dir)
    assert not out_dir.exists()
    assert not (tmp_path / ".run.partial").exists()
