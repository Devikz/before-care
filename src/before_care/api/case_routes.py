"""Versioned, role-scoped endpoints for case work and the mock payer."""

from collections.abc import Callable
from datetime import date, timedelta
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import StrictBool

from before_care.api.billing_routes import PostedAmounts, posted_amounts
from before_care.api.cases import CaseFixture
from before_care.api.permissions import Capability
from before_care.api.sessions import Session
from before_care.api.workbench import Workbench
from before_care.contracts import Contract, Identifier, PositiveVersion, Sha256
from before_care.core.authorization import (
    ActualService,
    ClaimDraft,
    DraftPayload,
    Reconciliation,
    payload_sha256,
    reconcile_claim,
)
from before_care.core.coverage import CoverageResolution
from before_care.core.finance import FinanceEstimate
from before_care.core.predicates import Readiness
from before_care.evidence import AtomicFact, SourceDocument
from before_care.interoperability.r4 import Exchange, PostedClaim, export_exchange
from before_care.lifecycle import WorkflowCommand, WorkflowSnapshot
from before_care.mock_payer.gateway import Receipt, ReceiptResult, Scenario
from before_care.services.authorization import PAYER_ACTOR


class Appointment(Contract):
    day: date


class FinanceInput(Contract):
    assumption: Literal["reference", "documentation"]


class Version(Contract):
    row_version: PositiveVersion


class Review(Version):
    action: Literal["view", "confirm_meaning", "finish", "manual_review", "resume_review"]
    fact_id: Identifier | None = None
    meaning_confirmed: StrictBool | None = None
    reason: Literal["source_conflict", "insufficient_context", "correction_needed"] | None = None


class Approval(Version):
    draft_version: PositiveVersion
    sha256: Sha256


class DraftView(Contract):
    payload: DraftPayload
    sha256: Sha256


class RequirementView(Contract):
    readiness: Readiness
    evidence: tuple[AtomicFact, ...]


