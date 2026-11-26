"""Paired cash and access forecasts with sequential exact-cent allocation."""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from time import perf_counter
from typing import Any

import numpy as np
from SALib.analyze import sobol as sobol_analysis
from SALib.sample import sobol as sobol_sample
from scipy.special import betaincinv, ndtr, ndtri

from before_care.core.coverage import load_demo_catalogs
from before_care.core.finance import allocate_claim, assumption_sha256
from before_care.finance_contracts import AccumulatorSnapshot, BenefitVariant, FinanceAssumptionSet

ROOT = Path(__file__).resolve().parents[1]
DESIGN_PATH = Path(__file__).with_name("finance-design.json")
DESIGN = json.loads(DESIGN_PATH.read_bytes())
WEEKS = DESIGN["cohort"]["forecast_weeks"]
PATHS = ("first_pass", "pend_recovered", "denial_recovered", "unrecovered")
STICKS = tuple(f"{name}_probability_stick" for name in PATHS[:-1])
RATES = tuple(
    f"{path}_{event}" for path in PATHS[:-1] for event in ("service", "claim", "collection")
)
LATENT_INPUTS = (*STICKS, *RATES)
MODES = ("independent", "correlated")
SEED = DESIGN["seed"]


@dataclass(frozen=True)
class Scenario:
    model: FinanceAssumptionSet
    probabilities: np.ndarray
    rate_means: np.ndarray
    median_delays: np.ndarray
    allowed: np.ndarray
    labor_minutes: np.ndarray


def load_scenario(file: str) -> Scenario:
    model = FinanceAssumptionSet.model_validate_json((ROOT / "assumptions" / file).read_bytes())
    paths = [getattr(model, name) for name in PATHS]
    probabilities = np.array([path.probability_bps for path in paths], dtype=float) / 10000
    rates = (
        np.array(
            [
                (path.service_completion_bps, path.paid_claim_bps, path.patient_collection_bps)
                for path in paths
            ],
            dtype=float,
        )
        / 10000
    )
    if np.any(probabilities <= 0) or not np.all(rates[-1] == 0):
        raise ValueError(
            "the four-branch study needs positive branch mass and closed unrecovered rates"
        )
    return Scenario(
        model,
        probabilities,
        rates,
        np.array(
            [
                (path.service_delay_days, path.payer_delay_days, path.patient_delay_days)
                for path in paths
            ]
        ),
        np.array([path.allowed_cents for path in paths]),
        np.array([path.labor_minutes for path in paths]),
    )


@dataclass(frozen=True)
class Cohort:
    request_day: np.ndarray
    member: np.ndarray
    benefits: tuple[BenefitVariant, ...]
    calendar_start: np.datetime64


def fixed_cohort() -> Cohort:
    config = DESIGN["cohort"]
    rng = np.random.default_rng(np.random.SeedSequence((SEED, DESIGN["experiment_code"], 0)))
    n = config["members"]
    offsets = np.array(config["visits_days_after_first"])
    per_member_day = rng.integers(0, config["enrollment_days"], n)
    _, catalog, _ = load_demo_catalogs()
    plans = tuple(catalog.variants[i % len(catalog.variants)] for i in range(n))
    return Cohort(
        (per_member_day[:, None] + offsets).reshape(-1),
        np.repeat(np.arange(n), len(offsets)),
        plans,
        np.datetime64(config["start"], "D"),
    )


def draw_parameters(
    scenario: Scenario,
    inputs: np.ndarray,
    shared_normal: float,
    rho: float,
) -> tuple[np.ndarray, np.ndarray]:
    config = DESIGN["parameter_uncertainty"]
    alpha = scenario.probabilities * config["path_concentration"]
    unit = np.clip(inputs, 1e-8, 1 - 1e-8)
    sticks = betaincinv(alpha[:-1], np.cumsum(alpha[::-1])[::-1][1:], unit[:3])
    unspent = np.concatenate(([1.0], np.cumprod(1 - sticks)))
    pathways = np.concatenate((sticks * unspent[:-1], unspent[-1:]))
    independent = unit[3:].reshape((len(PATHS) - 1, 3))
    latents = ndtr(math.sqrt(1 - rho) * ndtri(independent) + math.sqrt(rho) * shared_normal)
    means = scenario.rate_means[:-1]
    active = (means > 0) & (means < 1)
    rate = scenario.rate_means.copy()
    weight = config["rate_concentration"]
    rate[:-1][active] = betaincinv(
        weight * means[active], weight * (1 - means[active]), latents[active]
    )
    return pathways, rate


