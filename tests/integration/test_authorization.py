import json
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

import pytest

from before_care.core.authorization import (
    ActualService,
    ClaimDraft,
    DraftBasis,
    DraftPayload,
    Mismatch,
    payload_sha256,
    reconcile_claim,
)
from before_care.episodes import CoverageRecord
from before_care.finance_contracts import BenefitCatalog
from before_care.lifecycle import Actor, IllegalTransition, WorkflowCommand, WorkflowConflict
from before_care.mock_payer.gateway import MockPayer, MockPayerTimeout, Receipt, Scenario
from before_care.services.authorization import AuthorizationWorkflow
from before_care.storage.accumulators import AccumulatorLedger, Adjudication, LedgerKey
from before_care.storage.workflow import WorkflowStore

ROOT = Path(__file__).resolve().parents[2]
PREPARER = Actor(actor_id="SPECIALIST-A", role="specialist")
REVIEWER = Actor(actor_id="SPECIALIST-B", role="specialist")
TODAY = date(2026, 4, 18)
SERVICE = date(2026, 4, 22)
KEY = "PAYER-KEY-ONE"

type Setup = tuple[AuthorizationWorkflow, DraftBasis, CoverageRecord]


@pytest.fixture
def setup(tmp_path: Path) -> Setup:
    workflow = WorkflowStore(tmp_path / "workflow.sqlite")
    payer = MockPayer(tmp_path / "mock.sqlite")
    service = AuthorizationWorkflow(workflow, payer)
    contract = json.loads((ROOT / "tests/fixtures/contracts/golden.json").read_text())
    coverage = CoverageRecord.model_validate(contract["CoverageRecord"])
    basis = DraftBasis.model_validate({
        "synthetic": True, "case_id": "CASE-FACET-A",
        "service": {
            "member_id": coverage.patient_id, "coverage_id": coverage.coverage_id,
            "service_id": "PROC-LUMBAR-MBB", "site": "hospital_outpatient", "laterality": "right",
            "levels": ["L4-L5"], "units": 1, "rendering_provider_id": "SYN-PROVIDER-A",
        },
        "payer_id": coverage.payer_id, "plan_id": coverage.plan_id,
        "intended_date": SERVICE, "policy_family": "BC-FACET", "policy_version": "2026.1",
        "policy_sha256": "a" * 64, "benefit_sha256": "b" * 64, "assumptions_sha256": "c" * 64,
        "evidence_snapshot_sha256": "d" * 64, "documents": contract["Episode"]["documents"],
        "structured_sources": [],
    })
    workflow.create(basis.case_id, PREPARER)
    return service, basis, coverage


def advance(service: AuthorizationWorkflow, basis: DraftBasis, event: str) -> None:
    snapshot = service.workflow.get(basis.case_id)
    service.workflow.advance(basis.case_id, WorkflowCommand(
        event=event, actor=PREPARER, expected_row_version=snapshot.row_version,
    ))


def prepare(service: AuthorizationWorkflow, basis: DraftBasis) -> DraftPayload:
    for event in ("resolve", "review_evidence"):
        advance(service, basis, event)
    return service.prepare(
        basis, actor=PREPARER, expected_version=service.workflow.get(basis.case_id).row_version
    )


def approve(service: AuthorizationWorkflow, draft: DraftPayload) -> None:
    service.approve(
        draft.basis,
        actor=REVIEWER,
        expected_version=service.workflow.get(draft.basis.case_id).row_version,
        draft_version=draft.version, approved_sha256=payload_sha256(draft),
    )


def submit(
    service: AuthorizationWorkflow, basis: DraftBasis,
    scenario: Scenario = Scenario.APPROVE, *, key: str = KEY,
) -> Receipt:
    return service.submit(
        basis, actor=PREPARER, key=key, decided_on=TODAY, scenario=scenario
    ).receipt


def test_approval_requires_exact_current_context_and_payload(setup: Setup) -> None:
    service, basis, _ = setup
    draft = prepare(service, basis)
    pending = service.workflow.get(basis.case_id)
    with pytest.raises(WorkflowConflict, match="displayed"):
        service.approve(
            basis, actor=REVIEWER, expected_version=pending.row_version,
            draft_version=draft.version, approved_sha256="f" * 64,
        )
    changed = basis.model_copy(update={"evidence_snapshot_sha256": "f" * 64})
    with pytest.raises(WorkflowConflict, match="current case context"):
        service.approve(
            changed, actor=REVIEWER, expected_version=pending.row_version,
            draft_version=draft.version, approved_sha256=payload_sha256(draft),
        )
    assert service.workflow.get(basis.case_id) == pending
    assert service.payer.lookup(KEY) is None
    approve(service, draft)
    with pytest.raises(WorkflowConflict, match="current case context"):
        submit(service, changed)
    assert service.payer.lookup(KEY) is None


