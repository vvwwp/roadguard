"""Auditable issue-level dispositions for release-gate aggregation."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast
from uuid import UUID

from roadguard.errors import ContractError

DispositionAction = Literal["waive", "downgrade_to_warning"]
DispositionStage = Literal["validation", "graph"]
DISPOSITION_SCHEMA_VERSION = "roadguard-gate-dispositions/v1"


def _canonical_sha256(value: dict[str, Any]) -> str:
    payload = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True)
class GateDisposition:
    stage: DispositionStage
    issue_id: UUID
    rule_id: str
    feature_source_ids: tuple[str, ...]
    action: DispositionAction
    reason: str
    identity_sha256: str

    def identity_payload(self) -> dict[str, Any]:
        return {
            "stage": self.stage,
            "issue_id": str(self.issue_id),
            "rule_id": self.rule_id,
            "feature_source_ids": list(self.feature_source_ids),
            "action": self.action,
            "reason": self.reason,
        }

    def contract_dict(self) -> dict[str, Any]:
        return {**self.identity_payload(), "identity_sha256": self.identity_sha256}

    @classmethod
    def from_mapping(cls, value: dict[str, Any]) -> GateDisposition:
        expected_keys = {
            "stage",
            "issue_id",
            "rule_id",
            "feature_source_ids",
            "action",
            "reason",
            "identity_sha256",
        }
        if set(value) != expected_keys:
            raise ContractError("disposition fields do not match the v1 contract")
        stage = str(value["stage"])
        action = str(value["action"])
        if stage not in {"validation", "graph"}:
            raise ContractError(f"unsupported disposition stage: {stage}")
        if action not in {"waive", "downgrade_to_warning"}:
            raise ContractError(f"unsupported disposition action: {action}")
        rule_id = str(value["rule_id"]).strip()
        reason = str(value["reason"]).strip()
        raw_sources = value["feature_source_ids"]
        if not rule_id or len(reason) < 10:
            raise ContractError("disposition rule_id and a specific reason are required")
        if not isinstance(raw_sources, list) or not all(
            isinstance(item, str) and item for item in raw_sources
        ):
            raise ContractError("disposition feature_source_ids must be a string list")
        sources = tuple(sorted(set(raw_sources)))
        if list(sources) != raw_sources:
            raise ContractError("disposition feature_source_ids must be sorted and unique")
        try:
            issue_id = UUID(str(value["issue_id"]))
        except ValueError as exc:
            raise ContractError("disposition issue_id must be a UUID") from exc
        disposition = cls(
            stage=cast(DispositionStage, stage),
            issue_id=issue_id,
            rule_id=rule_id,
            feature_source_ids=sources,
            action=cast(DispositionAction, action),
            reason=reason,
            identity_sha256=str(value["identity_sha256"]),
        )
        expected_identity = _canonical_sha256(disposition.identity_payload())
        if disposition.identity_sha256 != expected_identity:
            raise ContractError(
                f"disposition identity_sha256 mismatch for issue {disposition.issue_id}"
            )
        return disposition


@dataclass(frozen=True)
class GateDispositionDocument:
    baseline_version_id: UUID
    candidate_version_id: UUID
    dispositions: tuple[GateDisposition, ...]
    file_sha256: str


def load_disposition_document(path: Path) -> GateDispositionDocument:
    try:
        raw_bytes = path.read_bytes()
        payload = json.loads(raw_bytes)
    except (OSError, ValueError) as exc:
        raise ContractError(f"cannot read disposition document {path}: {exc}") from exc
    if not isinstance(payload, dict) or set(payload) != {
        "schema_version",
        "baseline_version_id",
        "candidate_version_id",
        "dispositions",
    }:
        raise ContractError("disposition document fields do not match the v1 contract")
    if payload["schema_version"] != DISPOSITION_SCHEMA_VERSION:
        raise ContractError("unsupported disposition document schema_version")
    raw_dispositions = payload["dispositions"]
    if not isinstance(raw_dispositions, list) or not raw_dispositions:
        raise ContractError("disposition document must contain at least one disposition")
    try:
        baseline_id = UUID(str(payload["baseline_version_id"]))
        candidate_id = UUID(str(payload["candidate_version_id"]))
    except ValueError as exc:
        raise ContractError("disposition version ids must be UUIDs") from exc
    dispositions = tuple(
        GateDisposition.from_mapping(item) for item in raw_dispositions if isinstance(item, dict)
    )
    if len(dispositions) != len(raw_dispositions):
        raise ContractError("every disposition must be a JSON object")
    keys = [(item.stage, item.issue_id) for item in dispositions]
    if len(set(keys)) != len(keys):
        raise ContractError("disposition issue ids must be unique per stage")
    return GateDispositionDocument(
        baseline_version_id=baseline_id,
        candidate_version_id=candidate_id,
        dispositions=dispositions,
        file_sha256=hashlib.sha256(raw_bytes).hexdigest(),
    )