def add_case_routes(
    app: FastAPI,
    prefix: str,
    work: Workbench,
    session_dep: Callable[..., Session],
    write_dep: Callable[..., Session],
) -> None:
    base = prefix + "/cases/{case_id}"

    def require(
        current: Session, case_id: str, capability: Capability
    ) -> CaseFixture:
        return work.cases.require(current.actor, case_id, capability)

    @app.get(base + "/documents/{document_id}")
    def document(
        case_id: Identifier,
        document_id: Identifier,
        active: Annotated[Session, Depends(session_dep)],
    ) -> SourceDocument:
        case = require(active, case_id, "source_read")
        for source in case.documents:
            if source.identity.document_id == document_id:
                return source
        raise HTTPException(404, "Source unavailable")

    @app.post(base + "/resolve")
    def resolve(
        case_id: Identifier, version: Version, active: Annotated[Session, Depends(write_dep)]
    ) -> CoverageResolution:
        case = require(active, case_id, "case_prepare")
        return work.resolve(case, active.actor, version.row_version)

    @app.post(base + "/extract")
    def extract(
        case_id: Identifier, version: Version, active: Annotated[Session, Depends(write_dep)]
    ) -> tuple[AtomicFact, ...]:
        case = require(active, case_id, "case_prepare")
        return work.extract(case, active.actor, version.row_version)

    @app.get(base + "/requirements")
    def requirements(
        case_id: Identifier, active: Annotated[Session, Depends(session_dep)]
    ) -> RequirementView:
        case = require(active, case_id, "case_read")
        evidence = work.facts(case)
        if active.actor.role == "reviewer":
            evidence = tuple(item for item in evidence if item.acknowledgement is not None)
        return RequirementView(readiness=work.status(case), evidence=evidence)

    @app.post(base + "/review-actions")
    def review(
        case_id: Identifier, payload: Review, active: Annotated[Session, Depends(write_dep)]
    ) -> AtomicFact | WorkflowSnapshot:
        capability: Capability
        if payload.action in {"confirm_meaning", "finish"}:
            capability = "confirm_evidence"
        elif payload.action in {"manual_review", "resume_review"}:
            capability = "manual_review"
        else:
            capability = "source_read"
        case = require(active, case_id, capability)
        if payload.action != "confirm_meaning" and payload.meaning_confirmed is not None:
            raise HTTPException(422, "Meaning confirmation belongs to an evidence confirmation")
        if (
            payload.action in {"manual_review", "resume_review"}
            and payload.reason and payload.fact_id is None
        ):
            return work.cases.workflow.advance(
                case_id,
                WorkflowCommand(
                    event=payload.action,
                    actor=active.actor,
                    expected_row_version=payload.row_version,
                    reason_code=payload.reason,
                ),
            )
        if payload.reason is not None:
            raise HTTPException(422, "Reason belongs to a manual-review request")
        if payload.action == "view" and payload.fact_id is not None:
            return work.view_evidence(case, active.actor, payload.row_version, payload.fact_id)
        if (
            payload.action == "confirm_meaning"
            and payload.fact_id is not None
            and payload.meaning_confirmed is True
        ):
            return work.confirm_meaning(case, active.actor, payload.row_version, payload.fact_id)
        if payload.action == "finish" and payload.fact_id is None:
            return work.end_review(case, active.actor, payload.row_version)
        raise HTTPException(422, "Choose an eligible review action")

    @app.post(base + "/draft")
    def draft(
        case_id: Identifier, version: Version, active: Annotated[Session, Depends(write_dep)]
    ) -> DraftView:
        case = require(active, case_id, "case_prepare")
        payload = work.gateway.prepare(
            work.draft_basis(case), actor=active.actor, expected_version=version.row_version
        )
        return DraftView(payload=payload, sha256=payload_sha256(payload))

    def draft_for(current: WorkflowSnapshot) -> DraftPayload:
        if current.draft_version is None:
            raise HTTPException(404, "Draft unavailable")
        return work.cases.workflow.draft_payload(current.case_id, current.draft_version)

    @app.get(base + "/draft")
    def current_draft(
        case_id: Identifier, active: Annotated[Session, Depends(session_dep)]
    ) -> DraftView:
        require(active, case_id, "case_read")
        payload = draft_for(work.cases.workflow.get(case_id))
        return DraftView(payload=payload, sha256=payload_sha256(payload))

    @app.post(base + "/approve")
    def approve(
        case_id: Identifier, payload: Approval, active: Annotated[Session, Depends(write_dep)]
    ) -> WorkflowSnapshot:
        case = require(active, case_id, "approve_draft")
        return work.gateway.approve(
            work.draft_basis(case),
            actor=active.actor,
            expected_version=payload.row_version,
            draft_version=payload.draft_version,
            approved_sha256=payload.sha256,
        )

    @app.post(base + "/return-draft")
    def return_draft(
        case_id: Identifier, version: Version, active: Annotated[Session, Depends(write_dep)]
    ) -> WorkflowSnapshot:
        require(active, case_id, "approve_draft")
        return work.cases.workflow.advance(case_id, WorkflowCommand(
            event="return_draft", actor=active.actor, expected_row_version=version.row_version,
            reason_code="returned_for_revision",
        ))

    @app.post(base + "/submit")
    def submit(
        case_id: Identifier,
        active: Annotated[Session, Depends(write_dep)],
        key: Annotated[Identifier, Header(alias="Idempotency-Key")],
    ) -> ReceiptResult:
        case = require(active, case_id, "case_prepare")
        day: date = case.episode.index_time.date() + timedelta(days=1)
        current = work.cases.workflow.get(case_id)
        scenario = (
            Scenario.APPROVE
            if current.draft_version
            and current.draft_version > 1
            and case.scenario in (Scenario.PEND, Scenario.DENY)
            else case.scenario
        )
        return work.gateway.submit(
            work.draft_basis(case),
            actor=active.actor,
            key=key,
            decided_on=day,
            scenario=scenario,
        )

    @app.post(base + "/recover")
    def recover(
        case_id: Identifier, active: Annotated[Session, Depends(write_dep)]
    ) -> Receipt | None:
        require(active, case_id, "case_prepare")
        return work.gateway.recover_receipt(case_id)

    @app.post(base + "/schedule")
    def schedule(
        case_id: Identifier, payload: Appointment, active: Annotated[Session, Depends(write_dep)]
    ) -> WorkflowSnapshot:
        require(active, case_id, "case_prepare")
        return work.gateway.schedule(case_id, payload.day, active.actor)

    @app.post(base + "/service")
    def service(
        case_id: Identifier, payload: ActualService, active: Annotated[Session, Depends(write_dep)]
    ) -> WorkflowSnapshot:
        case = require(active, case_id, "case_prepare")
        if payload.case_id != case_id or payload.service.member_id != case.episode.patient_id:
            raise HTTPException(422, "Performed service belongs to a different case")
        return work.gateway.record_actual_service(payload, active.actor)

    @app.post(base + "/claim")
    def claim(
        case_id: Identifier, payload: ClaimDraft, active: Annotated[Session, Depends(write_dep)]
    ) -> Reconciliation:
        case = require(active, case_id, "billing")
        if payload.case_id != case_id:
            raise HTTPException(422, "Claim belongs to a different case")
        return work.gateway.build_claim(payload, case.coverage, active.actor)

    @app.post(base + "/claim/submit")
    def claim_submit(
        case_id: Identifier, payload: ClaimDraft, active: Annotated[Session, Depends(write_dep)]
    ) -> WorkflowSnapshot:
        case = require(active, case_id, "billing")
        if payload.case_id != case_id:
            raise HTTPException(422, "Claim belongs to a different case")
        return work.gateway.submit_claim(payload, case.coverage, active.actor)

    @app.post(base + "/claim/adjudicate")
    def adjudicate(
        case_id: Identifier, active: Annotated[Session, Depends(write_dep)]
    ) -> PostedAmounts:
        return posted_amounts(work.adjudicate(require(active, case_id, "billing")))

    @app.post(base + "/finance")
    def finance(
        case_id: Identifier, payload: FinanceInput, active: Annotated[Session, Depends(write_dep)]
    ) -> FinanceEstimate:
        return work.finance(require(active, case_id, "case_finance"), payload.assumption)

    def receipt_for(case_id: str, draft_version: int | None) -> Receipt | None:
        key = work.cases.workflow.submission_key(case_id, draft_version) if draft_version else None
        return work.gateway.payer.lookup(key) if key else None

    @app.get(base + "/receipt")
    def receipt(
        case_id: Identifier, active: Annotated[Session, Depends(session_dep)]
    ) -> ReceiptResult | None:
        require(active, case_id, "case_read")
        current = work.cases.workflow.get(case_id)
        result = receipt_for(case_id, current.draft_version)
        return ReceiptResult(receipt=result, duplicate=True) if result else None

    @app.get(base + "/fhir")
    def fhir_exchange(
        case_id: Identifier, active: Annotated[Session, Depends(session_dep)]
    ) -> Exchange:
        fixture = require(active, case_id, "case_export")
        current = work.cases.workflow.get(case_id)
        draft = draft_for(current)
        posted = None
        payer_response = receipt_for(case_id, draft.version)
        if current.state in {"ADJUDICATED", "CLOSED"}:
            adjudication = work.ledger.posted_adjudication(f"POST-{case_id}")
            claim = work.cases.workflow.claim_payload(case_id)
            actual = work.cases.workflow.actual_service(case_id)
            authorization = payer_response.authorization if payer_response else None
            if (
                adjudication is None
                or authorization is None
                or not reconcile_claim(authorization, actual, claim, fixture.coverage).allowed
            ):
                raise HTTPException(409, "The exact adjudicated claim receipt is unavailable")
            posted = PostedClaim(claim, *adjudication, PAYER_ACTOR.actor_id)
        return export_exchange(draft, fixture.episode.index_time.date(), payer_response, posted)

    @app.get(base + "/service")
    def actual(
        case_id: Identifier, active: Annotated[Session, Depends(session_dep)]
    ) -> ActualService:
        require(active, case_id, "case_read")
        return work.cases.workflow.actual_service(case_id)

    @app.get(base + "/claim")
    def saved_claim(
        case_id: Identifier, active: Annotated[Session, Depends(session_dep)]
    ) -> ClaimDraft:
        require(active, case_id, "case_read")
        return work.cases.workflow.claim_payload(case_id)

    @app.post(base + "/revise")
    def revise(
        case_id: Identifier, payload: Version, active: Annotated[Session, Depends(write_dep)]
    ) -> WorkflowSnapshot:
        require(active, case_id, "case_prepare")
        current = work.cases.workflow.get(case_id)
        event = {"PENDED": "revise_pended", "DENIED": "revise_denied"}.get(current.state, "revise")
        return work.cases.workflow.advance(
            case_id,
            WorkflowCommand(
                event=event,
                expected_row_version=payload.row_version,
                actor=active.actor,
            ),
        )

    @app.post(base + "/reconsideration")
    def reconsideration(
        case_id: Identifier, payload: Version, active: Annotated[Session, Depends(write_dep)]
    ) -> WorkflowSnapshot:
        require(active, case_id, "case_prepare")
        return work.cases.workflow.advance(
            case_id,
            WorkflowCommand(
                event="request_reconsideration",
                expected_row_version=payload.row_version,
                actor=active.actor,
                reason_code="mock_reconsideration_requested",
            ),
        )

    @app.post(base + "/reconsideration/replay")
    def reconsideration_result(
        case_id: Identifier, payload: Version, active: Annotated[Session, Depends(write_dep)]
    ) -> WorkflowSnapshot:
        require(active, case_id, "case_prepare")
        return work.cases.workflow.advance(
            case_id,
            WorkflowCommand(
                event="reconsideration_deny",
                expected_row_version=payload.row_version,
                actor=PAYER_ACTOR,
                reason_code="mock_reconsideration_denied",
            ),
        )
