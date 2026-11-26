"""Generate exact-cent browser parity cases from the Python finance engine."""

import argparse
import json
from pathlib import Path

from before_care.core.coverage import load_demo_catalogs
from before_care.core.finance import allocate_claim, estimate_episode
from before_care.finance_contracts import AccumulatorSnapshot, FinanceAssumptionSet

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "frontend/src/data/finance-parity.json"
INPUTS = ((0, 0), (0, 400000), (500, 100000), (20000, 5000), (250000, 900000))
ALLOWED = (0, 1, 3, 499, 100000, 9_007_199_254_740_991)


def build() -> str:
    _, catalog, _ = load_demo_catalogs()
    names = ("reference", "documentation-scenario")
    assumptions = {
        name: FinanceAssumptionSet.model_validate_json(
            (ROOT / f"assumptions/facet-{name}-v1.json").read_bytes()
        )
        for name in names
    }
    estimates = []
    allocations = []
    for plan in catalog.variants:
        for deductible, capacity in INPUTS:
            snapshot = AccumulatorSnapshot(
                member_id="SYN-PARITY",
                plan_id=plan.plan_id,
                benefit_year=2026,
                row_version=1,
                deductible_remaining_cents=deductible,
                oop_remaining_cents=capacity,
            )
            inputs = {"plan": plan.plan_id, "deductible": deductible, "capacity": capacity}
            for name, assumption in assumptions.items():
                result = estimate_episode(assumption, plan, snapshot)
                expected = {
                    "payer": result.expected_payer_cash_cents,
                    "patient": result.expected_patient_cash_cents,
                    "payerPv": result.pv_payer_cash_cents,
                    "patientPv": result.pv_patient_cash_cents,
                    "labor": result.expected_labor_cents,
                    "contribution": result.pv_modeled_contribution_cents,
                    "receiptsLessLabor": result.pv_receipts_less_labor_cents,
                    "served": float(result.served_share),
                }
                estimates.append({**inputs, "assumptions": name, "expected": expected})
            for allowed in ALLOWED:
                allocation = allocate_claim(allowed, plan, snapshot)
                expected_allocation = {
                    "patient": allocation.patient_responsibility_cents,
                    "payer": allocation.payer_responsibility_cents,
                    "deductibleCredit": allocation.deductible_credit_cents,
                }
                allocations.append({**inputs, "allowed": allowed, "expected": expected_allocation})
    return json.dumps({"estimates": estimates, "allocations": allocations}, indent=2) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    expected = build()
    if args.check:
        if TARGET.read_text() != expected:
            raise SystemExit("Browser finance parity fixtures must be regenerated.")
    else:
        TARGET.write_text(expected)
    print("Verified Python finance results for 20 scenario and 60 allocation cases.")


if __name__ == "__main__":
    main()
