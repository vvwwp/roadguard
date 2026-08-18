"""Independent human-review templates and M9 evaluation reports."""

from __future__ import annotations

import json
import shutil
import statistics
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast
from uuid import UUID

from roadguard.build import build_identity
from roadguard.canonical import file_sha256
from roadguard.errors import ContractError, ReproducibilityError

REVIEW_LABEL_SCHEMA_VERSION = "roadguard-m9-review-labels/v1"
REVIEW_EVALUATION_SCHEMA_VERSION = "roadguard-m9-review-evaluation/v1"
ReviewStage = Literal["validation", "graph"]
ReviewLabel = Literal[
    "confirmed_regression",
    "baseline_existing_issue",
    "legitimate_edit",
    "algorithm_artifact",
    "insufficient_information",
]
REVIEW_LABELS: tuple[ReviewLabel, ...] = (
    "confirmed_regression",
    "baseline_existing_issue",
    "legitimate_edit",
    "algorithm_artifact",
    "insufficient_information",
)


@dataclass(frozen=True)
class ReviewRecord:
    stage: ReviewStage
    issue_id: UUID
    rule_id: str
    severity: Literal["error", "warning"]
    feature_source_ids: tuple[str, ...]
    label: ReviewLabel
    rationale: str
    review_seconds: float | None

    @property
    def key(self) -> tuple[str, UUID]:
        return self.stage, self.issue_id

    @property
    def evidence_identity(self) -> tuple[str, str, tuple[str, ...]]:
        return self.rule_id, self.severity, self.feature_source_ids


@dataclass(frozen=True)
class ReviewDocument:
    study: str
    reviewer_id: str
    source_issue_files: dict[str, dict[str, Any]]
    labels: tuple[ReviewRecord, ...]
    file_sha256: str


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContractError(f"cannot read review JSON {path}: {exc}") from exc


def _load_issue_file(path: Path, stage: ReviewStage) -> tuple[list[dict[str, Any]], str]:
    value = _load_json(path)
    if not isinstance(value, list):
        raise ContractError(f"issue file must contain a JSON list: {path}")
    issues: list[dict[str, Any]] = []
    seen: set[UUID] = set()
    for raw in value:
        if not isinstance(raw, dict):
            raise ContractError(f"every issue in {path} must be an object")
        try:
            issue_id = UUID(str(raw["issue_id"]))
            rule_id = str(raw["rule_id"]).strip()
            severity = str(raw["severity"])
            source_ids = raw["feature_source_ids"]
        except (KeyError, ValueError) as exc:
            raise ContractError(f"invalid issue identity in {path}") from exc
        if issue_id in seen:
            raise ContractError(f"duplicate issue id in {path}: {issue_id}")
        if not rule_id or severity not in {"error", "warning"}:
            raise ContractError(f"invalid rule or severity for issue {issue_id}")
        if not isinstance(source_ids, list) or not all(
            isinstance(item, str) and item for item in source_ids
        ):
            raise ContractError(f"invalid feature_source_ids for issue {issue_id}")
        stable_sources = sorted(set(source_ids))
        if stable_sources != source_ids:
            raise ContractError(
                f"feature_source_ids must be sorted and unique for issue {issue_id}"
            )
        seen.add(issue_id)
        issues.append(
            {
                "stage": stage,
                "issue_id": str(issue_id),
                "rule_id": rule_id,
                "severity": severity,
                "feature_source_ids": stable_sources,
                "label": None,
                "rationale": "",
                "review_seconds": None,
            }
        )
    issues.sort(key=lambda item: (item["stage"], item["rule_id"], item["issue_id"]))
    return issues, file_sha256(str(path))


