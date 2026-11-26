"""Bind approvals to current evidence and coordinate a recoverable mock submission."""

import json
from collections.abc import Sequence
from datetime import date
from hashlib import sha256

from before_care.core.authorization import (
    ActualService,
    Authorization,
    ClaimDraft,
    DraftBasis,
    DraftPayload,
    Reconciliation,
    ServiceDetails,
    payload_sha256,
    reconcile_claim,
)
from before_care.core.coverage import ResolvedCoverage
from before_care.core.predicates import evaluate_readiness
from before_care.episodes import CoverageRecord, Episode
from before_care.evidence import AtomicFact
from before_care.lifecycle import (
    Actor,
    IllegalTransition,
    WorkflowCommand,
    WorkflowConflict,
    WorkflowSnapshot,
)
from before_care.mock_payer.gateway import MockPayer, Receipt, ReceiptResult, Scenario
from before_care.storage.accumulators import AccumulatorLedger, Adjudication, LedgerReceipt
from before_care.storage.workflow import WorkflowStore

PAYER_ACTOR = Actor(actor_id="SERVICE-MOCK-PAYER", role="system")
OUTCOME_EVENTS = {
    "approved": "payer_approve",
    "pended": "payer_pend",
    "denied": "payer_deny",
    "invalid": "fail_safe",
}


def make_draft_basis(
    episode: Episode,
    resolution: ResolvedCoverage,
    facts: Sequence[AtomicFact],
    assumptions_sha256: str,
) -> DraftBasis:
    request = episode.request
    if (
        request.intended_date is None or request.site is None or request.laterality is None
        or not request.levels or request.units is None or request.rendering_provider_id is None
        or resolution.eligibility.patient_id != episode.patient_id
        or not resolution.eligibility.includes(request.intended_date)
    ):
        raise IllegalTransition("the case and source-backed service details need review")
    readiness = evaluate_readiness(episode, resolution.policy, facts)
    if readiness.route != "ready":
        raise IllegalTransition("the case requires evidence review before draft preparation")
    hashes = sorted(
        (fact.fact_id, payload_sha256(fact)) for fact in facts
        if fact.episode_id == episode.episode_id
    )
    evidence_hash = sha256(json.dumps(hashes, separators=(",", ":")).encode()).hexdigest()
    return DraftBasis(
        synthetic=True,
        case_id=episode.episode_id,
        service=ServiceDetails(
            member_id=episode.patient_id, coverage_id=resolution.eligibility.coverage_id,
            service_id=request.service_id, site=request.site, laterality=request.laterality,
            levels=request.levels, units=request.units,
            rendering_provider_id=request.rendering_provider_id,
        ),
        intended_date=request.intended_date, payer_id=resolution.eligibility.payer_id,
        plan_id=resolution.benefit.plan_id, policy_family=resolution.policy.family_id,
        policy_version=resolution.policy.version, policy_sha256=payload_sha256(resolution.policy),
        benefit_sha256=payload_sha256(resolution.benefit), assumptions_sha256=assumptions_sha256,
        evidence_snapshot_sha256=evidence_hash,
        documents=tuple(sorted(episode.documents, key=lambda item: item.document_id)),
        structured_sources=tuple(
            sorted(episode.structured_sources, key=lambda item: item.document_id)
        ),
    )