def cents_by_week(days: np.ndarray, cents: np.ndarray) -> np.ndarray:
    week = days // 7
    keep = (week >= 0) & (week < WEEKS)
    buckets = np.zeros(WEEKS, dtype=np.int64)
    np.add.at(buckets, week[keep], cents[keep])
    return buckets


def allocate_posted_claims(
    cohort: Cohort,
    requested: np.ndarray,
    service_day: np.ndarray,
    pay_day: np.ndarray,
    allowed: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, int]:
    payer = np.zeros(len(requested), dtype=np.int64)
    patient = np.zeros(len(requested), dtype=np.int64)
    benefit_year = (cohort.calendar_start + service_day.astype("timedelta64[D]")).astype(
        "datetime64[Y]"
    ).astype(int) + 1970
    snapshots: dict[tuple[int, int], AccumulatorSnapshot] = {}
    order = np.lexsort((np.arange(len(pay_day)), service_day, pay_day))
    touches = 0
    for i in order[requested[order]]:
        member, year = int(cohort.member[i]), int(benefit_year[i])
        benefit = cohort.benefits[member]
        identity = member, year
        snapshot = snapshots.get(identity)
        if snapshot is None:
            snapshot = AccumulatorSnapshot(
                member_id=f"SYN-MC-MEMBER-{member:04}",
                plan_id=benefit.plan_id,
                benefit_year=year,
                deductible_remaining_cents=benefit.annual_deductible_cents,
                oop_remaining_cents=benefit.annual_out_of_pocket_cap_cents,
                row_version=1,
            )
        else:
            touches += 1
        amount = allocate_claim(int(allowed[i]), benefit, snapshot)
        payer[i] = amount.payer_responsibility_cents
        patient[i] = amount.patient_responsibility_cents
        snapshots[identity] = snapshot.model_copy(
            update={
                "deductible_remaining_cents": snapshot.deductible_remaining_cents
                - amount.deductible_credit_cents,
                "oop_remaining_cents": snapshot.oop_remaining_cents
                - amount.out_of_pocket_credit_cents,
                "row_version": snapshot.row_version + 1,
            }
        )
    if not np.array_equal(payer + patient, np.where(requested, allowed, 0)):
        raise RuntimeError("simulation posting violated the exact-cent allocation invariant")
    return payer, patient, touches


def outcomes(
    scenario: Scenario,
    paths: np.ndarray,
    rates: np.ndarray,
    cohort: Cohort,
    draws: np.ndarray,
    delay_draws: np.ndarray,
) -> dict[str, Any]:
    selected = np.searchsorted(np.cumsum(paths)[:-1], draws[:, 0], side="right")
    probabilities = rates[selected]
    event = DESIGN["event_uncertainty"]
    lower = np.array(event["delay_minimum_days"])
    spread = np.array(event["delay_log_sigma"])
    centers = scenario.median_delays[selected]
    excess = np.maximum(centers - lower, 0)
    delays = np.where(centers > 0, lower + excess * np.exp(spread * delay_draws), 0)
    lag = np.floor(delays + 0.5).astype(int)
    service_day = cohort.request_day + lag[:, 0]
    pay_day, collected_day = service_day + lag[:, 1], service_day + lag[:, 1] + lag[:, 2]
    completed = draws[:, 1] < probabilities[:, 0]
    served = completed & (service_day < WEEKS * 7)
    posted = completed & (draws[:, 2] < probabilities[:, 1])
    collected = posted & (draws[:, 3] < probabilities[:, 2])
    abandoned = (~served) & (draws[:, 4] < event["abandonment_probability_if_not_served"])
    payer, patient, followups = allocate_posted_claims(
        cohort, posted, service_day, pay_day, scenario.allowed[selected]
    )
    patient_cash = np.where(collected, patient, 0)
    weekly_payer = cents_by_week(pay_day, payer)
    weekly_patient = cents_by_week(collected_day, patient_cash)
    count = len(selected)
    labor = scenario.labor_minutes[selected] * scenario.model.loaded_labor_cents_per_hour
    return {
        "total_cents_per_episode": float((weekly_payer.sum() + weekly_patient.sum()) / count),
        "payer_cents_per_episode": float(weekly_payer.sum() / count),
        "patient_cents_per_episode": float(weekly_patient.sum() / count),
        "served_share": float(served.mean()),
        "abandoned_share": float(abandoned.mean()),
        "weekly_payer_cents": weekly_payer.tolist(),
        "weekly_patient_cents": weekly_patient.tolist(),
        "outside_horizon_cents": int(
            payer.sum() + patient_cash.sum() - weekly_payer.sum() - weekly_patient.sum()
        ),
        "repeated_same_year_postings": followups,
        "labor_cents_per_episode": float(labor.sum() / (60 * count)),
        "initial_approval_share": float((selected == 0).mean()),
        "paid_claim_share": float(posted.mean()),
    }