def build_review_template(
    output_path: Path,
    *,
    study: str,
    reviewer_id: str,
    issue_files: Mapping[ReviewStage, Path],
) -> dict[str, Any]:
    """Create an incomplete independent-review document from exported stage issues."""
    if output_path.exists():
        raise ReproducibilityError(f"review template already exists: {output_path}")
    active_study = study.strip()
    active_reviewer = reviewer_id.strip()
    if not active_study or not active_reviewer:
        raise ContractError("study and reviewer_id are required")
    if not issue_files:
        raise ContractError("at least one validation or graph issue file is required")
    labels: list[dict[str, Any]] = []
    source_files: dict[str, dict[str, Any]] = {}
    seen_keys: set[tuple[str, str]] = set()
    for raw_stage, path in sorted(issue_files.items()):
        stage = str(raw_stage)
        if stage not in {"validation", "graph"}:
            raise ContractError(f"unsupported review stage: {stage}")
        issues, sha256 = _load_issue_file(path, cast(ReviewStage, stage))
        for issue in issues:
            key = (stage, str(issue["issue_id"]))
            if key in seen_keys:
                raise ContractError(
                    f"duplicate review issue across inputs: {stage}:{issue['issue_id']}"
                )
            seen_keys.add(key)
        labels.extend(issues)
        source_files[stage] = {"sha256": sha256, "issue_count": len(issues)}
    labels.sort(key=lambda item: (item["stage"], item["rule_id"], item["issue_id"]))
    document = {
        "schema_version": REVIEW_LABEL_SCHEMA_VERSION,
        "study": active_study,
        "reviewer_id": active_reviewer,
        "review_mode": "independent",
        "source_issue_files": source_files,
        "labels": labels,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return document


def _parse_record(value: dict[str, Any], path: Path) -> ReviewRecord:
    expected_keys = {
        "stage",
        "issue_id",
        "rule_id",
        "severity",
        "feature_source_ids",
        "label",
        "rationale",
        "review_seconds",
    }
    if set(value) != expected_keys:
        raise ContractError(f"review label fields do not match the v1 contract in {path}")
    stage = str(value["stage"])
    severity = str(value["severity"])
    label = value["label"]
    rule_id = str(value["rule_id"]).strip()
    rationale = str(value["rationale"]).strip()
    if stage not in {"validation", "graph"}:
        raise ContractError(f"unsupported review stage in {path}: {stage}")
    if severity not in {"error", "warning"}:
        raise ContractError(f"unsupported review severity in {path}: {severity}")
    if label not in REVIEW_LABELS:
        raise ContractError(f"review label is incomplete or unsupported in {path}: {label}")
    if not rule_id or len(rationale) < 10:
        raise ContractError(f"review labels require a rule_id and specific rationale in {path}")
    source_ids = value["feature_source_ids"]
    if not isinstance(source_ids, list) or not all(
        isinstance(item, str) and item for item in source_ids
    ):
        raise ContractError(f"review feature_source_ids must be a string list in {path}")
    stable_sources = tuple(sorted(set(source_ids)))
    if list(stable_sources) != source_ids:
        raise ContractError(f"review feature_source_ids must be sorted and unique in {path}")
    try:
        issue_id = UUID(str(value["issue_id"]))
    except ValueError as exc:
        raise ContractError(f"review issue_id must be a UUID in {path}") from exc
    raw_seconds = value["review_seconds"]
    review_seconds: float | None
    if raw_seconds is None:
        review_seconds = None
    elif isinstance(raw_seconds, (int, float)) and not isinstance(raw_seconds, bool):
        review_seconds = float(raw_seconds)
        if review_seconds < 0:
            raise ContractError(f"review_seconds must be non-negative in {path}")
    else:
        raise ContractError(f"review_seconds must be numeric or null in {path}")
    return ReviewRecord(
        stage=cast(ReviewStage, stage),
        issue_id=issue_id,
        rule_id=rule_id,
        severity=cast(Any, severity),
        feature_source_ids=stable_sources,
        label=cast(ReviewLabel, label),
        rationale=rationale,
        review_seconds=review_seconds,
    )


def load_review_document(path: Path) -> ReviewDocument:
    """Load a completed independent-review document with strict identity checks."""
    payload = _load_json(path)
    expected_keys = {
        "schema_version",
        "study",
        "reviewer_id",
        "review_mode",
        "source_issue_files",
        "labels",
    }
    if not isinstance(payload, dict) or set(payload) != expected_keys:
        raise ContractError(f"review document fields do not match the v1 contract: {path}")
    if payload["schema_version"] != REVIEW_LABEL_SCHEMA_VERSION:
        raise ContractError(f"unsupported review schema_version in {path}")
    if payload["review_mode"] != "independent":
        raise ContractError(f"review_mode must be independent in {path}")
    study = str(payload["study"]).strip()
    reviewer_id = str(payload["reviewer_id"]).strip()
    if not study or not reviewer_id:
        raise ContractError(f"study and reviewer_id are required in {path}")
    source_files = payload["source_issue_files"]
    if not isinstance(source_files, dict) or not source_files:
        raise ContractError(f"source_issue_files must be a non-empty object in {path}")
    for stage, item in source_files.items():
        if stage not in {"validation", "graph"} or not isinstance(item, dict):
            raise ContractError(f"invalid source issue stage in {path}: {stage}")
        if set(item) != {"sha256", "issue_count"}:
            raise ContractError(f"invalid source issue identity in {path}: {stage}")
        if len(str(item["sha256"])) != 64 or not isinstance(item["issue_count"], int):
            raise ContractError(f"invalid source issue hash or count in {path}: {stage}")
    raw_labels = payload["labels"]
    if not isinstance(raw_labels, list) or not raw_labels:
        raise ContractError(f"review document must contain labels: {path}")
    records = tuple(_parse_record(item, path) for item in raw_labels if isinstance(item, dict))
    if len(records) != len(raw_labels):
        raise ContractError(f"every review label must be an object: {path}")
    keys = [record.key for record in records]
    if len(set(keys)) != len(keys):
        raise ContractError(f"review issue identities must be unique in {path}")
    stage_counts = Counter(record.stage for record in records)
    for stage, source in source_files.items():
        if stage_counts[stage] != source["issue_count"]:
            raise ContractError(f"source issue count does not match labels in {path}: {stage}")
    return ReviewDocument(
        study=study,
        reviewer_id=reviewer_id,
        source_issue_files=dict(source_files),
        labels=records,
        file_sha256=file_sha256(str(path)),
    )


def _label_counts(records: Sequence[ReviewRecord]) -> dict[str, int]:
    counts = Counter(record.label for record in records)
    return {label: counts.get(label, 0) for label in REVIEW_LABELS}


def _ratio(numerator: int, denominator: int) -> float | None:
    return None if denominator == 0 else numerator / denominator


def _write_markdown(path: Path, report: dict[str, Any]) -> None:
    summary = report["summary"]
    lines = [
        "# RoadGuard M9 Independent Review Evaluation",
        "",
        f"- Study: `{report['study']}`",
        f"- Reviewers: {summary['reviewer_count']}",
        f"- Unique findings: {summary['unique_issue_count']}",
        f"- Fully reviewed findings: {summary['fully_reviewed_issue_count']}",
        f"- Unanimous findings: {summary['unanimous_issue_count']}",
        f"- Exact agreement: {summary['exact_agreement_rate']}",
        "",
        "## Consensus labels",
        "",
        "| Label | Count |",
        "|---|---:|",
    ]
    lines.extend(
        f"| {label} | {summary['consensus_label_counts'][label]} |" for label in REVIEW_LABELS
    )
    lines.extend(
        [
            "",
            "## Rule coverage",
            "",
            "| Rule | Unique | Fully reviewed | Unanimous |",
            "|---|---:|---:|---:|",
        ]
    )
    lines.extend(
        f"| {rule_id} | {values['unique_issue_count']} | "
        f"{values['fully_reviewed_issue_count']} | {values['unanimous_issue_count']} |"
        for rule_id, values in report["by_rule"].items()
    )
    lines.extend(
        [
            "",
            "Recall is not estimated by this report. It requires an independently inspected "
            "negative sample or complete defect inventory, including defects that emitted no "
            "finding.",
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8")


def evaluate_review_documents(review_paths: Sequence[Path], out_dir: Path) -> dict[str, Any]:
    """Evaluate independent issue labels without claiming unavailable real-world recall."""
    if out_dir.exists():
        raise ReproducibilityError(f"review evaluation output directory already exists: {out_dir}")
    if not review_paths:
        raise ContractError("at least one completed review document is required")
    documents = tuple(load_review_document(path) for path in review_paths)
    studies = {document.study for document in documents}
    reviewers = [document.reviewer_id for document in documents]
    if len(studies) != 1:
        raise ContractError("all review documents must refer to the same study")
    if len(set(reviewers)) != len(reviewers):
        raise ContractError("reviewer_id must be unique across independent review documents")

    by_key: dict[tuple[str, UUID], list[tuple[str, ReviewRecord]]] = defaultdict(list)
    identities: dict[tuple[str, UUID], tuple[str, str, tuple[str, ...]]] = {}
    for document in documents:
        for record in document.labels:
            identity = identities.setdefault(record.key, record.evidence_identity)
            if identity != record.evidence_identity:
                raise ContractError(
                    f"review evidence identity mismatch for {record.stage}:{record.issue_id}"
                )
            by_key[record.key].append((document.reviewer_id, record))

    reviewer_count = len(documents)
    fully_reviewed_keys = {
        key for key, assignments in by_key.items() if len(assignments) == reviewer_count
    }
    unanimous_keys = {
        key for key in fully_reviewed_keys if len({record.label for _, record in by_key[key]}) == 1
    }
    consensus_records = [by_key[key][0][1] for key in sorted(unanimous_keys)]
    consensus_counts = _label_counts(consensus_records)
    decisive_consensus_count = len(consensus_records) - consensus_counts["insufficient_information"]

    by_rule_keys: dict[str, set[tuple[str, UUID]]] = defaultdict(set)
    all_records: list[ReviewRecord] = []
    for key, assignments in by_key.items():
        rule_id = assignments[0][1].rule_id
        by_rule_keys[rule_id].add(key)
        all_records.extend(record for _, record in assignments)
    by_rule: dict[str, dict[str, Any]] = {}
    for rule_id, keys in sorted(by_rule_keys.items()):
        rule_records = [record for record in all_records if record.rule_id == rule_id]
        rule_fully_reviewed = keys & fully_reviewed_keys
        rule_unanimous = keys & unanimous_keys
        rule_consensus = [by_key[key][0][1] for key in sorted(rule_unanimous)]
        by_rule[rule_id] = {
            "unique_issue_count": len(keys),
            "review_assignment_count": len(rule_records),
            "fully_reviewed_issue_count": len(rule_fully_reviewed),
            "unanimous_issue_count": len(rule_unanimous),
            "assignment_label_counts": _label_counts(rule_records),
            "consensus_label_counts": _label_counts(rule_consensus),
        }

    missing_reviews = []
    disagreements = []
    all_reviewer_ids = set(reviewers)
    for key, assignments in sorted(by_key.items()):
        present = {reviewer_id for reviewer_id, _ in assignments}
        base = assignments[0][1]
        if present != all_reviewer_ids:
            missing_reviews.append(
                {
                    "stage": base.stage,
                    "issue_id": str(base.issue_id),
                    "rule_id": base.rule_id,
                    "missing_reviewer_ids": sorted(all_reviewer_ids - present),
                }
            )
        elif key not in unanimous_keys:
            disagreements.append(
                {
                    "stage": base.stage,
                    "issue_id": str(base.issue_id),
                    "rule_id": base.rule_id,
                    "reviewer_labels": {
                        reviewer_id: record.label for reviewer_id, record in sorted(assignments)
                    },
                }
            )

    review_seconds = [
        record.review_seconds for record in all_records if record.review_seconds is not None
    ]
    timing = {
        "recorded_assignment_count": len(review_seconds),
        "total_seconds": sum(review_seconds),
        "median_seconds": statistics.median(review_seconds) if review_seconds else None,
    }
    report = {
        "schema_version": REVIEW_EVALUATION_SCHEMA_VERSION,
        "study": next(iter(studies)),
        "claim_scope": (
            "This report measures review coverage, exact agreement, classification mix, and "
            "recorded review time. Recall requires an independent negative sample or complete "
            "defect inventory and is intentionally not estimated here."
        ),
        "review_documents": [
            {
                "reviewer_id": document.reviewer_id,
                "file_sha256": document.file_sha256,
                "label_count": len(document.labels),
                "source_issue_files": document.source_issue_files,
            }
            for document in sorted(documents, key=lambda item: item.reviewer_id)
        ],
        "summary": {
            "reviewer_count": reviewer_count,
            "unique_issue_count": len(by_key),
            "review_assignment_count": len(all_records),
            "fully_reviewed_issue_count": len(fully_reviewed_keys),
            "unanimous_issue_count": len(unanimous_keys),
            "exact_agreement_rate": _ratio(len(unanimous_keys), len(fully_reviewed_keys))
            if reviewer_count >= 2
            else None,
            "consensus_label_counts": consensus_counts,
            "decisive_consensus_count": decisive_consensus_count,
            "decisive_consensus_rate": _ratio(decisive_consensus_count, len(consensus_records)),
            "confirmed_regression_share_all_consensus": _ratio(
                consensus_counts["confirmed_regression"], len(consensus_records)
            ),
            "confirmed_regression_share_decisive_consensus": _ratio(
                consensus_counts["confirmed_regression"], decisive_consensus_count
            ),
            "missing_review_count": len(missing_reviews),
            "disagreement_count": len(disagreements),
            "review_time": timing,
        },
        "by_rule": by_rule,
        "missing_reviews": missing_reviews,
        "disagreements": disagreements,
    }

    out_dir.parent.mkdir(parents=True, exist_ok=True)
    partial = out_dir.parent / f".{out_dir.name}.partial"
    if partial.exists():
        shutil.rmtree(partial)
    partial.mkdir()
    try:
        report_path = partial / "review-evaluation.json"
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        _write_markdown(partial / "review-evaluation.md", report)
        manifest = {
            "schema_version": REVIEW_EVALUATION_SCHEMA_VERSION,
            "study": report["study"],
            "build": build_identity(),
            "artifacts": {
                name: {"sha256": file_sha256(str(partial / name))}
                for name in ("review-evaluation.json", "review-evaluation.md")
            },
        }
        (partial / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        partial.rename(out_dir)
        return {**manifest, "summary": report["summary"], "out_dir": str(out_dir)}
    except Exception:
        shutil.rmtree(partial, ignore_errors=True)
        raise