class AuthorizationWorkflow:
    def __init__(self, workflow: WorkflowStore, payer: MockPayer) -> None:
        self.workflow = workflow
        self.payer = payer

    def prepare(self, basis: DraftBasis, *, actor: Actor, expected_version: int) -> DraftPayload:
        version = self.workflow.next_draft_version(basis.case_id, expected_version)
        payload = DraftPayload(basis=basis, version=version)
        self.workflow.advance(basis.case_id, WorkflowCommand(
            event="prepare_draft", actor=actor, expected_row_version=expected_version,
            payload_sha256=payload_sha256(payload), draft_payload=payload,
        ))
        return payload

    def approve(
        self, basis: DraftBasis, *, actor: Actor, expected_version: int,
        draft_version: int, approved_sha256: str,
    ) -> WorkflowSnapshot:
        payload = self._current_payload(basis, draft_version)
        if payload_sha256(payload) != approved_sha256:
            raise WorkflowConflict("approval does not bind the displayed payload")
        return self.workflow.advance(basis.case_id, WorkflowCommand(
            event="approve", actor=actor, expected_row_version=expected_version,
            draft_version=draft_version, payload_sha256=approved_sha256,
        ))

    def submit(
        self, basis: DraftBasis, *, actor: Actor, key: str, decided_on: date, scenario: Scenario,
    ) -> ReceiptResult:
        if actor.role != "specialist":
            raise IllegalTransition("submission requires an authorization specialist")
        case = self.workflow.get(basis.case_id)
        payload = self._current_payload(basis, case.draft_version)
        if case.state == "HUMAN_APPROVED":
            case = self.workflow.advance(basis.case_id, WorkflowCommand(
                event="start_submission", actor=actor, expected_row_version=case.row_version,
                draft_version=payload.version, payload_sha256=payload_sha256(payload),
                submission_key=key,
            ))
        saved_key = self.workflow.submission_key(basis.case_id, payload.version)
        if saved_key is None:
            raise IllegalTransition("this draft requires a bound submission before the payer call")
        if saved_key != key:
            raise WorkflowConflict("use the receipt key already bound to this version")
        if case.state != "SUBMITTING":
            receipt = self.payer.lookup(key)
            if receipt is None:
                raise IllegalTransition("the case has no confirmed payer receipt")
            self._apply_receipt(basis.case_id, payload, receipt)
            return ReceiptResult(receipt=receipt, duplicate=True)
        result = self.payer.submit(payload, key=key, decided_on=decided_on, scenario=scenario)
        self._apply_receipt(basis.case_id, payload, result.receipt)
        return result

    def recover_receipt(self, case_id: str) -> Receipt | None:
        """Reconcile an existing receipt after a restart without creating a new payer request."""
        current = self.workflow.get(case_id)
        if current.state not in ("SUBMITTING", "SUBMITTED") or current.draft_version is None:
            return None
        key = self.workflow.submission_key(case_id, current.draft_version)
        receipt = self.payer.lookup(key) if key else None
        if receipt is not None:
            payload = self.workflow.draft_payload(case_id, current.draft_version)
            self._apply_receipt(case_id, payload, receipt)
        return receipt

    def schedule(self, case_id: str, day: date, actor: Actor) -> WorkflowSnapshot:
        current = self.workflow.get(case_id)
        authorization = self._authorization(current)
        if not authorization.covers(day):
            raise IllegalTransition("the intended appointment is outside the mock validity window")
        return self.workflow.advance(case_id, WorkflowCommand(
            event="schedule", actor=actor, expected_row_version=current.row_version,
        ))

    def record_actual_service(self, service: ActualService, actor: Actor) -> WorkflowSnapshot:
        current = self.workflow.get(service.case_id)
        return self.workflow.advance(service.case_id, WorkflowCommand(
            event="record_service", actor=actor, expected_row_version=current.row_version,
            actual_service=service,
        ))

    def build_claim(
        self, claim: ClaimDraft, coverage: CoverageRecord, actor: Actor
    ) -> Reconciliation:
        case = self.workflow.get(claim.case_id)
        if case.state not in ("SERVICE_PERFORMED", "CLAIM_READY"):
            raise IllegalTransition("record the performed service before reviewing its claim")
        actual = self.workflow.actual_service(claim.case_id)
        authorization = self._authorization(case)
        result = reconcile_claim(authorization, actual, claim, coverage)
        if result.allowed:
            self.workflow.advance(claim.case_id, WorkflowCommand(
                event="reconcile_claim", actor=actor, expected_row_version=case.row_version,
                claim_draft=claim,
            ))
        return result

    def submit_claim(
        self, claim: ClaimDraft, coverage: CoverageRecord, actor: Actor
    ) -> WorkflowSnapshot:
        case = self.workflow.get(claim.case_id)
        actual = self.workflow.actual_service(claim.case_id)
        reconciliation = reconcile_claim(self._authorization(case), actual, claim, coverage)
        if not reconciliation.allowed:
            raise IllegalTransition("claim still has unresolved reconciliation items")
        return self.workflow.advance(claim.case_id, WorkflowCommand(
            event="submit_claim", actor=actor, expected_row_version=case.row_version,
            claim_draft=claim,
        ))

    def adjudicate_claim(
        self, case_id: str, event: Adjudication, ledger: AccumulatorLedger,
        *, expected_accumulator_version: int,
    ) -> LedgerReceipt:
        """Post exactly one simulated line and finish the workflow safely after retry."""
        case = self.workflow.get(case_id)
        if case.state not in ("CLAIM_SUBMITTED", "ADJUDICATED"):
            raise IllegalTransition("the mock claim must be submitted before adjudication")
        claim = self.workflow.claim_payload(case_id)
        authorization = self._authorization(case)
        if (
            event.claim_line_id != f"{claim.claim_id}-LINE-1"
            or event.service_date != claim.service_date
            or event.ledger.member_id != claim.service.member_id
            or event.ledger.plan_id != authorization.plan_id
        ):
            raise WorkflowConflict("adjudication differs from the submitted claim line")
        if case.state == "ADJUDICATED":
            saved = ledger.find_receipt(event)
            if saved is None:
                raise WorkflowConflict("the submitted claim already has a final adjudication")
            return saved
        receipt = ledger.post(event, expected_row_version=expected_accumulator_version)
        self.workflow.advance(case_id, WorkflowCommand(
            event="adjudicate_claim", actor=PAYER_ACTOR, expected_row_version=case.row_version,
        ))
        return receipt

    def _current_payload(self, basis: DraftBasis, version: int | None) -> DraftPayload:
        if version is None:
            raise IllegalTransition("the case has no active draft")
        confirmed = self.workflow.draft_payload(basis.case_id, version)
        if confirmed.basis != basis:
            raise WorkflowConflict("the current case context differs from the approved draft")
        return confirmed

    def _authorization(self, case: WorkflowSnapshot) -> Authorization:
        if case.draft_version is not None:
            key = self.workflow.submission_key(case.case_id, case.draft_version)
            receipt = self.payer.lookup(key) if key else None
            if receipt and receipt.authorization:
                return receipt.authorization
        raise IllegalTransition("a confirmed mock authorization is required")

    def _apply_receipt(self, case_id: str, payload: DraftPayload, receipt: Receipt) -> None:
        if (
            receipt.case_id != case_id or receipt.draft_version != payload.version
            or receipt.payload_sha256 != payload_sha256(payload)
        ):
            raise WorkflowConflict("the receipt does not match the stored draft")
        current = self.workflow.get(case_id)
        if current.draft_version != payload.version:
            raise WorkflowConflict("receipt refers to a draft that is no longer active")
        if current.state == "SUBMITTING":
            current = self.workflow.advance(case_id, WorkflowCommand(
                event="record_submission", actor=PAYER_ACTOR,
                expected_row_version=current.row_version,
            ))
        if current.state == "SUBMITTED":
            self.workflow.advance(case_id, WorkflowCommand(
                event=OUTCOME_EVENTS[receipt.outcome], actor=PAYER_ACTOR,
                expected_row_version=current.row_version,
                reason_code=receipt.reason if receipt.outcome == "invalid" else None,
            ))
