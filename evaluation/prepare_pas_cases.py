"""Build isolated PAS profile candidates from actual synthetic R4 demo downloads."""

from __future__ import annotations

import argparse
import json
from copy import deepcopy
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

from before_care.generator.fhir import validate_fixture

PAS = "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/"
US_CORE_PATIENT = "http://hl7.org/fhir/us/core/StructureDefinition/us-core-patient"
BUNDLES = {"request": "profile-pas-request-bundle", "response": "profile-pas-response-bundle"}


def profile(resource: dict[str, Any], canonical: str) -> dict[str, Any]:
    entry = deepcopy(resource)
    entry["meta"] = {**entry.get("meta", {}), "profile": [canonical]}
    return entry


def _targets(reference: dict[str, Any], entry: dict[str, Any]) -> bool:
    resource = entry["resource"]
    return reference.get("reference") in {
        entry["fullUrl"],
        f"{resource['resourceType']}/{resource['id']}",
    }


def _authorization_entries(
    data: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    validate_fixture(data)
    entries = data["entry"]
    if len(entries) < 3:
        raise ValueError("Expected an authorization Claim, ClaimResponse and beneficiary.")
    claim, response, *references = entries
    request, reply = claim["resource"], response["resource"]
    if (
        request["resourceType"] != "Claim"
        or reply["resourceType"] != "ClaimResponse"
        or request.get("use") != "preauthorization"
        or reply.get("use") != "preauthorization"
        or any(
            row["resource"]["resourceType"] in {"Claim", "ClaimResponse", "ExplanationOfBenefit"}
            for row in references
        )
    ):
        raise ValueError("Supply an authorization export before posted adjudication.")
    if not _targets(reply.get("request", {}), claim):
        raise ValueError("ClaimResponse.request must identify the original authorization Claim.")
    beneficiary = next(
        (
            row for row in references
            if row["resource"]["resourceType"] == "Patient"
            and _targets(request.get("patient", {}), row)
        ),
        None,
    )
    if beneficiary is None or not _targets(reply.get("patient", {}), beneficiary):
        raise ValueError("Authorization Claim and ClaimResponse must share the source beneficiary.")
    return claim, response, references, beneficiary


def exchange_candidates(
    data: dict[str, Any], *, assembled_at: datetime
) -> tuple[dict[str, Any], dict[str, Any]]:
    if assembled_at.utcoffset() is None:
        raise ValueError("The PAS bundle assembly timestamp requires a time zone.")
    request, response, references, beneficiary = _authorization_entries(data)
    related = deepcopy(references)
    for entry in related:
        if entry["fullUrl"] == beneficiary["fullUrl"]:
            entry["resource"] = profile(entry["resource"], PAS + "profile-beneficiary")

    claim = deepcopy(request)
    claim["resource"] = profile(claim["resource"], PAS + "profile-claim")
    reply = deepcopy(response)
    reply["resource"] = profile(reply["resource"], PAS + "profile-claimresponse")

    packets = []
    for name, entry in (("request", claim), ("response", reply)):
        resource = entry["resource"]
        packet = {
            "resourceType": "Bundle",
            "type": "collection",
            "id": sha256(f"{resource['id']}:{name}".encode()).hexdigest()[:32],
            "identifier": resource["identifier"][0],
            "timestamp": assembled_at.astimezone(UTC).isoformat(),
            "entry": [entry, *related] if name == "request" else [entry, claim, *related],
        }
        candidate = profile(packet, PAS + BUNDLES[name])
        validate_fixture(candidate)
        packets.append(candidate)
    return packets[0], packets[1]


def study_patient(data: dict[str, Any]) -> dict[str, Any]:
    _, _, _, beneficiary = _authorization_entries(data)
    return profile(beneficiary["resource"], US_CORE_PATIENT)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exports", type=Path, default=Path("artifacts/fhir/browser"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    sources = sorted(args.exports.glob("*.json"))
    if not sources:
        raise SystemExit("No actual local authorization exchange outputs were supplied.")
    args.output.mkdir(parents=True)
    pas = args.output / "bundles"
    pas.mkdir(exist_ok=True)
    us_core = args.output / "us-core"
    us_core.mkdir(exist_ok=True)
    for source in sources:
        fixture = json.loads(source.read_bytes())
        request, response = exchange_candidates(fixture, assembled_at=datetime.now(UTC))
        for name, packet in (("request", request), ("response", response)):
            (pas / f"{source.stem}-{name}.json").write_text(json.dumps(packet, indent=2) + "\n")
        (us_core / f"{source.stem}-patient.json").write_text(
            json.dumps(study_patient(fixture), indent=2) + "\n"
        )
    print(
        f"Prepared {2 * len(sources)} PAS candidates and {len(sources)} US Core Patient fixtures."
    )


if __name__ == "__main__":
    main()
