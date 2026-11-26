from decimal import Decimal
from pathlib import Path

import pytest

from before_care.core.finance import allocate_claim, compare_scenarios, estimate_episode
from before_care.finance_contracts import (
    AccumulatorSnapshot,
    BenefitCatalog,
    BenefitVariant,
    Coinsurance,
    FinanceAssumptionSet,
)

ROOT = Path(__file__).resolve().parents[2]


def plan(plan_index: int) -> BenefitVariant:
    raw = (ROOT / "policy/benefit-variants.json").read_bytes()
    return BenefitCatalog.model_validate_json(raw).variants[plan_index]


def balances(benefit: BenefitVariant, deductible: int, oop: int) -> AccumulatorSnapshot:
    return AccumulatorSnapshot(
        member_id="SYN-MEMBER", plan_id=benefit.plan_id, benefit_year=2026, row_version=1,
        deductible_remaining_cents=deductible, oop_remaining_cents=oop,
    )


def load_assumptions(name: str) -> FinanceAssumptionSet:
    path = ROOT / "assumptions" / f"facet-{name}-v1.json"
    return FinanceAssumptionSet.model_validate_json(path.read_bytes())


def test_deductible_credit_limited_by_paid_out_of_pocket_capacity() -> None:
    variant = plan(1)
    snapshot = balances(variant, 20000, 5000)
    allocated = allocate_claim(100000, variant, snapshot)
    assert allocated.patient_responsibility_cents == 5000
    assert allocated.payer_responsibility_cents == 95000
    assert allocated.deductible_credit_cents == 5000
    assert snapshot.deductible_remaining_cents == 20000


def test_half_up_rounding_and_zero_edge_cases() -> None:
    variant = plan(1).model_copy(update={"cost_share": Coinsurance(
        kind="coinsurance", rate_basis_points=5000,
    )})
    assert allocate_claim(1, variant, balances(variant, 0, 100)).patient_responsibility_cents == 1
    assert allocate_claim(10, variant, balances(variant, 0, 0)).payer_responsibility_cents == 10
    assert allocate_claim(0, variant, balances(variant, 100, 100)).patient_responsibility_cents == 0


def test_simulated_copay_cannot_exceed_allowed_amount() -> None:
    variant = plan(0)
    allocated = allocate_claim(5000, variant, balances(variant, 0, 20000))
    assert allocated.patient_responsibility_cents == allocated.allowed_cents == 5000
    assert allocated.payer_responsibility_cents == 0


@pytest.mark.parametrize("invalid", [-1, 1.25, True, 9_007_199_254_740_992])
def test_invalid_cents_do_not_enter_the_calculation(invalid: int) -> None:
    variant = plan(0)
    with pytest.raises(ValueError, match="integer"):
        allocate_claim(invalid, variant, balances(variant, 0, 10000))


def test_worked_reference_and_documentation_scenario() -> None:
    variant = plan(0)
    snapshot = balances(variant, 0, 400000)
    baseline = load_assumptions("reference")
    scenario = load_assumptions("documentation-scenario")
    base = estimate_episode(baseline, variant, snapshot)
    alternative = estimate_episode(scenario, variant, snapshot)
    difference = compare_scenarios(baseline, scenario, variant, snapshot)
    assert (
        base.expected_payer_cash_cents, base.expected_patient_cash_cents,
        base.pv_payer_cash_cents, base.pv_patient_cash_cents, base.expected_labor_cents,
        base.served_share,
    ) == (71567, 7578, 71058, 7382, 2103, Decimal("0.868"))
    assert alternative.pv_payer_cash_cents - base.pv_payer_cash_cents == 1244
    assert difference.pv_payer_cash_cents == 1243
    assert difference.pv_patient_cash_cents == 129
    assert difference.expected_labor_cents == 450
    assert difference.pv_receipts_less_labor_cents == 922
    assert difference.served_share == Decimal("0.015")
    assert base.pv_modeled_contribution_cents == 46039
    assert base.assumptions_sha256 != alternative.assumptions_sha256
