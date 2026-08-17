"""Seed deterministic PASS, validation-fault, and network-fault M6 demo runs."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path
from uuid import UUID

from roadguard.canonical import canonical_sha256, file_sha256
from roadguard.config import M0Config, load_config
from roadguard.diff import DiffSettings, execute_diff
from roadguard.gate import GateSettings, execute_gate
from roadguard.graph import GraphSettings, execute_graph_analysis
from roadguard.normalization import normalize_run
from roadguard.storage import load_normalized
from roadguard.validation import ValidationSettings, execute_validation

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "golden"
DEMO_AREA_ID = "m6-golden"
DEMO_BBOX = (-0.01, -0.01, 0.03, 0.03)


def _demo_config() -> M0Config:
    raw = load_config(ROOT / "config" / "m0.yaml").model_dump()
    raw["areas"] = [
        {
            "id": DEMO_AREA_ID,
            "name": "RoadGuard Golden Demo",
            "bbox": list(DEMO_BBOX),
            "analysis_crs": "EPSG:32631",
        }
    ]
    return M0Config.model_validate(raw)


def _write_run(root: Path, candidate_name: str, run_name: str) -> Path:
    run = root / run_name
    snapshots = run / "snapshots"
    snapshots.mkdir(parents=True)
    versions: dict[str, dict[str, object]] = {}
    for snapshot, filename, timestamp in (
        ("baseline", "baseline.geojson", "2024-01-01T00:00:00Z"),
        ("candidate", candidate_name, "2025-01-01T00:00:00Z"),
    ):
        source = FIXTURES / filename
        target = snapshots / f"{snapshot}.geojson"
        shutil.copyfile(source, target)
        document = json.loads(target.read_text(encoding="utf-8"))
        versions[snapshot] = {
            "timestamp": timestamp,
            "path": f"snapshots/{snapshot}.geojson",
            "feature_count": len(document["features"]),
            "file_sha256": file_sha256(str(target)),
            "canonical_sha256": canonical_sha256(document["features"]),
        }
    (run / "manifest.json").write_text(
        json.dumps(
            {
                "schema_version": "m0-acquisition/v1",
                "run_id": run_name,
                "area": {
                    "id": DEMO_AREA_ID,
                    "name": "RoadGuard Golden Demo",
                    "bbox": list(DEMO_BBOX),
                    "coordinate_reference_system": "EPSG:4326",
                },
                "snapshots": versions,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return run


def _point_to_common_source_manifest(normalized_dir: Path, source_manifest: Path) -> None:
    """Make all demo runs share one immutable source identity for idempotent imports."""
    path = normalized_dir / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["source"] = {
        "run_id": "m6-demo-source",
        "manifest_path": os.path.relpath(source_manifest, normalized_dir),
        "manifest_sha256": file_sha256(str(source_manifest)),
    }
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    database_url = os.environ.get("ROADGUARD_DATABASE_URL")
    config = _demo_config()
    with tempfile.TemporaryDirectory(prefix="roadguard-m6-seed-") as temp:
        root = Path(temp)
        source_manifest = root / "source-manifest.json"
        source_manifest.write_text(
            json.dumps(
                {
                    "schema_version": "m6-demo-source/v1",
                    "area_id": DEMO_AREA_ID,
                    "fixtures": ["baseline.geojson", "candidate-normal.geojson"],
                },
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        outputs: list[dict[str, object]] = []
        for candidate_name, run_name in (
            ("candidate-normal.geojson", "pass"),
            ("candidate-fault.geojson", "validation-fault"),
            ("candidate-network-fault.geojson", "network-fault"),
        ):
            run_dir = _write_run(root, candidate_name, run_name)
            normalized_dir = run_dir / "normalized"
            normalize_run(config, run_dir, normalized_dir)
            _point_to_common_source_manifest(normalized_dir, source_manifest)
            loaded = load_normalized(normalized_dir, database_url)
            baseline_id = UUID(loaded["versions"]["baseline"]["id"])
            candidate_id = UUID(loaded["versions"]["candidate"]["id"])
            prefix = root / "artifacts" / run_name
            diff = execute_diff(
                baseline_id,
                candidate_id,
                prefix / "diff",
                settings=DiffSettings(**config.diff.model_dump()),
                database_url=database_url,
            )
            diff_id = UUID(diff["id"])
            validation = execute_validation(
                baseline_id,
                candidate_id,
                prefix / "validation",
                settings=ValidationSettings.from_mapping(config.validation.model_dump()),
                database_url=database_url,
                diff_run_id=diff_id,
            )
            graph = execute_graph_analysis(
                baseline_id,
                candidate_id,
                prefix / "graph",
                settings=GraphSettings.from_mapping(config.graph.model_dump()),
                database_url=database_url,
                diff_run_id=diff_id,
            )
            gate = execute_gate(
                UUID(validation["id"]),
                UUID(graph["id"]),
                prefix / "gate",
                settings=GateSettings.from_mapping(config.gate.model_dump()),
                database_url=database_url,
            )
            outputs.append(
                {
                    "name": run_name,
                    "run_id": gate["id"],
                    "status": gate["status"],
                    "baseline_version_id": str(baseline_id),
                    "candidate_version_id": str(candidate_id),
                }
            )
    print(json.dumps({"area_id": DEMO_AREA_ID, "runs": outputs}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
