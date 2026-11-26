"""Verify sequential benefits, reproducibility and paired forecast totals."""

import argparse
import json
import math
import statistics
from hashlib import file_digest
from pathlib import Path

import numpy as np
from finance_monte_carlo import (
    DESIGN,
    MODES,
    WEEKS,
    Cohort,
    allocate_posted_claims,
    cents_by_week,
    draw_parameters,
    fixed_cohort,
    load_scenario,
    pair,
)

from before_care.core.coverage import load_demo_catalogs


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def sequence_check() -> None:
    benefit = load_demo_catalogs()[1].variants[1]
    cohort = Cohort(
        np.array([0, 10, 39, 40]),
        np.array([0, 0, 0, 0]),
        (benefit,),
        np.datetime64("2026-12-01", "D"),
    )
    payer, patient, overlap = allocate_posted_claims(
        cohort,
        np.array([True, True, True, False]),
        np.array([3, 18, 40, 41]),
        np.array([25, 26, 42, 43]),
        np.full(4, 100000),
    )
    require(payer.tolist() == [60800, 80000, 60800, 0], "payer cents or annual reset mismatch")
    require(
        patient.tolist() == [39200, 20000, 39200, 0],
        "patient cents or annual reset mismatch",
    )
    require(overlap == 1, "repeat posting was not linked to a same-year accumulator")
    weeks = cents_by_week(np.array([-1, 0, 7, WEEKS * 7]), np.ones(4, dtype=int))
    require(weeks[:2].tolist() == [1, 1] and weeks.sum() == 2, "weekly censoring mismatch")


def verify(result: Path) -> None:
    summary = json.loads((result / "finance-summary.json").read_bytes())
    raw = result / "paired-forecast.jsonl"
    with raw.open("rb") as data:
        digest = file_digest(data, "sha256").hexdigest()
    require(digest == summary["replicate_sha256"], "forecast raw hash mismatch")
    count, reps = summary["episodes_per_replicate"], summary["replicates"]
    with raw.open() as stream:
        rows = [json.loads(line) for line in stream]
    require(len(rows) == reps, "forecast run count mismatch")
    models = (
        load_scenario("facet-reference-v1.json"),
        load_scenario("facet-documentation-scenario-v1.json"),
    )
    cohort = fixed_cohort()
    for i in {0, reps - 1}:
        require(rows[i] == pair(i, cohort, models), "fixed-seed replay mismatch")
    for scenario in models:
        prob, rates = draw_parameters(scenario, np.full(12, 0.5), 0.0, 0.0)
        require(math.isclose(prob.sum(), 1.0, abs_tol=1e-12), "branch mass does not sum to one")
        require(bool(np.all((rates >= 0) & (rates <= 1))), "invalid conditional rate")

    for row in rows:
        for mode in MODES:
            for arm in row["models"][mode]:
                payer, patient = arm["weekly_payer_cents"], arm["weekly_patient_cents"]
                require(len(payer) == len(patient) == WEEKS, "wrong forecast horizon")
                require(min(*payer, *patient) >= 0, "negative cash total")
                require(
                    math.isclose(
                        (sum(payer) + sum(patient)) / count, arm["total_cents_per_episode"]
                    ),
                    "weekly cash and per-episode totals differ",
                )
                require(
                    0 <= arm["served_share"] + arm["abandoned_share"] <= 1,
                    "served and abandoned outcomes overlap",
                )
    for mode in MODES:
        observed = summary["forecast"][mode]["paired_delta"]
        for key in ("total_cents_per_episode", "served_share"):
            deltas = [row["models"][mode][1][key] - row["models"][mode][0][key] for row in rows]
            require(
                math.isclose(observed[key]["mean"], statistics.mean(deltas), abs_tol=1e-11),
                "paired mean differs from retained runs",
            )
            require(
                math.isclose(
                    observed[key]["mcse"], statistics.stdev(deltas) / math.sqrt(reps), abs_tol=1e-11
                ),
                "paired MCSE differs from retained runs",
            )
    if summary["scope"] == "preregistered finance":
        settings = DESIGN["replications"]
        reached = (
            summary["max_total_cents_mcse"]
            <= settings["maximum_total_receipts_mcse_cents_per_episode"]
            and summary["max_served_share_mcse"] <= settings["maximum_served_share_mcse"]
        )
        require(reached or reps == settings["cap"], "early stop outside the registered precision")
    print(f"Verified {reps} paired cash and access runs with year resets and horizon censoring.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=Path("artifacts/research/finance-primary"))
    args = parser.parse_args()
    sequence_check()
    verify(args.results)


if __name__ == "__main__":
    main()
