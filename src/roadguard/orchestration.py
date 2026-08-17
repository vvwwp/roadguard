"""M8 end-to-end pipeline orchestration."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any
from uuid import UUID

from roadguard.build import build_identity
from roadguard.canonical import file_sha256
from roadguard.config import M0Config
from roadguard.diff import DiffSettings, execute_diff
from roadguard.errors import ContractError, ReproducibilityError
from roadguard.gate import GateSettings, execute_gate
from roadguard.gate.dispositions import GateDispositionDocument
from roadguard.graph import GraphSettings, execute_graph_analysis
from roadguard.storage import load_normalized
from roadguard.validation import ValidationSettings, execute_validation

PIPELINE_SCHEMA_VERSION = "roadguard-pipeline/v1"


def _config_sha256(config: M0Config) -> str:
    encoded = json.dumps(
        config.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


def _resolve_versions(
    baseline_version_id: UUID | None,
    candidate_version_id: UUID | None,
    normalized_dir: Path | None,
    database_url: str | None,
) -> tuple[UUID, UUID, dict[str, Any] | None]:
    using_ids = baseline_version_id is not None or candidate_version_id is not None
    if normalized_dir is not None and using_ids:
        raise ContractError("use either --normalized-dir or an explicit version pair")
    if normalized_dir is not None:
        loaded = load_normalized(normalized_dir, database_url)
        return (
            UUID(str(loaded["versions"]["baseline"]["id"])),
            UUID(str(loaded["versions"]["candidate"]["id"])),
            loaded,
        )
    if baseline_version_id is None or candidate_version_id is None:
        raise ContractError("both --baseline-version-id and --candidate-version-id are required")
    return baseline_version_id, candidate_version_id, None


def run_pipeline(
    out_dir: Path,
    *,
    config: M0Config,
    baseline_version_id: UUID | None = None,
    candidate_version_id: UUID | None = None,
    normalized_dir: Path | None = None,
    disposition_document: GateDispositionDocument | None = None,
    database_url: str | None = None,
) -> dict[str, Any]:
    """Run diff, validation, graph analysis, and gate as one auditable operation."""
    if out_dir.exists():
        raise ReproducibilityError(f"pipeline output directory already exists: {out_dir}")
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    partial = out_dir.parent / f".{out_dir.name}.partial"
    if partial.exists():
        shutil.rmtree(partial)
    partial.mkdir()
    try:
        baseline_id, candidate_id, loaded = _resolve_versions(
            baseline_version_id,
            candidate_version_id,
            normalized_dir,
            database_url,
        )
        diff = execute_diff(
            baseline_id,
            candidate_id,
            partial / "diff",
            settings=DiffSettings(**config.diff.model_dump()),
            database_url=database_url,
        )
        diff_id = UUID(str(diff["id"]))
        validation = execute_validation(
            baseline_id,
            candidate_id,
            partial / "validation",
            settings=ValidationSettings.from_mapping(config.validation.model_dump()),
            database_url=database_url,
            diff_run_id=diff_id,
        )
        graph = execute_graph_analysis(
            baseline_id,
            candidate_id,
            partial / "graph",
            settings=GraphSettings.from_mapping(config.graph.model_dump()),
            database_url=database_url,
            diff_run_id=diff_id,
        )
        gate_settings = GateSettings.from_mapping(config.gate.model_dump())
        if disposition_document is not None:
            gate_settings = gate_settings.with_disposition_document(disposition_document)
        gate = execute_gate(
            UUID(str(validation["id"])),
            UUID(str(graph["id"])),
            partial / "gate",
            settings=gate_settings,
            database_url=database_url,
        )
        result = {
            "schema_version": PIPELINE_SCHEMA_VERSION,
            "baseline_version_id": str(baseline_id),
            "candidate_version_id": str(candidate_id),
            "loaded_normalized_input": loaded,
            "config_sha256": _config_sha256(config),
            "build": build_identity(),
            "runs": {
                "diff": diff["id"],
                "validation": validation["id"],
                "graph": graph["id"],
                "gate": gate["id"],
            },
            "status": gate["status"],
            "stage_manifests": {
                stage: {
                    "path": f"{stage}/manifest.json",
                    "sha256": file_sha256(str(partial / stage / "manifest.json")),
                }
                for stage in ("diff", "validation", "graph", "gate")
            },
        }
        (partial / "manifest.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        partial.rename(out_dir)
        return {**result, "out_dir": str(out_dir)}
    except Exception:
        shutil.rmtree(partial, ignore_errors=True)
        raise
