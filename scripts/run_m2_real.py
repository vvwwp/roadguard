"""Run the reproducible Heidelberg M2 acceptance path against local PostGIS."""

from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import UUID

from roadguard.config import load_config
from roadguard.diff import DiffSettings, execute_diff
from roadguard.storage import load_normalized


def main() -> None:
    normalized_dir = Path(
        os.environ.get(
            "ROADGUARD_M2_REAL_NORMALIZED",
            ".roadguard/runs/heidelberg-2024-2025-m0-final2/normalized",
        )
    )
    out_dir = Path(
        os.environ.get(
            "ROADGUARD_M2_REAL_OUT",
            ".roadguard/m2/heidelberg-2024-2025-v1",
        )
    )
    config = load_config(Path(os.environ.get("ROADGUARD_CONFIG", "config/m0.yaml")))
    loaded = load_normalized(normalized_dir)
    settings = DiffSettings(**config.diff.model_dump())
    result = execute_diff(
        UUID(loaded["versions"]["baseline"]["id"]),
        UUID(loaded["versions"]["candidate"]["id"]),
        out_dir,
        settings=settings,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