def pair(i: int, cohort: Cohort, models: tuple[Scenario, Scenario]) -> dict[str, Any]:
    streams = np.random.SeedSequence((SEED, DESIGN["experiment_code"], 1, i)).spawn(2)
    param, event = (np.random.default_rng(stream) for stream in streams)
    u, common = param.random(len(LATENT_INPUTS)), param.standard_normal()
    count = len(cohort.request_day)
    draws, delays = event.random((count, 5)), event.standard_normal((count, 3))
    return {
        "replicate": i,
        "models": {
            mode: [
                outcomes(
                    scenario, *draw_parameters(scenario, u, common, rho), cohort, draws, delays
                )
                for scenario in models
            ]
            for mode, rho in zip(
                MODES,
                (0.0, DESIGN["parameter_uncertainty"]["paired_rate_copula_rho"]),
                strict=True,
            )
        },
    }


def metric_summary(vec: np.ndarray) -> dict[str, Any]:
    mean = float(vec.mean())
    mcse = float(vec.std(ddof=1) / np.sqrt(len(vec)))
    return {
        "mean": mean,
        "mcse": mcse,
        "mean_ci95": [mean - 1.96 * mcse, mean + 1.96 * mcse],
        "p05_p50_p95": np.quantile(vec, [0.05, 0.50, 0.95]).tolist(),
    }


def tallies(rows: list[dict[str, Any]]) -> dict[str, Any]:
    keep = (
        "total_cents_per_episode",
        "payer_cents_per_episode",
        "patient_cents_per_episode",
        "served_share",
        "abandoned_share",
        "outside_horizon_cents",
        "repeated_same_year_postings",
        "labor_cents_per_episode",
        "initial_approval_share",
        "paid_claim_share",
    )
    summary = {}
    for mode in MODES:
        arms = (
            [row["models"][mode][0] for row in rows],
            [row["models"][mode][1] for row in rows],
        )
        report: dict[str, Any] = {"paired_delta": {}}
        for key in keep:
            before, after = (np.array([row[key] for row in arm]) for arm in arms)
            report["paired_delta"][key] = metric_summary(after - before)
        for label, arm in zip(("reference", "documentation"), arms, strict=True):
            snapshots = {key: metric_summary(np.array([row[key] for row in arm])) for key in keep}
            snapshots.update(
                {
                    name: np.quantile(
                        np.array([row[name] for row in arm]),
                        [0.05, 0.50, 0.95],
                        axis=0,
                        method="nearest",
                    ).T.tolist()
                    for name in ("weekly_payer_cents", "weekly_patient_cents")
                }
            )
            report[label] = snapshots
        summary[mode] = report
    return summary


