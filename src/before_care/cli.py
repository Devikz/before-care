"""Local reproducibility commands for the Before Care simulation."""

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from before_care.analytics.atlas import DATASETS, load_public_aggregate, render_public_aggregate
from before_care.core.finance import compare_scenarios, estimate_episode
from before_care.finance_contracts import (
    AccumulatorSnapshot,
    BenefitCatalog,
    FinanceAssumptionSet,
)

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    finance = commands.add_parser("finance", help="calculate one synthetic authorization scenario")
    finance.add_argument("--assumptions", type=Path, required=True)
    finance.add_argument("--baseline", type=Path, help="compare using unrounded path totals")
    finance.add_argument("--plan", choices=["BC-DEMO-MA-A", "BC-DEMO-MA-B"], required=True)
    finance.add_argument("--deductible-remaining", type=int)
    finance.add_argument("--oop-remaining", type=int)
    atlas = commands.add_parser("atlas", help="display source-labeled public aggregate statistics")
    atlas.add_argument("--dataset", choices=(*DATASETS, "all"), default="cms-opd")
    atlas.add_argument("--json", action="store_true", help="emit validated aggregate records")
    marketplace = commands.add_parser("marketplace-fit", help="fit the pinned CMS claims cohort")
    marketplace.add_argument("--archive", type=Path, required=True)
    marketplace.add_argument("--funnel", type=Path)
    generator = commands.add_parser("generate", help="build a seeded local synthetic cohort")
    generator.add_argument("--output", type=Path, required=True)
    generator.add_argument("--background", type=Path, help="sanitized Synthea demographic pool")
    generator.add_argument("--count", type=int, default=400)
    generator.add_argument("--seed", type=int, default=20261124)
    verify = commands.add_parser("verify-run", help="check a cohort's sealed file inventory")
    verify.add_argument("directory", type=Path)
    args = parser.parse_args()

    if args.command == "marketplace-fit":
        from before_care.analytics.marketplace import summarize_marketplace

        try:
            result = summarize_marketplace(args.archive, args.funnel)
        except (OSError, ValueError) as error:
            parser.exit(2, f"CMS claims data could not be used: {error}\n")
        print(json.dumps(result, indent=2))
        return 0

    if args.command == "atlas":
        names = tuple(DATASETS) if args.dataset == "all" else (args.dataset,)
        datasets = tuple(load_public_aggregate(DATASETS[name]) for name in names)
        if args.json:
            output = [dataset.model_dump(mode="json") for dataset in datasets]
            print(json.dumps(output if args.dataset == "all" else output[0], indent=2))
        else:
            print("\n\n".join(render_public_aggregate(dataset) for dataset in datasets))
        return 0

    if args.command in ("generate", "verify-run"):
        from before_care.generator.storage import verify_run, write_cohort

        try:
            directory = (
                args.directory
                if args.command == "verify-run"
                else write_cohort(args.output, args.count, args.seed, args.background).parent
            )
            manifest = verify_run(directory)
        except (OSError, ValueError) as error:
            parser.exit(2, f"Synthetic run could not be used: {error}\n")
        print(directory / "manifest.json")
        print(json.dumps(manifest["counts"], sort_keys=True))
        print(
            f"FHIR fixtures: {manifest['fhir_valid_fixtures']} valid, "
            f"{manifest['fhir_quarantined']} quarantined"
        )
        return 2 if manifest["fhir_quarantined"] else 0

    try:
        assumptions = FinanceAssumptionSet.model_validate_json(args.assumptions.read_bytes())
        path = ROOT / "policy/benefit-variants.json"
        catalog = BenefitCatalog.model_validate_json(path.read_bytes())
        benefit = next(item for item in catalog.variants if item.plan_id == args.plan)
        snapshot = AccumulatorSnapshot(
            member_id="SYN-ESTIMATE",
            plan_id=benefit.plan_id,
            benefit_year=2026,
            deductible_remaining_cents=(
                benefit.annual_deductible_cents
                if args.deductible_remaining is None
                else args.deductible_remaining
            ),
            oop_remaining_cents=(
                benefit.annual_out_of_pocket_cap_cents
                if args.oop_remaining is None
                else args.oop_remaining
            ),
            row_version=1,
        )
        if (
            snapshot.deductible_remaining_cents > benefit.annual_deductible_cents
            or snapshot.oop_remaining_cents > benefit.annual_out_of_pocket_cap_cents
        ):
            raise ValueError("remaining balance exceeds the fictional plan's annual amount")
        result = asdict(estimate_episode(assumptions, benefit, snapshot))
        if args.baseline:
            baseline = FinanceAssumptionSet.model_validate_json(args.baseline.read_bytes())
            result["scenario_minus_baseline"] = asdict(
                compare_scenarios(baseline, assumptions, benefit, snapshot)
            )
    except (OSError, ValueError, StopIteration) as error:
        parser.exit(2, f"Finance input could not be used: {error}\n")
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
