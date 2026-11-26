from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from runpy import run_path

import pytest

from before_care.generator.fhir import BASE

STUDY = run_path(str(Path(__file__).resolve().parents[2] / "evaluation/prepare_pas_cases.py"))
exchange_candidates = STUDY["exchange_candidates"]
study_patient = STUDY["study_patient"]
ASSEMBLED = datetime(2026, 1, 3, 12, 3, tzinfo=UTC)


def entry(kind: str, key: str, **fields: object) -> dict:
    return {
        "fullUrl": f"{BASE}/{kind}/{key}",
        "resource": {"resourceType": kind, "id": key, **fields},
    }


@pytest.fixture
def authorization() -> dict:
    return {
        "resourceType": "Bundle",
        "type": "collection",
        "entry": [
            entry(
                "Claim",
                "SYN-AUTH",
                use="preauthorization",
                identifier=[{"value": "synthetic-draft"}],
                patient={"reference": "Patient/SYN-SUBJECT"},
                item=[
                    {
                        "productOrService": {
                            "coding": [
                                {
                                    "system": "https://before-care.invalid/codes",
                                    "code": "PROC-LUMBAR-MBB",
                                },
                            ]
                        }
                    }
                ],
            ),
            entry(
                "ClaimResponse",
                "SYN-REPLY",
                use="preauthorization",
                identifier=[{"value": "synthetic-receipt"}],
                patient={"reference": "Patient/SYN-SUBJECT"},
                request={"reference": "Claim/SYN-AUTH"},
            ),
            entry("Patient", "SYN-SUBJECT", identifier=[{"value": "synthetic-subject"}]),
            entry("Organization", "SYN-ORG", name="Synthetic Organization"),
        ],
    }


def test_pas_study_preserves_source_fields_and_leaves_missing_values_absent(
    authorization: dict,
) -> None:
    original = deepcopy(authorization)
    request, response = exchange_candidates(authorization, assembled_at=ASSEMBLED)
    assert authorization == original
    assert request["entry"][0] == response["entry"][1]
    assert response["entry"][0]["resource"]["request"] == {"reference": "Claim/SYN-AUTH"}
    assert [row["fullUrl"] for row in request["entry"]] == [
        row["fullUrl"] for row in (original["entry"][0], *original["entry"][2:])
    ]
    assert request["entry"][0]["resource"]["item"] == original["entry"][0]["resource"]["item"]
    assert request["entry"][2] == original["entry"][3]
    for patient in (request["entry"][1]["resource"], study_patient(authorization)):
        assert not {"name", "birthDate", "gender"} & patient.keys()
    assert request["timestamp"] == response["timestamp"] == ASSEMBLED.isoformat()
    assert "timestamp" not in authorization


def test_pas_study_retains_demographics_and_records_actual_assembly_time(
    authorization: dict,
) -> None:
    patient = authorization["entry"][2]["resource"]
    patient["gender"] = "unknown"
    patient["name"] = [{"family": "Synthetic"}]
    authorization["timestamp"] = "2026-01-02T10:15:00Z"
    request, response = exchange_candidates(authorization, assembled_at=ASSEMBLED)
    assert request["timestamp"] == response["timestamp"] == ASSEMBLED.isoformat()
    assert authorization["timestamp"] == "2026-01-02T10:15:00Z"
    with pytest.raises(ValueError, match="assembly timestamp requires a time zone"):
        exchange_candidates(authorization, assembled_at=ASSEMBLED.replace(tzinfo=None))
    assert request["entry"][1]["resource"]["name"] == patient["name"]
    assert study_patient(authorization)["gender"] == "unknown"


def test_pas_study_rejects_mismatched_pair_and_posted_claim(authorization: dict) -> None:
    wrong_patient = deepcopy(authorization)
    wrong_patient["entry"].append(entry("Patient", "SYN-OTHER"))
    wrong_patient["entry"][1]["resource"]["patient"] = {"reference": "Patient/SYN-OTHER"}
    with pytest.raises(ValueError, match="share the source beneficiary"):
        exchange_candidates(wrong_patient, assembled_at=ASSEMBLED)
    wrong_target = deepcopy(authorization)
    wrong_target["entry"][1]["resource"]["request"] = {"reference": "Patient/SYN-SUBJECT"}
    with pytest.raises(ValueError, match="original authorization Claim"):
        exchange_candidates(wrong_target, assembled_at=ASSEMBLED)
    authorization["entry"].append(entry("Claim", "SYN-POSTED", use="claim"))
    with pytest.raises(ValueError, match="before posted adjudication"):
        exchange_candidates(authorization, assembled_at=ASSEMBLED)