def sensitivity(model: Scenario, cohort: Cohort, draws_n: int) -> dict[str, Any]:
    options = DESIGN["sobol"]
    rng = np.random.default_rng(np.random.SeedSequence((SEED, DESIGN["experiment_code"], 2)))
    count = len(cohort.request_day)
    events = [
        (rng.random((count, 5)), rng.standard_normal((count, 3)))
        for _ in range(options["event_realizations"])
    ]
    problem = {
        "num_vars": len(LATENT_INPUTS),
        "names": list(LATENT_INPUTS),
        "bounds": [[0, 1]] * len(LATENT_INPUTS),
    }
    dims = ("total_cents_per_episode", "served_share")

    def evaluate(u: np.ndarray) -> np.ndarray:
        paths, rates = draw_parameters(model, u, 0.0, 0.0)
        results = [outcomes(model, paths, rates, cohort, event, delay) for event, delay in events]
        return np.array([[row[key] for key in dims] for row in results]).mean(axis=0)

    base = sobol_sample.sample(problem, draws_n, calc_second_order=False, seed=SEED)
    estimates = np.array([evaluate(row) for row in base])
    summary: dict[str, Any] = {"base_draws": draws_n, "sample_rows": len(base), "indices": {}}
    confidence = {
        "calc_second_order": False,
        "num_resamples": options["resamples"],
        "print_to_console": False,
        "seed": SEED,
    }
    for idx, key in enumerate(dims):
        result = sobol_analysis.analyze(problem, estimates[:, idx], **confidence)
        summary["indices"][key] = [
            {
                "latent": name,
                **{stat: float(result[stat][i]) for stat in ("S1", "S1_conf", "ST", "ST_conf")},
            }
            for i, name in enumerate(LATENT_INPUTS)
        ]
    central = np.full(len(LATENT_INPUTS), 0.5)
    control = evaluate(central)
    tornado = []
    for i, name in enumerate(LATENT_INPUTS):
        bounds = []
        for q in options["tornado_quantiles"]:
            perturbed = central.copy()
            perturbed[i] = q
            bounds.append((evaluate(perturbed) - control).tolist())
        tornado.append(
            {"latent": name, "lower_quantile_change": bounds[0], "upper_quantile_change": bounds[1]}
        )
    summary["tornado"] = tornado
    return summary


def check_precision(measured: dict[str, Any]) -> tuple[float, float]:
    return tuple(
        max(
            report[arm][key]["mcse"]
            for report in measured.values()
            for arm in ("reference", "documentation", "paired_delta")
        )
        for key in ("total_cents_per_episode", "served_share")
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    raw = args.output / "paired-forecast.jsonl"
    if raw.exists():
        raise SystemExit("Use a separate output directory for a new run.")
    models = (
        load_scenario("facet-reference-v1.json"),
        load_scenario("facet-documentation-scenario-v1.json"),
    )
    cohort = fixed_cohort()
    options = DESIGN["replications"]
    limit, start = (8 if args.smoke else options["initial"]), 0
    rows = []
    began = perf_counter()
    with raw.open("x") as stream:
        while True:
            for i in range(start, limit):
                record = pair(i, cohort, models)
                rows.append(record)
                stream.write(json.dumps(record, separators=(",", ":"), allow_nan=False) + "\n")
            stream.flush()
            measured = tallies(rows)
            cash_mcse, access_mcse = check_precision(measured)
            print(
                f"{limit} paired runs. MCSE {cash_mcse:.3f} cents and {access_mcse:.6f}.",
                flush=True,
            )
            reached = (
                cash_mcse <= options["maximum_total_receipts_mcse_cents_per_episode"]
                and access_mcse <= options["maximum_served_share_mcse"]
            )
            if args.smoke or reached or limit >= options["cap"]:
                break
            start, limit = limit, min(options["cap"], limit + options["increment"])
    report = {
        "scope": "smoke" if args.smoke else "preregistered finance",
        "seed": SEED,
        "synthetic": True,
        "replicates": limit,
        "episodes_per_replicate": len(cohort.member),
        "members": len(cohort.benefits),
        "design_sha256": sha256(DESIGN_PATH.read_bytes()).hexdigest(),
        "replicate_sha256": sha256(raw.read_bytes()).hexdigest(),
        "assumptions_sha256": [assumption_sha256(scenario.model) for scenario in models],
        "max_total_cents_mcse": cash_mcse,
        "max_served_share_mcse": access_mcse,
        "forecast": measured,
        "sensitivity": sensitivity(
            models[0], cohort, 8 if args.smoke else DESIGN["sobol"]["base_draws"]
        ),
    }
    (args.output / "finance-summary.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n"
    )
    print(
        f"Forecast and sensitivity finished in {perf_counter() - began:.1f}s."
    )


if __name__ == "__main__":
    main()
