import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from roadguard.cli import app
from roadguard.errors import ContractError, ReproducibilityError
from roadguard.reporting import build_review_template, evaluate_review_documents

runner = CliRunner()


def _issue(
    issue_id: str,
    rule_id: str,
    *,
    severity: str = "warning",
    source_ids: list[str] | None = None,
) -> dict[str, object]:
    return {
        "issue_id": issue_id,
        "rule_id": rule_id,
        "severity": severity,
        "feature_source_ids": source_ids or [],
        "message": "review this finding",
        "actual": {},
        "expected": {},
        "evidence": {},
        "evidence_geometry_wkb_hex": None,
    }


def _write_issues(path: Path, issues: list[dict[str, object]]) -> None:
    path.write_text(json.dumps(issues), encoding="utf-8")


def _complete(
    template_path: Path,
    output_path: Path,
    *,
    labels: dict[str, str],
    seconds: float,
) -> None:
    document = json.loads(template_path.read_text(encoding="utf-8"))
    for item in document["labels"]:
        item["label"] = labels[item["issue_id"]]
        item["rationale"] = f"Independent evidence review for {item['issue_id']}"
        item["review_seconds"] = seconds
    output_path.write_text(json.dumps(document), encoding="utf-8")


def test_review_template_freezes_issue_identity_and_rejects_overwrite(tmp_path: Path) -> None:
    validation_path = tmp_path / "validation.json"
    graph_path = tmp_path / "graph.json"
    output_path = tmp_path / "reviewer-a.json"
    _write_issues(
        validation_path,
        [
            _issue(
                "11111111-1111-4111-8111-111111111111",
                "RG004_LENGTH_OUTLIER",
                source_ids=["way/1"],
            )
        ],
    )
    _write_issues(
        graph_path,
        [
            _issue(
                "22222222-2222-4222-8222-222222222222",
                "RG304_SAMPLE_MAPPING_LOSS",
            )
        ],
    )

    result = build_review_template(
        output_path,
        study="m9-demo",
        reviewer_id="reviewer-a",
        issue_files={"validation": validation_path, "graph": graph_path},
    )

    assert [item["stage"] for item in result["labels"]] == ["graph", "validation"]
    assert all(item["label"] is None for item in result["labels"])
    assert result["source_issue_files"]["validation"]["issue_count"] == 1
    assert len(result["source_issue_files"]["validation"]["sha256"]) == 64
    with pytest.raises(ReproducibilityError, match="already exists"):
        build_review_template(
            output_path,
            study="m9-demo",
            reviewer_id="reviewer-a",
            issue_files={"validation": validation_path},
        )


def test_review_evaluation_reports_agreement_disagreement_and_time(tmp_path: Path) -> None:
    issues_path = tmp_path / "issues.json"
    ids = (
        "11111111-1111-4111-8111-111111111111",
        "22222222-2222-4222-8222-222222222222",
    )
    _write_issues(
        issues_path,
        [
            _issue(ids[0], "RG004_LENGTH_OUTLIER", source_ids=["way/1"]),
            _issue(ids[1], "RG202_NEAR_MISS_ENDPOINT", source_ids=["way/2", "way/3"]),
        ],
    )
    template_a = tmp_path / "template-a.json"
    template_b = tmp_path / "template-b.json"
    build_review_template(
        template_a,
        study="m9-demo",
        reviewer_id="reviewer-a",
        issue_files={"validation": issues_path},
    )
    build_review_template(
        template_b,
        study="m9-demo",
        reviewer_id="reviewer-b",
        issue_files={"validation": issues_path},
    )
    review_a = tmp_path / "review-a.json"
    review_b = tmp_path / "review-b.json"
    _complete(
        template_a,
        review_a,
        labels={
            ids[0]: "confirmed_regression",
            ids[1]: "insufficient_information",
        },
        seconds=20,
    )
    _complete(
        template_b,
        review_b,
        labels={
            ids[0]: "confirmed_regression",
            ids[1]: "legitimate_edit",
        },
        seconds=40,
    )

    result = evaluate_review_documents([review_a, review_b], tmp_path / "evaluation")
    report = json.loads(
        (tmp_path / "evaluation" / "review-evaluation.json").read_text(encoding="utf-8")
    )

    assert result["summary"]["reviewer_count"] == 2
    assert report["summary"] == {
        "confirmed_regression_share_all_consensus": 1.0,
        "confirmed_regression_share_decisive_consensus": 1.0,
        "consensus_label_counts": {
            "algorithm_artifact": 0,
            "baseline_existing_issue": 0,
            "confirmed_regression": 1,
            "insufficient_information": 0,
            "legitimate_edit": 0,
        },
        "decisive_consensus_count": 1,
        "decisive_consensus_rate": 1.0,
        "disagreement_count": 1,
        "exact_agreement_rate": 0.5,
        "fully_reviewed_issue_count": 2,
        "missing_review_count": 0,
        "review_assignment_count": 4,
        "review_time": {
            "median_seconds": 30.0,
            "recorded_assignment_count": 4,
            "total_seconds": 120.0,
        },
        "reviewer_count": 2,
        "unanimous_issue_count": 1,
        "unique_issue_count": 2,
    }
    assert report["disagreements"][0]["rule_id"] == "RG202_NEAR_MISS_ENDPOINT"
    assert "Recall is not estimated" in (
        tmp_path / "evaluation" / "review-evaluation.md"
    ).read_text(encoding="utf-8")


