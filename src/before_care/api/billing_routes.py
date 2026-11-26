"""Minimum-necessary views and commands for assigned billing work."""

from collections.abc import Callable
from datetime import date
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Query

from before_care.api.cases import CaseFixture
from before_care.api.sessions import Session
from before_care.api.workbench import Workbench
from before_care.contracts import Contract, Identifier, Laterality
from before_care.core.authorization import ClaimDraft, Reconciliation, ServiceDetails
from before_care.episodes import Level, Units
from before_care.lifecycle import IllegalTransition
from before_care.storage.accumulators import LedgerReceipt


class BillingService(Contract):
    code: Identifier
    side: Laterality
    levels: tuple[Level, ...]
    units: Units
    day: date


class PostedAmounts(Contract):
    patient_cents: int
    payer_cents: int
    deductible_cents: int
    row_version: int


class BillingCase(Contract):
    case_id: Identifier
    title: str
    state: str
    authorization_id: Identifier
    valid_from: date
    valid_through: date
    authorized: BillingService
    actual: BillingService | None = None
    billed: BillingService | None = None
    posted_amounts: PostedAmounts | None = None


class BillingInput(Contract):
    action: Literal["reconcile", "submit"]
    day: date
    side: Laterality
    units: Units




def posted_amounts(receipt: LedgerReceipt) -> PostedAmounts:
    amount = next((change.after for change in receipt.changes if change.after is not None), None)
    if amount is None:
        raise IllegalTransition("The adjudication has no posted amount")
    return PostedAmounts(
        patient_cents=amount.patient_responsibility_cents,
        payer_cents=amount.payer_responsibility_cents,
        deductible_cents=amount.deductible_credit_cents,
        row_version=receipt.snapshot.row_version,
    )


def _service(details: ServiceDetails, day: date) -> BillingService:
    return BillingService(
        code=details.service_id, side=details.laterality, levels=details.levels,
        units=details.units, day=day,
    )


def _view(work: Workbench, fixture: CaseFixture) -> BillingCase:
    case_id = fixture.episode.episode_id
    state = work.cases.workflow.get(case_id)
    auth = work.gateway._authorization(state)
    recorded = state.state in {
        "SERVICE_PERFORMED", "CLAIM_READY", "CLAIM_SUBMITTED", "ADJUDICATED", "CLOSED",
    }
    actual = work.cases.workflow.actual_service(case_id) if recorded else None
    billed = work.cases.workflow.claim_payload(case_id) if state.state in {
        "CLAIM_READY", "CLAIM_SUBMITTED", "ADJUDICATED", "CLOSED",
    } else None
    posted = (
        work.ledger.posted_adjudication(f"POST-{case_id}")
        if state.state in {"ADJUDICATED", "CLOSED"} else None
    )
    return BillingCase(
        case_id=case_id, title=fixture.title, state=state.state,
        authorization_id=auth.authorization_id,
        valid_from=auth.valid_from, valid_through=auth.valid_through,
        authorized=_service(auth.service, fixture.episode.request.intended_date or auth.valid_from),
        actual=_service(actual.service, actual.performed_on) if actual is not None else None,
        billed=_service(billed.service, billed.service_date) if billed is not None else None,
        posted_amounts=posted_amounts(posted[1]) if posted is not None else None,
    )


def add_billing_routes(
    app: FastAPI, prefix: str, work: Workbench,
    session_dep: Callable[..., Session], write_dep: Callable[..., Session],
) -> None:
    base = prefix + "/billing/claims"

    @app.get(base)
    def claims(
        active: Annotated[Session, Depends(session_dep)],
        limit: Annotated[int | None, Query(ge=1, le=50)] = None,
        offset: Annotated[int, Query(ge=0, le=5000)] = 0,
    ) -> tuple[BillingCase, ...]:
        ids = work.cases.assigned_ids(
            active.actor, "billing", work.cases.queue_limit(active.actor, limit), offset,
        )
        return tuple(_view(work, work.cases.require(active.actor, key, "billing")) for key in ids)

    @app.get(base + "/{case_id}")
    def billing_case(
        case_id: Identifier, active: Annotated[Session, Depends(session_dep)]
    ) -> BillingCase:
        return _view(work, work.cases.require(active.actor, case_id, "billing"))

    @app.post(base + "/{case_id}")
    def bill(
        case_id: Identifier, data: BillingInput, active: Annotated[Session, Depends(write_dep)]
    ) -> Reconciliation:
        fixture = work.cases.require(active.actor, case_id, "billing")
        state = work.cases.workflow.get(case_id)
        if state.state not in {"SERVICE_PERFORMED", "CLAIM_READY"}:
            raise IllegalTransition("A performed service is required before billing")
        auth = work.gateway._authorization(state)
        actual = work.cases.workflow.actual_service(case_id)
        claim = ClaimDraft(
            synthetic=True, case_id=case_id, claim_id="CLAIM-" + case_id,
            authorization_id=auth.authorization_id, service_date=data.day,
            service=actual.service.model_copy(
                update={"laterality": data.side, "units": data.units},
            ),
        )
        if data.action == "reconcile":
            return work.gateway.build_claim(claim, fixture.coverage, active.actor)
        work.gateway.submit_claim(claim, fixture.coverage, active.actor)
        return Reconciliation(allowed=True, mismatches=())

    @app.post(base + "/{case_id}/adjudicate")
    def post(case_id: Identifier, active: Annotated[Session, Depends(write_dep)]) -> PostedAmounts:
        fixture = work.cases.require(active.actor, case_id, "billing")
        return posted_amounts(work.adjudicate(fixture))
