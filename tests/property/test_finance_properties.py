from collections.abc import Sequence
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from before_care.core.finance import allocate_claim, estimate_episode
from before_care.finance_contracts import (
    AccumulatorSnapshot,
    AuthorizationPath,
    BenefitVariant,
    Coinsurance,
    Copay,
    FinanceAssumptionSet,
    NoCostShare,
)

ROOT = Path(__file__).resolve().parents[2]
ASSUMPTIONS = FinanceAssumptionSet.model_validate_json(
    (ROOT / "assumptions/facet-reference-v1.json").read_bytes()
)


def fixture_snapshot(deductible: int, oop: int) -> AccumulatorSnapshot:
    return AccumulatorSnapshot(
        member_id="SYN-PROP", plan_id="DEMO-PROP", benefit_year=2026, row_version=1,
        deductible_remaining_cents=deductible, oop_remaining_cents=oop,
    )


@settings(max_examples=6000, deadline=None, derandomize=True, database=None)
@given(
    allowed=st.integers(min_value=0, max_value=9_007_199_254_740_991),
    deductible=st.integers(min_value=0, max_value=9_007_199_254_740_991),
    oop=st.integers(min_value=0, max_value=9_007_199_254_740_991),
    variable=st.integers(min_value=0, max_value=10000),
    deductible_applies=st.booleans(),
    style=st.sampled_from(("copay", "coinsurance", "none")),
)
def test_claim_conservation_and_accumulator_invariants(
    allowed: int, deductible: int, oop: int, variable: int, deductible_applies: bool, style: str,
) -> None:
    match style:
        case "copay":
            share = Copay(kind="copay", amount_cents=variable)
        case "coinsurance":
            share = Coinsurance(kind="coinsurance", rate_basis_points=variable)
        case _:
            share = NoCostShare(kind="none")
    benefit = BenefitVariant(
        plan_id="DEMO-PROP", label="Fictional property case", cost_share=share,
        deductible_applies=deductible_applies,
        annual_deductible_cents=deductible if deductible_applies else 0,
        annual_out_of_pocket_cap_cents=oop,
    )
    snapshot = fixture_snapshot(deductible if deductible_applies else 0, oop)
    result = allocate_claim(allowed, benefit, snapshot)
    assert result.payer_responsibility_cents + result.patient_responsibility_cents == allowed
    assert 0 <= result.patient_responsibility_cents <= min(allowed, oop)
    assert 0 <= result.payer_responsibility_cents <= allowed
    assert 0 <= result.deductible_credit_cents <= snapshot.deductible_remaining_cents
    assert 0 <= result.out_of_pocket_credit_cents <= oop
    if not deductible_applies:
        assert result.deductible_credit_cents == 0


@settings(max_examples=4000, deadline=None, derandomize=True, database=None)
@given(
    thresholds=st.lists(st.integers(min_value=0, max_value=10000), min_size=3, max_size=3),
    service=st.integers(min_value=0, max_value=10000),
    paid=st.integers(min_value=0, max_value=10000),
    collection=st.integers(min_value=0, max_value=10000),
    annual=st.integers(min_value=0, max_value=10000),
    timing=st.integers(min_value=0, max_value=3650),
)
def test_path_pv_and_served_share_invariants(
    thresholds: Sequence[int], service: int, paid: int, collection: int, annual: int, timing: int,
) -> None:
    a, b, c = sorted(thresholds)
    paths = (
        ASSUMPTIONS.first_pass, ASSUMPTIONS.pend_recovered,
        ASSUMPTIONS.denial_recovered, ASSUMPTIONS.unrecovered,
    )
    terms = [
        AuthorizationPath.model_validate({
            **path.model_dump(mode="json"),
            "probability_bps": probability,
            "service_completion_bps": service if sequence < 3 else 0,
            "paid_claim_bps": paid,
            "patient_collection_bps": collection,
            "payer_delay_days": timing,
        })
        for sequence, (path, probability) in enumerate(
            zip(paths, (a, b - a, c - b, 10000 - c), strict=True)
        )
    ]
    assumed = FinanceAssumptionSet.model_validate({
        **ASSUMPTIONS.model_dump(mode="json"), "annual_discount_rate_bps": annual,
        **dict(zip(
            ("first_pass", "pend_recovered", "denial_recovered", "unrecovered"), terms,
            strict=True,
        )),
    })
    variant = BenefitVariant(
        plan_id="DEMO-PROP", label="Fictional property case",
        cost_share=Copay(kind="copay", amount_cents=15000), deductible_applies=False,
        annual_deductible_cents=0, annual_out_of_pocket_cap_cents=400000,
    )
    results = estimate_episode(assumed, variant, fixture_snapshot(0, 400000))
    assert 0 <= results.served_share <= 1
    assert 0 <= results.pv_payer_cash_cents <= results.expected_payer_cash_cents
    assert 0 <= results.pv_patient_cash_cents <= results.expected_patient_cash_cents
    assert 0 <= results.pv_variable_delivery_cost_cents <= (
        results.expected_variable_delivery_cost_cents
    )
    assert results.pv_modeled_contribution_cents <= results.pv_receipts_less_labor_cents