def test_review_evaluation_rejects_incomplete_and_mismatched_labels(tmp_path: Path) -> None:
    issues_path = tmp_path / "issues.json"
    issue_id = "11111111-1111-4111-8111-111111111111"
    _write_issues(
        issues_path,
        [_issue(issue_id, "RG004_LENGTH_OUTLIER", source_ids=["way/1"])],
    )
    incomplete = tmp_path / "incomplete.json"
    build_review_template(
        incomplete,
        study="m9-demo",
        reviewer_id="reviewer-a",
        issue_files={"validation": issues_path},
    )
    with pytest.raises(ContractError, match="incomplete or unsupported"):
        evaluate_review_documents([incomplete], tmp_path / "incomplete-output")

    completed_a = tmp_path / "completed-a.json"
    completed_b = tmp_path / "completed-b.json"
    _complete(
        incomplete,
        completed_a,
        labels={issue_id: "confirmed_regression"},
        seconds=10,
    )
    tampered = json.loads(completed_a.read_text(encoding="utf-8"))
    tampered["reviewer_id"] = "reviewer-b"
    tampered["labels"][0]["feature_source_ids"] = ["way/other"]
    completed_b.write_text(json.dumps(tampered), encoding="utf-8")

    with pytest.raises(ContractError, match="evidence identity mismatch"):
        evaluate_review_documents([completed_a, completed_b], tmp_path / "tampered-output")


def test_review_evaluation_exposes_missing_reviewer_coverage(tmp_path: Path) -> None:
    full_issues = tmp_path / "full-issues.json"
    partial_issues = tmp_path / "partial-issues.json"
    ids = (
        "11111111-1111-4111-8111-111111111111",
        "22222222-2222-4222-8222-222222222222",
    )
    first = _issue(ids[0], "RG004_LENGTH_OUTLIER", source_ids=["way/1"])
    second = _issue(ids[1], "RG202_NEAR_MISS_ENDPOINT", source_ids=["way/2", "way/3"])
    _write_issues(full_issues, [first, second])
    _write_issues(partial_issues, [first])
    template_a = tmp_path / "template-a.json"
    template_b = tmp_path / "template-b.json"
    build_review_template(
        template_a,
        study="m9-demo",
        reviewer_id="reviewer-a",
        issue_files={"validation": full_issues},
    )
    build_review_template(
        template_b,
        study="m9-demo",
        reviewer_id="reviewer-b",
        issue_files={"validation": partial_issues},
    )
    review_a = tmp_path / "review-a.json"
    review_b = tmp_path / "review-b.json"
    _complete(
        template_a,
        review_a,
        labels={ids[0]: "confirmed_regression", ids[1]: "legitimate_edit"},
        seconds=10,
    )
    _complete(
        template_b,
        review_b,
        labels={ids[0]: "confirmed_regression"},
        seconds=10,
    )

    evaluate_review_documents([review_a, review_b], tmp_path / "missing-output")
    report = json.loads(
        (tmp_path / "missing-output" / "review-evaluation.json").read_text(encoding="utf-8")
    )

    assert report["summary"]["missing_review_count"] == 1
    assert report["summary"]["fully_reviewed_issue_count"] == 1
    assert report["missing_reviews"] == [
        {
            "issue_id": ids[1],
            "missing_reviewer_ids": ["reviewer-b"],
            "rule_id": "RG202_NEAR_MISS_ENDPOINT",
            "stage": "validation",
        }
    ]


def test_review_cli_builds_template_and_evaluation(tmp_path: Path) -> None:
    issues_path = tmp_path / "issues.json"
    issue_id = "11111111-1111-4111-8111-111111111111"
    _write_issues(
        issues_path,
        [_issue(issue_id, "RG004_LENGTH_OUTLIER", source_ids=["way/1"])],
    )
    review_path = tmp_path / "review.json"
    template = runner.invoke(
        app,
        [
            "review-template",
            "--study",
            "m9-demo",
            "--reviewer-id",
            "reviewer-a",
            "--validation-issues",
            str(issues_path),
            "--out",
            str(review_path),
        ],
    )
    assert template.exit_code == 0
    assert "1 labels to complete" in template.stdout
    completed = json.loads(review_path.read_text(encoding="utf-8"))
    completed["labels"][0].update(
        {
            "label": "confirmed_regression",
            "rationale": "Independent evidence confirms this candidate regression",
            "review_seconds": 15,
        }
    )
    review_path.write_text(json.dumps(completed), encoding="utf-8")

    out_dir = tmp_path / "evaluation"
    evaluation = runner.invoke(
        app,
        [
            "evaluate-reviews",
            "--review",
            str(review_path),
            "--out-dir",
            str(out_dir),
        ],
    )
    assert evaluation.exit_code == 0
    assert (out_dir / "review-evaluation.json").exists()
