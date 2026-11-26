"""Export a synthetic authorization exchange as base R4 collection resources."""

from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from typing import Any

from before_care.contracts import Contract
from before_care.core.authorization import ClaimDraft, DraftPayload, ServiceDetails, payload_sha256
from before_care.generator.fhir import BASE, CODES, validate_fixture
from before_care.mock_payer.gateway import Receipt
from before_care.storage.accumulators import Adjudication, LedgerReceipt

LABEL = "FHIR R4-based, PAS-inspired prototype"
TYPE = "http://terminology.hl7.org/CodeSystem/claim-type"
PRIORITY = "http://terminology.hl7.org/CodeSystem/processpriority"
IDS = "https://before-care.invalid/identifiers"
ADJUDICATION = "http://terminology.hl7.org/CodeSystem/adjudication"
AUDIT_TYPE = "http://terminology.hl7.org/CodeSystem/audit-event-type"
OUTCOMES = {"approved": "complete", "pended": "queued", "denied": "complete", "invalid": "error"}


class Exchange(Contract):
    label: str
    bundle: dict[str, Any]


def _id(kind: str, value: str) -> str:
    return sha256(f"{kind}:{value}".encode()).hexdigest()[:32]


def _ref(kind: str, value: str) -> dict[str, str]:
    return {"reference": f"{kind}/{_id(kind, value)}"}


def _coding(system: str, code: str) -> dict[str, Any]:
    return {"coding": [{"system": system, "code": code}]}


def _resource(kind: str, value: str, **fields: Any) -> dict[str, Any]:
    return {"resourceType": kind, "id": _id(kind, value), **fields}


def _identifier(value: str) -> list[dict[str, str]]:
    return [{"system": IDS, "value": value}]


@dataclass(frozen=True)
class PostedClaim:
    claim: ClaimDraft
    adjudication: Adjudication
    receipt: LedgerReceipt
    actor_id: str


def _line(service: ServiceDetails, service_day: date) -> dict[str, Any]:
    return {
        "sequence": 1,
        "productOrService": _coding(CODES, service.service_id),
        "servicedDate": service_day.isoformat(),
        "quantity": {"value": service.units},
        "bodySite": _coding(CODES, service.laterality.value),
        "subSite": [_coding(CODES, level) for level in service.levels],
    }


def _adjudicated_resources(
    draft: DraftPayload,
    posted: PostedClaim,
    patient: dict[str, str],
    insurer: dict[str, str],
    provider: dict[str, str],
) -> list[dict[str, Any]]:
    claim, event, ledger = posted.claim, posted.adjudication, posted.receipt
    changes = [row.after for row in ledger.changes if row.claim_line_id == event.claim_line_id]
    allocation = changes[0] if len(changes) == 1 else None
    if (
        claim.case_id != draft.basis.case_id
        or claim.service.member_id != draft.basis.service.member_id
        or claim.service.coverage_id != draft.basis.service.coverage_id
        or event.service_date != claim.service_date
        or event.event_id != ledger.event_id
        or event.claim_line_id != f"{claim.claim_id}-LINE-1"
        or event.ledger.member_id != claim.service.member_id
        or event.ledger.plan_id != draft.basis.plan_id
        or (allocation is None) != (event.outcome != "covered_in_network")
        or (allocation is not None and allocation.allowed_cents != event.allowed_cents)
    ):
        raise ValueError("adjudication differs from the exact submitted synthetic claim")
    insurance = {
        "focal": True,
        "coverage": _ref("Coverage", claim.service.coverage_id),
    }
    line = _line(claim.service, claim.service_date)
    claim_ref = _ref("Claim", claim.claim_id)
    adjudicated_on = event.at.isoformat()
    rendering_provider = _ref("Organization", claim.service.rendering_provider_id)
    common = {
        "status": "active",
        "type": _coding(TYPE, "institutional"),
        "use": "claim",
        "patient": patient,
        "insurer": insurer,
        "provider": rendering_provider,
    }
    billed = _resource(
        "Claim",
        claim.claim_id,
        identifier=_identifier(claim.claim_id),
        created=claim.service_date.isoformat(),
        priority=_coding(PRIORITY, "normal"),
        insurance=[{"sequence": 1, **insurance}],
        item=[line],
        **common,
    )
    if allocation is not None:
        portions = (
            (ADJUDICATION, "eligible", allocation.allowed_cents),
            (ADJUDICATION, "benefit", allocation.payer_responsibility_cents),
            (ADJUDICATION, "deductible", allocation.deductible_credit_cents),
            (CODES, "patient-responsibility", allocation.patient_responsibility_cents),
        )
        charges = [
            {"category": _coding(system, code), "amount": {"value": cents / 100, "currency": "USD"}}
            for system, code, cents in portions
        ]
    else:
        charges = [{"category": _coding(CODES, event.outcome.replace("_", "-"))}]
    eob = _resource(
        "ExplanationOfBenefit",
        ledger.event_id,
        identifier=_identifier(ledger.event_id),
        created=adjudicated_on,
        outcome="complete",
        claim=claim_ref,
        insurance=[{**insurance, "preAuthRef": [claim.authorization_id]}],
        item=[{**line, "adjudication": charges}],
        **common,
    )
    audit = _resource(
        "AuditEvent",
        ledger.event_id,
        type={"system": AUDIT_TYPE, "code": "rest"},
        subtype=[{"system": CODES, "code": "simulated-adjudication"}],
        action="E",
        recorded=adjudicated_on,
        outcome="0",
        agent=[{"who": {"identifier": _identifier(posted.actor_id)[0]}, "requestor": True}],
        source={"observer": {"identifier": _identifier("SYN-BEFORE-CARE")[0]}},
        entity=[{"what": claim_ref}],
    )
    result = [billed, eob, audit]
    if rendering_provider != provider:
        result.append(
            _resource(
                "Organization",
                claim.service.rendering_provider_id,
                identifier=_identifier(claim.service.rendering_provider_id),
                name="Before Care Fictional Rendering Provider",
            )
        )
    return result