def test_timeout_before_receipt_requires_explicit_retry_with_same_key(setup: Setup) -> None:
    service, basis, _ = setup
    draft = prepare(service, basis)
    approve(service, draft)
    with pytest.raises(MockPayerTimeout):
        submit(service, basis, Scenario.TIMEOUT_BEFORE)
    assert service.workflow.get(basis.case_id).state == "SUBMITTING"
    assert service.workflow.submission_key(basis.case_id, draft.version) == KEY
    assert service.recover_receipt(basis.case_id) is None
    with pytest.raises(WorkflowConflict, match="receipt key"):
        submit(service, basis, key="PAYER-KEY-OTHER")
    original = submit(service, basis)
    retry = service.submit(basis, actor=PREPARER, key=KEY, decided_on=TODAY, scenario=Scenario.DENY)
    assert retry.duplicate and retry.receipt == original
    assert service.workflow.get(basis.case_id).state == "PAYER_APPROVED"


def test_restart_recovers_saved_receipt_after_lost_response(setup: Setup) -> None:
    service, basis, _ = setup
    approve(service, prepare(service, basis))
    with pytest.raises(MockPayerTimeout):
        submit(service, basis, Scenario.TIMEOUT_AFTER)
    assert service.workflow.get(basis.case_id).state == "SUBMITTING"
    restart = AuthorizationWorkflow(
        WorkflowStore(service.workflow.database), MockPayer(service.payer.database)
    )
    receipt = restart.recover_receipt(basis.case_id)
    assert receipt and receipt.outcome == "approved"
    assert restart.workflow.get(basis.case_id).state == "PAYER_APPROVED"


@pytest.mark.parametrize(("scenario", "state", "revision"), [
    (Scenario.PEND, "PENDED", "revise_pended"),
    (Scenario.DENY, "DENIED", "revise_denied"),
])
def test_resubmission_uses_new_version_and_preserves_original_receipt(
    setup: Setup, scenario: Scenario, state: str, revision: str,
) -> None:
    service, basis, _ = setup
    first = prepare(service, basis)
    approve(service, first)
    old = submit(service, basis, scenario)
    assert service.workflow.get(basis.case_id).state == state
    if scenario is Scenario.PEND:
        assert old.respond_by == TODAY + timedelta(days=7)

    advance(service, basis, revision)
    changed = basis.model_copy(update={"evidence_snapshot_sha256": "f" * 64})
    revised = prepare(service, changed)
    assert revised.version == first.version + 1
    assert payload_sha256(first) != payload_sha256(revised)
    with pytest.raises(IllegalTransition):
        submit(service, changed, key="PAYER-KEY-NEW")
    approve(service, revised)
    new = submit(service, changed, key="PAYER-KEY-NEW")
    assert new.outcome == "approved" and new.receipt_id != old.receipt_id
    assert service.payer.lookup(KEY) == old


def test_invalid_payer_response_routes_to_failed_safe(setup: Setup) -> None:
    service, basis, _ = setup
    approve(service, prepare(service, basis))
    receipt = submit(service, basis, Scenario.INVALID)
    assert receipt.outcome == "invalid"
    assert service.workflow.get(basis.case_id).state == "FAILED_SAFE"


def performed(
    service: AuthorizationWorkflow, basis: DraftBasis, performed_on: date = SERVICE
) -> tuple[Receipt, ActualService, ClaimDraft]:
    approve(service, prepare(service, basis))
    receipt = submit(service, basis)
    assert receipt.authorization is not None
    with pytest.raises(IllegalTransition, match="validity"):
        service.schedule(basis.case_id, receipt.authorization.valid_through + timedelta(days=1),
                         PREPARER)
    service.schedule(basis.case_id, SERVICE, PREPARER)
    actual = ActualService(
        synthetic=True, case_id=basis.case_id, service=basis.service, performed_on=performed_on
    )
    service.record_actual_service(actual, PREPARER)
    claim = ClaimDraft(
        synthetic=True, claim_id="CLAIM-VALID", case_id=basis.case_id,
        authorization_id=receipt.authorization.authorization_id, service=basis.service,
        service_date=performed_on,
    )
    return receipt, actual, claim


@pytest.mark.parametrize(("field", "value", "expected"), [
    ("member_id", "SYN-MEMBER-OTHER", Mismatch.MEMBER),
    ("coverage_id", "COVERAGE-XYZ", Mismatch.COVERAGE),
    ("service_id", "PROC-LUMBAR-RFA", Mismatch.SERVICE),
    ("units", 2, Mismatch.UNITS),
    ("site", "office", Mismatch.SITE),
    ("rendering_provider_id", "SYN-PROVIDER-B", Mismatch.PROVIDER),
    ("laterality", "left", Mismatch.LATERALITY),
    ("levels", ["L2-L3"], Mismatch.LEVELS),
])
def test_claim_projection_matches_authorization_and_actual_service(
    setup: Setup, field: str, value: object, expected: Mismatch,
) -> None:
    service, basis, coverage = setup
    _, _, claim = performed(service, basis)
    raw = claim.model_dump(mode="json")
    raw["service"][field] = value
    invalid = ClaimDraft.model_validate(raw)
    blocked = service.build_claim(invalid, coverage, PREPARER)
    assert not blocked.allowed and expected in blocked.mismatches
    assert service.workflow.get(basis.case_id).state == "SERVICE_PERFORMED"
    with pytest.raises(IllegalTransition, match="unresolved"):
        service.submit_claim(invalid, coverage, PREPARER)


