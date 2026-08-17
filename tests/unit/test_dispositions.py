import hashlib
import json
from pathlib import Path

import pytest

from roadguard.errors import ContractError
from roadguard.gate import GateSettings, load_disposition_document


def _identity(payload: dict[str, object]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _write_document(path: Path, *, reason: str = "Known baseline issue") -> None:
    disposition: dict[str, object] = {
        "stage": "validation",
        "issue_id": "284da29a-1a83-5c58-89bc-fd0e260c5efc",
        "rule_id": "RG201_DUPLICATE_SEGMENT",
        "feature_source_ids": ["way/1", "way/2"],
        "action": "downgrade_to_warning",
        "reason": reason,
    }
    disposition["identity_sha256"] = _identity(disposition)
    path.write_text(
        json.dumps(
            {
                "schema_version": "roadguard-gate-dispositions/v1",
                "baseline_version_id": "b2ade02f-aaf2-5816-b6de-dfdbe44551b4",
                "candidate_version_id": "79b7d548-793b-51c4-af47-0f3590714b37",
                "dispositions": [disposition],
            }
        ),
        encoding="utf-8",
    )


def test_disposition_document_is_hashed_and_part_of_gate_settings(tmp_path: Path) -> None:
    path = tmp_path / "dispositions.json"
    _write_document(path)

    document = load_disposition_document(path)
    settings = GateSettings().with_disposition_document(document)
    contract = settings.contract_dict()["settings"]

    assert document.dispositions[0].identity_sha256 == _identity(
        {
            "stage": "validation",
            "issue_id": "284da29a-1a83-5c58-89bc-fd0e260c5efc",
            "rule_id": "RG201_DUPLICATE_SEGMENT",
            "feature_source_ids": ["way/1", "way/2"],
            "action": "downgrade_to_warning",
            "reason": "Known baseline issue",
        }
    )
    assert contract["disposition_document_sha256"] == document.file_sha256
    assert contract["dispositions"][0]["reason"] == "Known baseline issue"


def test_disposition_document_rejects_tampered_reason(tmp_path: Path) -> None:
    path = tmp_path / "dispositions.json"
    _write_document(path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["dispositions"][0]["reason"] = "Changed without refreshing identity"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ContractError, match="identity_sha256"):
        load_disposition_document(path)
