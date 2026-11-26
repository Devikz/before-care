"""Produce and check synthetic R4 collection fixtures."""

from base64 import b64encode
from collections.abc import Iterator
from typing import Any

from before_care.generator.cohort import GeneratedCase

BASE = "https://before-care.invalid/fhir"
CODES = "https://before-care.invalid/codes"


def _code(value: str) -> dict[str, object]:
    return {"coding": [{"system": CODES, "code": value}]}


def _reference(kind: str, resource_id: str) -> dict[str, str]:
    return {"reference": f"{kind}/{resource_id}"}


def create_bundle(case: GeneratedCase) -> dict[str, Any]:
    episode, coverage = case.episode, case.coverage
    patient = _reference("Patient", episode.patient_id)
    provider = _reference("Organization", coverage.payer_id)
    encounter_id = f"ENC-{episode.episode_id}"
    encounter = _reference("Encounter", encounter_id)
    resources: list[dict[str, Any]] = [
        {
            "resourceType": "Patient",
            "id": episode.patient_id,
            "active": True,
            "gender": case.patient["gender"],
            "birthDate": f"{case.patient['birth_year']}-01-01",
        },
        {
            "resourceType": "Organization",
            "id": coverage.payer_id,
            "active": True,
            "name": "Before Care Fictional Payer",
        },
        {
            "resourceType": "Coverage",
            "id": coverage.coverage_id,
            "status": "active",
            "beneficiary": patient,
            "payor": [provider],
            "period": {"start": coverage.effective_from.isoformat()},
        },
        {
            "resourceType": "Encounter",
            "id": encounter_id,
            "status": "finished",
            "class": {"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "AMB"},
            "subject": patient,
        },
        {
            "resourceType": "Condition",
            "id": f"COND-{episode.episode_id}",
            "subject": patient,
            "encounter": encounter,
            "code": _code("LUMBAR-SYMPTOM"),
        },
        {
            "resourceType": "ServiceRequest",
            "id": episode.request.request_id,
            "status": "active",
            "intent": "order",
            "code": _code(episode.request.service_id),
            "subject": patient,
            "encounter": encounter,
            "authoredOn": episode.request.ordered_at.isoformat(),
        },
    ]
    for fact in case.facts:
        candidate = fact.candidate
        if (
            candidate.fact_key in {"diagnostic_session", "ablation_session"}
            and candidate.effective_date is not None
        ):
            resources.append(
                {
                    "resourceType": "Procedure",
                    "id": f"PROC-{fact.fact_id}",
                    "status": "completed",
                    "code": _code(
                        "PROC-LUMBAR-MBB"
                        if candidate.fact_key == "diagnostic_session"
                        else "PROC-LUMBAR-RFA"
                    ),
                    "subject": patient,
                    "performedDateTime": candidate.effective_date.isoformat(),
                }
            )
        if candidate.fact_key == "relief_bps":
            if candidate.value.kind == "integer":
                reading = {"valueQuantity": {"value": candidate.value.value / 100, "unit": "%"}}
            elif candidate.value.kind == "range":
                reading = {
                    "valueRange": {
                        "low": {"value": candidate.value.lower / 100, "unit": "%"},
                        "high": {"value": candidate.value.upper / 100, "unit": "%"},
                    }
                }
            else:
                continue
            resources.append(
                {
                    "resourceType": "Observation",
                    "id": f"OBS-{fact.fact_id}",
                    "status": "final",
                    "code": _code("INDEX-RELIEF"),
                    "subject": patient,
                    **reading,
                }
            )
    visible = set(episode.documents)
    for document in case.documents:
        if document.identity not in visible:
            continue
        resources.append(
            {
                "resourceType": "DocumentReference",
                "id": document.identity.document_id,
                "status": "current",
                "subject": patient,
                "date": document.recorded_at.isoformat(),
                "content": [
                    {
                        "attachment": {
                            "contentType": "text/plain",
                            "data": b64encode(document.original_text.encode()).decode(),
                        },
                    }
                ],
            }
        )
    return {
        "resourceType": "Bundle",
        "type": "collection",
        "id": f"BUNDLE-{episode.episode_id}",
        "entry": [
            {
                "fullUrl": f"{BASE}/{resource['resourceType']}/{resource['id']}",
                "resource": resource,
            }
            for resource in resources
        ],
    }


def _references(node: Any) -> Iterator[str]:
    if isinstance(node, list):
        for item in node:
            yield from _references(item)
    elif isinstance(node, dict):
        ref = node.get("reference")
        if isinstance(ref, str):
            yield ref
        for value in node.values():
            yield from _references(value)


def validate_fixture(bundle: dict[str, Any]) -> None:
    if bundle.get("resourceType") != "Bundle" or bundle.get("type") != "collection":
        raise ValueError("expected an R4 collection bundle")
    keys: set[str] = set()
    urls: set[str] = set()
    entries = bundle["entry"]
    for entry in entries:
        resource, full_url = entry["resource"], entry["fullUrl"]
        key = f"{resource['resourceType']}/{resource['id']}"
        if key in keys or full_url in urls or full_url != f"{BASE}/{key}":
            raise ValueError("duplicate or invalid fixture resource identity")
        keys.add(key)
        urls.add(full_url)
    if not any(key.startswith("Patient/") for key in keys):
        raise ValueError("missing synthetic patient")
    for entry in entries:
        for ref in _references(entry["resource"]):
            if ref not in keys and ref not in urls:
                raise ValueError("unresolved fixture reference")
