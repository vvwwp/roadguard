"""PostGIS-backed M4 gate aggregation and artifact export."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid5

from sqlalchemy import func, insert, select
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError

from roadguard.canonical import file_sha256
from roadguard.errors import ContractError, ReproducibilityError, StorageError
from roadguard.gate.engine import (
    GATE_ENGINE_VERSION,
    GateDecision,
    GateFinding,
    GateSettings,
    evaluate_gate,
)
from roadguard.storage.database import create_db_engine
from roadguard.storage.models import (
    GateResult,
    GraphIssue,
    GraphRun,
    ValidationIssue,
    ValidationRun,
)

GATE_SCHEMA_VERSION = "m4-gate-result/v1"
GATE_RESULT_NAMESPACE = UUID("079cb680-c28a-4141-8985-df33cdf8925d")


def gate_result_id(validation_run_id: UUID, graph_run_id: UUID, settings_sha256: str) -> UUID:
    return uuid5(GATE_RESULT_NAMESPACE, f"{validation_run_id}|{graph_run_id}|{settings_sha256}")


def _load_findings(
    connection: Connection, validation_run_id: UUID, graph_run_id: UUID
) -> tuple[tuple[GateFinding, ...], UUID, UUID]:
    validation = (
        connection.execute(
            select(
                ValidationRun.baseline_version_id,
                ValidationRun.candidate_version_id,
            ).where(ValidationRun.id == validation_run_id)
        )
        .mappings()
        .one_or_none()
    )
    graph = (
        connection.execute(
            select(GraphRun.baseline_version_id, GraphRun.candidate_version_id).where(
                GraphRun.id == graph_run_id
            )
        )
        .mappings()
        .one_or_none()
    )
    if validation is None:
        raise ContractError(f"validation run not found: {validation_run_id}")
    if graph is None:
        raise ContractError(f"graph run not found: {graph_run_id}")
    if (
        validation["baseline_version_id"] != graph["baseline_version_id"]
        or validation["candidate_version_id"] != graph["candidate_version_id"]
    ):
        raise ContractError("validation and graph runs must use the same version pair")
    findings: list[GateFinding] = []
    validation_rows = connection.execute(
        select(
            ValidationIssue.rule_id,
            ValidationIssue.severity,
            func.count().label("count"),
        )
        .where(ValidationIssue.validation_run_id == validation_run_id)
        .group_by(ValidationIssue.rule_id, ValidationIssue.severity)
    ).mappings()
    graph_rows = connection.execute(
        select(GraphIssue.rule_id, GraphIssue.severity, func.count().label("count"))
        .where(GraphIssue.graph_run_id == graph_run_id)
        .group_by(GraphIssue.rule_id, GraphIssue.severity)
    ).mappings()
    for stage, rows in (("validation", validation_rows), ("graph", graph_rows)):
        for row in rows:
            severity = str(row["severity"])
            if severity not in {"error", "warning"}:
                raise ReproducibilityError(f"unsupported persisted issue severity: {severity}")
            findings.append(
                GateFinding(
                    stage=cast(Any, stage),
                    rule_id=str(row["rule_id"]),
                    severity=cast(Any, severity),
                    count=int(row["count"]),
                )
            )
    return (
        tuple(findings),
        validation["baseline_version_id"],
        validation["candidate_version_id"],
    )


def _existing_result_matches(
    connection: Connection, result_id: UUID, decision: GateDecision
) -> bool:
    existing = (
        connection.execute(
            select(
                GateResult.settings_sha256,
                GateResult.settings,
                GateResult.status,
                GateResult.triggered_rules,
                GateResult.summary,
            ).where(GateResult.id == result_id)
        )
        .mappings()
        .one_or_none()
    )
    if existing is None:
        return False
    if (
        existing["settings_sha256"] != decision.settings_sha256
        or existing["settings"] != decision.settings.contract_dict()
        or existing["status"] != decision.status
        or existing["triggered_rules"] != list(decision.triggered_rules)
        or existing["summary"] != decision.summary
    ):
        raise ReproducibilityError(f"gate result mismatch: {result_id}")
    return True


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _write_artifacts(
    target: Path,
    result_id: UUID,
    validation_run_id: UUID,
    graph_run_id: UUID,
    baseline_id: UUID,
    candidate_id: UUID,
    decision: GateDecision,
) -> None:
    gate_document = {
        "id": str(result_id),
        "status": decision.status,
        "baseline_version_id": str(baseline_id),
        "candidate_version_id": str(candidate_id),
        "validation_run_id": str(validation_run_id),
        "graph_run_id": str(graph_run_id),
        "settings": decision.settings.contract_dict()["settings"],
        "settings_sha256": decision.settings_sha256,
        "triggered_rules": list(decision.triggered_rules),
        "summary": decision.summary,
    }
    _write_json(target / "gate.json", gate_document)
    _write_json(
        target / "manifest.json",
        {
            "schema_version": GATE_SCHEMA_VERSION,
            "gate_result_id": str(result_id),
            "validation_run_id": str(validation_run_id),
            "graph_run_id": str(graph_run_id),
            "engine_version": GATE_ENGINE_VERSION,
            "settings_sha256": decision.settings_sha256,
            "status": decision.status,
            "artifacts": {"gate.json": {"sha256": file_sha256(str(target / "gate.json"))}},
        },
    )


def execute_gate(
    validation_run_id: UUID,
    graph_run_id: UUID,
    out_dir: Path,
    *,
    settings: GateSettings | None = None,
    database_url: str | None = None,
) -> dict[str, Any]:
    """Aggregate persisted M3/M4 findings and store the release decision."""
    if out_dir.exists():
        raise ReproducibilityError(f"gate output directory already exists: {out_dir}")
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    partial = out_dir.parent / f".{out_dir.name}.partial"
    if partial.exists():
        shutil.rmtree(partial)
    partial.mkdir()
    engine = create_db_engine(database_url)
    try:
        with engine.connect() as connection:
            findings, baseline_id, candidate_id = _load_findings(
                connection, validation_run_id, graph_run_id
            )
        decision = evaluate_gate(findings, settings)
        result_id = gate_result_id(validation_run_id, graph_run_id, decision.settings_sha256)
        _write_artifacts(
            partial,
            result_id,
            validation_run_id,
            graph_run_id,
            baseline_id,
            candidate_id,
            decision,
        )
        with engine.begin() as connection:
            imported = not _existing_result_matches(connection, result_id, decision)
            if imported:
                connection.execute(
                    insert(GateResult).values(
                        id=result_id,
                        validation_run_id=validation_run_id,
                        graph_run_id=graph_run_id,
                        settings_sha256=decision.settings_sha256,
                        settings=decision.settings.contract_dict(),
                        status=decision.status,
                        triggered_rules=list(decision.triggered_rules),
                        summary=decision.summary,
                    )
                )
        partial.rename(out_dir)
        return {
            "id": str(result_id),
            "validation_run_id": str(validation_run_id),
            "graph_run_id": str(graph_run_id),
            "imported": imported,
            "out_dir": str(out_dir),
            "status": decision.status,
            "triggered_rules": list(decision.triggered_rules),
            "summary": decision.summary,
        }
    except (ContractError, ReproducibilityError):
        shutil.rmtree(partial, ignore_errors=True)
        raise
    except (OSError, SQLAlchemyError, ValueError) as exc:
        shutil.rmtree(partial, ignore_errors=True)
        raise StorageError(
            "gate execution failed; ensure M4 migrations and referenced runs are available"
        ) from exc
    except Exception:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    finally:
        engine.dispose()
