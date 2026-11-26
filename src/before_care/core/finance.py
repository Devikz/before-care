"""Exact-cent fictional benefits and path-based cash expectations."""

import json
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, localcontext
from hashlib import sha256

from before_care.finance_contracts import (
    AccumulatorSnapshot,
    BenefitVariant,
    ClaimAllocation,
    Coinsurance,
    Copay,
    FinanceAssumptionSet,
)

BASIS = 10_000
DECIMAL_BASIS = Decimal(BASIS)


def allocate_claim(
    allowed_cents: int, benefit: BenefitVariant, snapshot: AccumulatorSnapshot
) -> ClaimAllocation:
    """Allocate a covered, in-network claim line against a read-only snapshot."""
    if benefit.plan_id != snapshot.plan_id:
        raise ValueError("benefit and accumulator must refer to the same plan")
    if type(allowed_cents) is not int or not 0 <= allowed_cents <= 9_007_199_254_740_991:
        raise ValueError("allowed amount must be a nonnegative integer number of cents")

    deductible_raw = (
        min(allowed_cents, snapshot.deductible_remaining_cents) if benefit.deductible_applies else 0
    )
    remainder = allowed_cents - deductible_raw
    match benefit.cost_share:
        case Copay(amount_cents=copay):
            share_raw = min(copay, remainder)
        case Coinsurance(rate_basis_points=rate):
            share_raw = (rate * remainder + BASIS // 2) // BASIS
        case _:
            share_raw = 0

    deductible = min(deductible_raw, snapshot.oop_remaining_cents)
    cost_share = min(share_raw, snapshot.oop_remaining_cents - deductible,
                     allowed_cents - deductible)
    patient = deductible + cost_share
    return ClaimAllocation(
        allowed_cents=allowed_cents,
        patient_responsibility_cents=patient,
        payer_responsibility_cents=allowed_cents - patient,
        deductible_credit_cents=deductible,
        out_of_pocket_credit_cents=patient,
    )


@dataclass(frozen=True)
class FinanceEstimate:
    assumptions_sha256: str
    expected_payer_cash_cents: int
    expected_patient_cash_cents: int
    pv_payer_cash_cents: int
    pv_patient_cash_cents: int
    expected_labor_cents: int
    expected_variable_delivery_cost_cents: int
    pv_variable_delivery_cost_cents: int
    pv_receipts_less_labor_cents: int
    pv_modeled_contribution_cents: int
    served_share: Decimal


@dataclass(frozen=True)
class FinanceDelta:
    baseline_sha256: str
    scenario_sha256: str
    pv_payer_cash_cents: int
    pv_patient_cash_cents: int
    expected_labor_cents: int
    pv_receipts_less_labor_cents: int
    pv_modeled_contribution_cents: int
    served_share: Decimal


@dataclass(frozen=True)
class _ExactTotals:
    payer: Decimal
    patient: Decimal
    payer_pv: Decimal
    patient_pv: Decimal
    labor: Decimal
    delivery: Decimal
    delivery_pv: Decimal
    receipts_less_labor: Decimal
    contribution: Decimal
    served: Decimal


def assumption_sha256(assumption: FinanceAssumptionSet) -> str:
    body = json.dumps(
        assumption.model_dump(mode="json"),
        sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    )
    return sha256(body.encode("utf-8")).hexdigest()


def _probability(value: int) -> Decimal:
    return Decimal(value) / DECIMAL_BASIS


def _round_cents(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _episode_totals(
    assumptions: FinanceAssumptionSet,
    benefit: BenefitVariant,
    snapshot: AccumulatorSnapshot,
) -> _ExactTotals:
    paths = (
        assumptions.first_pass, assumptions.pend_recovered,
        assumptions.denial_recovered, assumptions.unrecovered,
    )
    with localcontext() as context:
        context.prec = 50
        served = payer = patient = payer_pv = patient_pv = Decimal(0)
        labor = delivery = delivery_pv = Decimal(0)
        annual_factor = 1 + _probability(assumptions.annual_discount_rate_bps)

        def discount(days: int) -> Decimal:
            return annual_factor ** (-Decimal(days) / Decimal(365))

        for path in paths:
            probability = _probability(path.probability_bps)
            service = probability * _probability(path.service_completion_bps)
            paid = service * _probability(path.paid_claim_bps)
            allocation = allocate_claim(path.allowed_cents, benefit, snapshot)
            conditional_payer = paid * allocation.payer_responsibility_cents
            conditional_patient = (
                paid * allocation.patient_responsibility_cents
                * _probability(path.patient_collection_bps)
            )
            incurred_delivery = service * path.variable_service_cost_cents
            payer_day = path.service_delay_days + path.payer_delay_days
            patient_day = payer_day + path.patient_delay_days
            served += service
            payer += conditional_payer
            patient += conditional_patient
            payer_pv += discount(payer_day) * conditional_payer
            patient_pv += discount(patient_day) * conditional_patient
            labor += probability * path.labor_minutes * assumptions.loaded_labor_cents_per_hour / 60
            delivery += incurred_delivery
            delivery_pv += discount(path.service_delay_days) * incurred_delivery

        receipts_less_labor = payer_pv + patient_pv - labor
        return _ExactTotals(
            payer, patient, payer_pv, patient_pv, labor, delivery, delivery_pv,
            receipts_less_labor, receipts_less_labor - delivery_pv, served,
        )


def estimate_episode(
    assumptions: FinanceAssumptionSet,
    benefit: BenefitVariant,
    snapshot: AccumulatorSnapshot,
) -> FinanceEstimate:
    """Calculate conditional branch receipts, delivery costs and access without posting cash."""
    exact = _episode_totals(assumptions, benefit, snapshot)
    return FinanceEstimate(
        assumptions_sha256=assumption_sha256(assumptions),
        expected_payer_cash_cents=_round_cents(exact.payer),
        expected_patient_cash_cents=_round_cents(exact.patient),
        pv_payer_cash_cents=_round_cents(exact.payer_pv),
        pv_patient_cash_cents=_round_cents(exact.patient_pv),
        expected_labor_cents=_round_cents(exact.labor),
        expected_variable_delivery_cost_cents=_round_cents(exact.delivery),
        pv_variable_delivery_cost_cents=_round_cents(exact.delivery_pv),
        pv_receipts_less_labor_cents=_round_cents(exact.receipts_less_labor),
        pv_modeled_contribution_cents=_round_cents(exact.contribution),
        served_share=exact.served.quantize(Decimal("0.00000001")),
    )


def compare_scenarios(
    baseline: FinanceAssumptionSet,
    scenario: FinanceAssumptionSet,
    benefit: BenefitVariant,
    snapshot: AccumulatorSnapshot,
) -> FinanceDelta:
    """Calculate differences before rounding amounts for display."""
    before = _episode_totals(baseline, benefit, snapshot)
    after = _episode_totals(scenario, benefit, snapshot)
    with localcontext() as context:
        context.prec = 50
        return FinanceDelta(
            baseline_sha256=assumption_sha256(baseline),
            scenario_sha256=assumption_sha256(scenario),
            pv_payer_cash_cents=_round_cents(after.payer_pv - before.payer_pv),
            pv_patient_cash_cents=_round_cents(after.patient_pv - before.patient_pv),
            expected_labor_cents=_round_cents(after.labor - before.labor),
            pv_receipts_less_labor_cents=_round_cents(
                after.receipts_less_labor - before.receipts_less_labor
            ),
            pv_modeled_contribution_cents=_round_cents(after.contribution - before.contribution),
            served_share=(after.served - before.served).quantize(Decimal("0.00000001")),
        )