def export_exchange(
    draft: DraftPayload,
    created: date,
    receipt: Receipt | None,
    posted: PostedClaim | None = None,
) -> Exchange:
    basis = draft.basis
    service = basis.service
    digest = payload_sha256(draft)
    if receipt and (
        receipt.case_id != basis.case_id
        or receipt.draft_version != draft.version
        or receipt.payload_sha256 != digest
    ):
        raise ValueError("mock receipt belongs to a different draft")
    patient = _ref("Patient", service.member_id)
    payer = _ref("Organization", basis.payer_id)
    provider = _ref("Organization", service.rendering_provider_id)
    site = _ref("Location", service.site.value)
    claim = _resource(
        "Claim",
        digest,
        identifier=_identifier(digest),
        status="active",
        type=_coding(TYPE, "institutional"),
        use="preauthorization",
        patient=patient,
        created=created.isoformat(),
        insurer=payer,
        provider=provider,
        priority=_coding(PRIORITY, "normal"),
        facility=site,
        insurance=[
            {"sequence": 1, "focal": True, "coverage": _ref("Coverage", service.coverage_id)}
        ],
        item=[_line(service, basis.intended_date)],
    )
    resources = [claim]
    if receipt:
        disposition = {
            "approved": "Approved by the simulated payer.",
            "pended": f"Additional information requested by {receipt.respond_by}.",
            "denied": "Denied for a simulated administrative reason.",
            "invalid": "Simulated request failed validation.",
        }[receipt.outcome]
        response = _resource(
            "ClaimResponse",
            receipt.receipt_id,
            identifier=_identifier(receipt.receipt_id),
            status="active",
            type=claim["type"],
            use="preauthorization",
            patient=patient,
            created=receipt.decided_on.isoformat(),
            insurer=payer,
            requestor=provider,
            request=_ref("Claim", digest),
            outcome=OUTCOMES[receipt.outcome],
            disposition=disposition,
        )
        if receipt.authorization:
            auth = receipt.authorization
            response["preAuthRef"] = auth.authorization_id
            response["preAuthPeriod"] = {
                "start": auth.valid_from.isoformat(),
                "end": auth.valid_through.isoformat(),
            }
        if receipt.outcome == "invalid":
            response["error"] = [{"code": _coding(CODES, "invalid_request")}]
        resources.append(response)
    resources += [
        _resource("Patient", service.member_id, identifier=_identifier(service.member_id)),
        _resource(
            "Organization",
            basis.payer_id,
            identifier=_identifier(basis.payer_id),
            name="Before Care Fictional Payer",
        ),
        _resource(
            "Organization",
            service.rendering_provider_id,
            identifier=_identifier(service.rendering_provider_id),
            name="Before Care Fictional Provider",
        ),
        _resource("Location", service.site.value, name=service.site.value.replace("_", " ")),
        _resource(
            "Coverage",
            service.coverage_id,
            identifier=_identifier(service.coverage_id),
            status="active",
            beneficiary=patient,
            payor=[payer],
        ),
    ]
    if posted is not None:
        if (
            receipt is None
            or receipt.authorization is None
            or posted.claim.authorization_id != receipt.authorization.authorization_id
        ):
            raise ValueError("posted claim requires the matching mock authorization")
        resources.extend(_adjudicated_resources(draft, posted, patient, payer, provider))
    bundle = _resource(
        "Bundle",
        digest,
        type="collection",
        entry=[
            {"fullUrl": f"{BASE}/{resource['resourceType']}/{resource['id']}", "resource": resource}
            for resource in resources
        ],
    )
    validate_fixture(bundle)
    return Exchange(label=LABEL, bundle=bundle)
