"""PostGIS-backed M4 gate aggregation and artifact export."""

from __future__ import annotations

import json
import shutil
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal, cast
from uuid import UUID, uuid5

from sqlalchemy import insert, select
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError

from roadguard.build import build_identity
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


@dataclass(frozen=True)
class _PersistedIssue:
    stage: Literal["validation", "graph"]
    issue_id: UUID
    rule_id: str
    severity: Literal["error", "warning"]
    feature_source_ids: tuple[str, ...]


def gate_result_id(validation_run_id: UUID, graph_run_id: UUID, settings_sha256: str) -> UUID:
    return uuid5(GATE_RESULT_NAMESPACE, f"{validation_run_id}|{graph_run_id}|{settings_sha256}")


def _load_findings(
    connection: Connection,
    validation_run_id: UUID,
    graph_run_id: UUID,
    settings: GateSettings,
) -> tuple[tuple[GateFinding, ...], UUID, UUID, dict[str, Any]]:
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
    persisted_issues: list[_PersistedIssue] = []
    validation_rows = connection.execute(
        select(
            ValidationIssue.id,
            ValidationIssue.rule_id,
            ValidationIssue.severity,
            ValidationIssue.feature_source_ids,
        ).where(ValidationIssue.validation_run_id == validation_run_id)
    ).mappings()
    graph_rows = connection.execute(
        select(
            GraphIssue.id,
            GraphIssue.rule_id,
            GraphIssue.severity,
            GraphIssue.feature_source_ids,
        ).where(GraphIssue.graph_run_id == graph_run_id)
    ).mappings()
    for stage, rows in (("validation", validation_rows), ("graph", graph_rows)):
        for row in rows:
            severity = str(row["severity"])
            if severity not in {"error", "warning"}:
                raise ReproducibilityError(f"unsupported persisted issue severity: {severity}")
            persisted_issues.append(
                _PersistedIssue(
                    stage=cast(Any, stage),
                    issue_id=row["id"],
                    rule_id=str(row["rule_id"]),
                    severity=cast(Any, severity),
                    feature_source_ids=tuple(
                        sorted(str(item) for item in row["feature_source_ids"])
                    ),
                )
            )

    baseline_id = validation["baseline_version_id"]
    candidate_id = validation["candidate_version_id"]
    if settings.dispositions:
        if settings.disposition_baseline_version_id != str(
            baseline_id
        ) or settings.disposition_candidate_version_id != str(candidate_id):
            raise ContractError("disposition document version pair does not match the gate runs")
    disposition_by_issue = {(item.stage, item.issue_id): item for item in settings.dispositions}
    matched_dispositions: set[tuple[str, UUID]] = set()
    effective_counter: Counter[tuple[str, str, str]] = Counter()
    applied: list[dict[str, Any]] = []
    raw_stage_counts: Counter[str] = Counter()
    raw_severity_counts: Counter[str] = Counter()
    waived_count = 0
    downgraded_count = 0
    for issue in persisted_issues:
        raw_stage_counts[issue.stage] += 1
        raw_severity_counts[issue.severity] += 1
        disposition = disposition_by_issue.get((issue.stage, issue.issue_id))
        effective_severity = issue.severity
        if disposition is not None:
            if (
                disposition.rule_id != issue.rule_id
                or disposition.feature_source_ids != issue.feature_source_ids
            ):
                raise ContractError(
                    f"disposition evidence mismatch for {issue.stage} issue {issue.issue_id}"
                )
            matched_dispositions.add((issue.stage, issue.issue_id))
            applied.append(disposition.contract_dict())
            if disposition.action == "waive":
                waived_count += 1
                continue
            if issue.severity == "error":
                effective_severity = "warning"
                downgraded_count += 1
        effective_counter[(issue.stage, issue.rule_id, effective_severity)] += 1
    unmatched = set(disposition_by_issue) - matched_dispositions
    if unmatched:
        details = ", ".join(f"{stage}:{issue_id}" for stage, issue_id in sorted(unmatched))
        raise ContractError(f"disposition issues were not found in the referenced runs: {details}")
    findings = tuple(
        GateFinding(
            stage=cast(Any, stage),
            rule_id=rule_id,
            severity=cast(Any, severity),
            count=count,
        )
        for (stage, rule_id, severity), count in sorted(effective_counter.items())
    )
    audit = {
        "raw_finding_count": len(persisted_issues),
        "raw_stage_counts": dict(sorted(raw_stage_counts.items())),
        "raw_severity_counts": dict(sorted(raw_severity_counts.items())),
        "disposition_count": len(applied),
        "waived_finding_count": waived_count,
        "downgraded_finding_count": downgraded_count,
        "applied_dispositions": sorted(
            applied, key=lambda item: (str(item["stage"]), str(item["issue_id"]))
        ),
    }
    return (
        findings,
        baseline_id,
        candidate_id,
        audit,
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
        "applied_dispositions": list(decision.applied_dispositions),
    }
    _write_json(target / "gate.json", gate_document)
    _write_json(
        target / "manifest.json",
        {
            "schema_version": GATE_SCHEMA_VERSION,
            "build": build_identity(),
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
        active_settings = settings or GateSettings()
        with engine.connect() as connection:
            findings, baseline_id, candidate_id, audit = _load_findings(
                connection, validation_run_id, graph_run_id, active_settings
            )
        evaluated = evaluate_gate(findings, active_settings)
        decision = replace(
            evaluated,
            summary={
                **evaluated.summary,
                **{key: value for key, value in audit.items() if key != "applied_dispositions"},
            },
            applied_dispositions=tuple(audit["applied_dispositions"]),
        )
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