def test_claim_date_and_payload_change_block_submission(setup: Setup) -> None:
    service, basis, coverage = setup
    receipt, actual, claim = performed(service, basis)
    assert receipt.authorization
    assert WorkflowStore(service.workflow.database).actual_service(basis.case_id) == actual
    bad_day = claim.model_copy(update={"service_date": date(2026, 4, 23)})
    assert Mismatch.DATES in service.build_claim(bad_day, coverage, PREPARER).mismatches
    assert service.build_claim(claim, coverage, PREPARER).allowed
    changed = claim.model_copy(update={"claim_id": "CLAIM-CHANGED"})
    with pytest.raises(WorkflowConflict, match="reconciled version"):
        service.submit_claim(changed, coverage, PREPARER)
    assert service.submit_claim(claim, coverage, PREPARER).state == "CLAIM_SUBMITTED"


def test_expired_authorization_blocks_claim_and_preserves_service(setup: Setup) -> None:
    service, basis, coverage = setup
    day = SERVICE + timedelta(days=31)
    receipt, actual, claim = performed(service, basis, day)
    assert receipt.authorization is not None
    assert receipt.authorization.covers(receipt.authorization.valid_through)
    assert not receipt.authorization.covers(day)
    assert reconcile_claim(receipt.authorization, actual, claim, coverage).mismatches == (
        Mismatch.DATES,
    )
    assert not service.build_claim(claim, coverage, PREPARER).allowed
    assert service.workflow.get(basis.case_id).state == "SERVICE_PERFORMED"


def submitted_line(
    setup: Setup, *, outcome: str = "covered_in_network",
) -> tuple[AccumulatorLedger, Adjudication]:
    service, basis, coverage = setup
    _, _, claim = performed(service, basis)
    assert service.build_claim(claim, coverage, PREPARER).allowed
    service.submit_claim(claim, coverage, PREPARER)
    ledger = AccumulatorLedger(service.workflow.database)
    catalog_file = ROOT / "policy/benefit-variants.json"
    benefit = BenefitCatalog.model_validate_json(catalog_file.read_bytes()).variants[0]
    key = LedgerKey(member_id=coverage.patient_id, plan_id=coverage.plan_id, benefit_year=2026)
    ledger.open_year(key, benefit)
    event = Adjudication.model_validate({
        "kind": "adjudicate", "ledger": key, "event_id": "ADJ-SYN-ONE",
        "idempotency_key": "IDEM-ADJ-SYN-ONE", "at": "2026-04-23T17:00:00Z",
        "claim_line_id": f"{claim.claim_id}-LINE-1", "service_date": claim.service_date,
        "allowed_cents": 100000, "outcome": outcome,
    })
    return ledger, event


def test_submitted_claim_posts_once_and_recovers_after_event_failure(setup: Setup) -> None:
    service, basis, _ = setup
    ledger, event = submitted_line(setup)
    with closing(sqlite3.connect(service.workflow.database)) as connection:
        connection.executescript("""
            CREATE TRIGGER fixture_adjudication_failure BEFORE INSERT ON workflow_events
            WHEN NEW.event = 'adjudicate_claim'
            BEGIN SELECT RAISE(ABORT, 'fixture adjudication failure'); END;
        """)
    with pytest.raises(sqlite3.IntegrityError, match="fixture adjudication"):
        service.adjudicate_claim(basis.case_id, event, ledger, expected_accumulator_version=1)
    assert ledger.current(event.ledger).oop_remaining_cents == 385000
    assert service.workflow.get(basis.case_id).state == "CLAIM_SUBMITTED"
    with closing(sqlite3.connect(service.workflow.database)) as connection:
        connection.execute("DROP TRIGGER fixture_adjudication_failure")
    receipt = service.adjudicate_claim(
        basis.case_id, event, ledger, expected_accumulator_version=1,
    )
    assert receipt.snapshot.oop_remaining_cents == 385000
    assert service.workflow.get(basis.case_id).state == "ADJUDICATED"
    assert service.adjudicate_claim(
        basis.case_id, event, ledger, expected_accumulator_version=1,
    ) == receipt
    assert ledger.current(event.ledger).row_version == 2


def test_denied_claim_has_no_allocation_or_patient_obligation(setup: Setup) -> None:
    service, basis, _ = setup
    ledger, event = submitted_line(setup, outcome="denied")
    receipt = service.adjudicate_claim(
        basis.case_id, event, ledger, expected_accumulator_version=1
    )
    assert receipt.changes == ()
    assert receipt.snapshot.oop_remaining_cents == 400000
