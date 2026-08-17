"""Deterministic M4 PASS/WARN/FAIL aggregation."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, replace
from typing import Any, Literal

from roadguard.gate.dispositions import GateDisposition, GateDispositionDocument

GATE_ENGINE_VERSION = "m8-gate/v2"
GateStatus = Literal["PASS", "WARN", "FAIL"]


@dataclass(frozen=True)
class GateSettings:
    fail_on_validation_error: bool = True
    fail_on_graph_error: bool = True
    warn_on_validation_warning: bool = True
    warn_on_graph_warning: bool = True
    dispositions: tuple[GateDisposition, ...] = ()
    disposition_document_sha256: str | None = None
    disposition_baseline_version_id: str | None = None
    disposition_candidate_version_id: str | None = None

    @classmethod
    def from_mapping(cls, value: dict[str, Any]) -> GateSettings:
        payload = dict(value)
        raw_dispositions = payload.pop("dispositions", ())
        payload["dispositions"] = tuple(
            item if isinstance(item, GateDisposition) else GateDisposition.from_mapping(dict(item))
            for item in raw_dispositions
        )
        return cls(**payload)

    def with_disposition_document(self, document: GateDispositionDocument) -> GateSettings:
        return replace(
            self,
            dispositions=document.dispositions,
            disposition_document_sha256=document.file_sha256,
            disposition_baseline_version_id=str(document.baseline_version_id),
            disposition_candidate_version_id=str(document.candidate_version_id),
        )

    def contract_dict(self) -> dict[str, Any]:
        return {
            "engine_version": GATE_ENGINE_VERSION,
            "settings": {
                "fail_on_validation_error": self.fail_on_validation_error,
                "fail_on_graph_error": self.fail_on_graph_error,
                "warn_on_validation_warning": self.warn_on_validation_warning,
                "warn_on_graph_warning": self.warn_on_graph_warning,
                "dispositions": [item.contract_dict() for item in self.dispositions],
                "disposition_document_sha256": self.disposition_document_sha256,
                "disposition_baseline_version_id": self.disposition_baseline_version_id,
                "disposition_candidate_version_id": self.disposition_candidate_version_id,
            },
        }

    def sha256(self) -> str:
        payload = json.dumps(self.contract_dict(), sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True)
class GateFinding:
    stage: Literal["validation", "graph"]
    rule_id: str
    severity: Literal["error", "warning"]
    count: int


@dataclass(frozen=True)
class GateDecision:
    status: GateStatus
    settings: GateSettings
    settings_sha256: str
    triggered_rules: tuple[dict[str, Any], ...]
    summary: dict[str, Any]
    applied_dispositions: tuple[dict[str, Any], ...] = ()


def evaluate_gate(
    findings: tuple[GateFinding, ...], settings: GateSettings | None = None
) -> GateDecision:
    """Aggregate persisted validation and graph findings without recomputing them."""
    active = settings or GateSettings()
    triggered: list[dict[str, Any]] = []
    actions: list[GateStatus] = []
    for finding in sorted(
        findings, key=lambda item: (item.stage, item.rule_id, item.severity, item.count)
    ):
        action: GateStatus | None = None
        if finding.severity == "error":
            should_fail = (
                active.fail_on_validation_error
                if finding.stage == "validation"
                else active.fail_on_graph_error
            )
            if should_fail:
                action = "FAIL"
        else:
            should_warn = (
                active.warn_on_validation_warning
                if finding.stage == "validation"
                else active.warn_on_graph_warning
            )
            if should_warn:
                action = "WARN"
        if action is not None:
            actions.append(action)
            triggered.append(
                {
                    "stage": finding.stage,
                    "rule_id": finding.rule_id,
                    "severity": finding.severity,
                    "count": finding.count,
                    "action": action,
                }
            )
    status: GateStatus = "FAIL" if "FAIL" in actions else "WARN" if "WARN" in actions else "PASS"
    stage_counts: Counter[str] = Counter()
    severity_counts: Counter[str] = Counter()
    for finding in findings:
        stage_counts[finding.stage] += finding.count
        severity_counts[finding.severity] += finding.count
    summary = {
        "status": status,
        "finding_count": sum(finding.count for finding in findings),
        "triggered_rule_count": len(triggered),
        "stage_counts": dict(sorted(stage_counts.items())),
        "severity_counts": dict(sorted(severity_counts.items())),
    }
    return GateDecision(
        status=status,
        settings=active,
        settings_sha256=active.sha256(),
        triggered_rules=tuple(triggered),
        summary=summary,
    )
