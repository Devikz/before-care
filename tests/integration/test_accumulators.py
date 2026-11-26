import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier

import pytest
from pydantic import ValidationError

from before_care.finance_contracts import BenefitCatalog, BenefitVariant
from before_care.storage.accumulators import (
    AccumulatorLedger,
    Adjudication,
    AllocationChange,
    LedgerConflict,
    LedgerKey,
    LedgerReceipt,
    Reversal,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def account(tmp_path: Path) -> tuple[AccumulatorLedger, LedgerKey, BenefitVariant]:
    input_file = ROOT / "policy/benefit-variants.json"
    catalog = BenefitCatalog.model_validate_json(input_file.read_bytes())
    benefit = catalog.variants[1]
    ledger = AccumulatorLedger(tmp_path / "finance.sqlite")
    key = LedgerKey(member_id="SYN-LEDGER", plan_id=benefit.plan_id, benefit_year=2026)
    ledger.open_year(key, benefit)
    return ledger, key, benefit


def adjudication(key: LedgerKey, suffix: str, **change: object) -> Adjudication:
    return Adjudication.model_validate({
        "ledger": key, "kind": "adjudicate", "event_id": f"EVENT-{suffix}",
        "idempotency_key": f"RECEIPT-{suffix}", "claim_line_id": f"LINE-{suffix}",
        "at": f"{key.benefit_year}-05-20T15:00:00Z",
        "service_date": f"{key.benefit_year}-05-19",
        "allowed_cents": 10000, "outcome": "covered_in_network", **change,
    })


def reversal(key: LedgerKey, event_id: str, suffix: str) -> Reversal:
    return Reversal.model_validate({
        "ledger": key, "kind": "reverse", "event_id": f"REVERSAL-{suffix}",
        "idempotency_key": f"REVERSE-KEY-{suffix}", "original_event_id": event_id,
        "at": "2026-06-20T15:00:00Z", "reason": "void",
    })


def allocation(receipt: LedgerReceipt, claim_line_id: str) -> AllocationChange:
    return next(item for item in receipt.changes if item.claim_line_id == claim_line_id)


def test_only_one_adjudication_per_line_and_idempotent_receipt(account) -> None:
    ledger, key, _ = account
    event = adjudication(key, "ONE")
    first = ledger.post(event, expected_row_version=1)
    assert first.snapshot.deductible_remaining_cents == 14000
    assert ledger.post(event, expected_row_version=1) == first
    assert ledger.current(key).row_version == 2
    with pytest.raises(LedgerConflict, match="different event"):
        ledger.post(event.model_copy(update={"allowed_cents": 12000}), expected_row_version=2)
    other = adjudication(key, "TWO", claim_line_id=event.claim_line_id)
    with pytest.raises(LedgerConflict, match="final receipt"):
        ledger.post(other, expected_row_version=2)


def test_reversal_restores_balance_and_recomputes_later_lines(account) -> None:
    ledger, key, _ = account
    first = adjudication(key, "ONE")
    second = adjudication(key, "TWO", allowed_cents=20000, at="2026-05-21T15:00:00Z")
    ledger.post(first, expected_row_version=1)
    combined = ledger.post(second, expected_row_version=2)
    assert combined.snapshot.deductible_remaining_cents == 0
    adj = allocation(combined, second.claim_line_id).after
    assert adj and adj.patient_responsibility_cents == 15200

    correction = reversal(key, first.event_id, "ONE")
    corrected = ledger.post(correction, expected_row_version=3)
    assert corrected.snapshot.deductible_remaining_cents == 4000
    assert allocation(corrected, first.claim_line_id).after is None
    line = allocation(corrected, second.claim_line_id)
    assert line.before and line.before.patient_responsibility_cents == 15200
    assert line.after and line.after.patient_responsibility_cents == 20000
    assert ledger.post(correction, expected_row_version=1) == corrected
    with pytest.raises(LedgerConflict, match="already reversed"):
        ledger.post(reversal(key, first.event_id, "NEW"), expected_row_version=4)


def test_late_posting_replays_in_adjudication_time_order(account) -> None:
    ledger, key, _ = account
    later = adjudication(key, "TWO", allowed_cents=20000, at="2026-05-21T15:00:00Z")
    result = ledger.post(later, expected_row_version=1)
    earlier = adjudication(key, "ONE", at="2026-05-20T15:00:00Z")
    revision = ledger.post(earlier, expected_row_version=2)
    corrected = allocation(revision, later.claim_line_id)
    assert corrected.before and corrected.before.patient_responsibility_cents == 20000
    assert corrected.after and corrected.after.patient_responsibility_cents == 15200
    assert ledger.post(later, expected_row_version=3) == result
    assert ledger.current(key) == revision.snapshot


@pytest.mark.parametrize("outcome", ["denied", "noncovered", "out_of_network"])
def test_ineligible_claim_does_not_post_balances_or_liability(account, outcome: str) -> None:
    ledger, key, _ = account
    initial = ledger.current(key)
    result = ledger.post(adjudication(key, "ONE", outcome=outcome), expected_row_version=1)
    assert result.changes == ()
    assert result.snapshot.oop_remaining_cents == initial.oop_remaining_cents
    assert result.snapshot.deductible_remaining_cents == initial.deductible_remaining_cents


def test_oop_capacity_is_consumed_before_unpaid_deductible(
    tmp_path: Path,
) -> None:
    benefit = BenefitCatalog.model_validate_json(
        (ROOT / "policy/benefit-variants.json").read_bytes()
    ).variants[1]
    key = LedgerKey(member_id="SYN-OOP", plan_id=benefit.plan_id, benefit_year=2026)
    ledger = AccumulatorLedger(tmp_path / "oop.sqlite")
    ledger.open_year(key, benefit, deductible_remaining_cents=20000, oop_remaining_cents=5000)
    first = ledger.post(adjudication(key, "ONE", allowed_cents=100000), expected_row_version=1)
    assert first.snapshot.deductible_remaining_cents == 15000
    assert first.snapshot.oop_remaining_cents == 0
    second = ledger.post(adjudication(key, "TWO"), expected_row_version=2)
    assert second.snapshot.deductible_remaining_cents == 15000
    allocated = allocation(second, "LINE-TWO").after
    assert allocated and allocated.patient_responsibility_cents == 0


def test_benefit_year_and_plan_switch_isolate_yearly_balances(account) -> None:
    ledger, key, benefit = account
    ledger.post(adjudication(key, "OLD"), expected_row_version=1)
    future = key.model_copy(update={"benefit_year": 2027})
    assert ledger.open_year(future, benefit).deductible_remaining_cents == 24000

    fixed = BenefitCatalog.model_validate_json(
        (ROOT / "policy/benefit-variants.json").read_bytes()
    ).variants[0]
    switched = key.model_copy(update={"plan_id": fixed.plan_id})
    assert ledger.open_year(switched, fixed).oop_remaining_cents == 400000
    assert ledger.current(key).deductible_remaining_cents == 14000
    with pytest.raises(ValidationError, match="different benefit year"):
        adjudication(future, "WRONG", service_date="2026-12-31")
    with pytest.raises(LedgerConflict, match="opening terms"):
        ledger.open_year(key, benefit, deductible_remaining_cents=10000)


def test_concurrent_different_receipts_on_same_version_only_post_once(account) -> None:
    ledger, key, _ = account
    barrier = Barrier(2)

    def post(suffix: str) -> str:
        barrier.wait(timeout=5)
        try:
            ledger.post(adjudication(key, suffix), expected_row_version=1)
        except LedgerConflict:
            return "conflict"
        return "posted"

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(post, ("ONE", "TWO")))
    assert sorted(results) == ["conflict", "posted"]
    assert ledger.current(key).deductible_remaining_cents == 14000


def test_event_insert_failure_rolls_back_balances_and_leaves_key_reusable(account) -> None:
    ledger, key, _ = account
    with closing(sqlite3.connect(ledger.database)) as connection:
        connection.executescript("""
          CREATE TRIGGER synthetic_receipt_failure BEFORE INSERT ON accumulator_events
          BEGIN SELECT RAISE(ABORT, 'synthetic receipt error'); END;
        """)
    event = adjudication(key, "ONE")
    with pytest.raises(sqlite3.IntegrityError, match="synthetic receipt error"):
        ledger.post(event, expected_row_version=1)
    assert ledger.current(key).row_version == 1
    with closing(sqlite3.connect(ledger.database)) as connection:
        connection.execute("DROP TRIGGER synthetic_receipt_failure")
    assert ledger.post(event, expected_row_version=1).snapshot.row_version == 2
