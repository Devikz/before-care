"""Cluster-aware monitoring power, controlled drift, and calibration synthesis."""

from __future__ import annotations

import argparse
import json
import math
from hashlib import sha256
from itertools import product
from pathlib import Path
from statistics import mean
from time import perf_counter
from typing import Any

import numpy as np
from power_design import detectable_gap, required_per_group, zero_event_upper_bound
from scipy.stats import beta, ks_2samp, ttest_ind

DESIGN_PATH = Path(__file__).with_name("monitoring-design.json")
DESIGN = json.loads(DESIGN_PATH.read_bytes())


def multiplicity(first: np.ndarray, second: np.ndarray, alpha: float) -> np.ndarray:
    a, b = np.asarray(first), np.asarray(second)
    starts = np.minimum(a, b) <= alpha / 2
    return np.stack((starts & (a <= alpha), starts & (b <= alpha)), axis=1)


def exact_interval(count: int, n: int) -> list[float]:
    lower = float(beta.ppf(0.025, count, n - count + 1)) if count else 0.0
    upper = float(beta.ppf(0.975, count + 1, n - count)) if count < n else 1.0
    return [lower, upper]


def cohort(
    count: int,
    repetitions: int,
    gap: float,
    shift: float,
    index: int,
) -> tuple[dict[str, Any], np.ndarray]:
    baseline = DESIGN["baseline_rate"]
    clusters = DESIGN["cluster_size"]
    strength = 1 / DESIGN["intracluster_correlation"] - 1
    observed = np.empty((2, repetitions, count))
    inputs = np.empty_like(observed)
    for replicate in range(repetitions):
        streams = np.random.SeedSequence(
            (DESIGN["seed"], DESIGN["experiment_code"], index, replicate)
        ).spawn(4)
        for group, rate in enumerate((baseline, baseline + gap)):
            rng = np.random.default_rng(streams[group])
            cluster_prob = rng.beta(rate * strength, (1 - rate) * strength, count)
            observed[group, replicate] = rng.binomial(clusters, cluster_prob) / clusters
            independent_input = np.random.default_rng(streams[group + 2])
            inputs[group, replicate] = independent_input.normal(group * shift, 1, count)
    disparity = ttest_ind(observed[0], observed[1], axis=1, equal_var=False).pvalue
    drift = ks_2samp(inputs[0], inputs[1], axis=1, method="asymp").pvalue
    pvalues = np.column_stack((np.nan_to_num(disparity, nan=1.0), drift))
    rejected = multiplicity(pvalues[:, 0], pvalues[:, 1], DESIGN["familywise_alpha"])
    lengths = np.column_stack((rejected, rejected.any(axis=1), rejected.all(axis=1))).sum(axis=0)
    labels = ("disparity", "drift", "either_test", "both_tests")
    return {
        "cell": index,
        "clusters_per_group": count,
        "participants_per_group": count * clusters,
        "gap": gap,
        "drift_sd": shift,
        "repetitions": repetitions,
        "detection": {
            tag: {
                "count": int(k),
                "share": float(k / repetitions),
                "ci95": exact_interval(int(k), repetitions),
            }
            for tag, k in zip(labels, lengths, strict=True)
        },
    }, pvalues


def calibration(result: Path) -> dict[str, Any]:
    raw = result.read_bytes()
    if sha256(raw).hexdigest() != DESIGN["calibration_source_sha256"]:
        raise ValueError("the calibration source differs from the locked ADEMP results")
    cases = list(json.loads(raw)["cells"].values())
    output = {}
    for arm in ("error_free", "observed_error"):
        by_arm = [case["methods"]["logistic"] for case in cases if case["extraction"] == arm]
        stages = {}
        for stage in ("in_regime", "shift", "recalibrated"):
            slope = [cell[stage]["calibration_slope"] for cell in by_arm]
            center = mean(x["mean"] for x in slope)
            mcse = math.sqrt(sum(x["mcse"] ** 2 for x in slope)) / len(slope)
            stages[stage] = {
                "slope": center,
                "ci95": [center - 1.96 * mcse, center + 1.96 * mcse],
                "intercept": mean(cell[stage]["calibration_intercept"]["mean"] for cell in by_arm),
                "brier": mean(cell[stage]["brier"]["mean"] for cell in by_arm),
            }
        stages["h6_passed"] = stages["shift"]["slope"] < 0.80 and (
            0.90 <= stages["recalibrated"]["slope"] <= 1.10
        )
        output[arm] = stages
    return output


def run(output: Path, source: Path, smoke: bool) -> None:
    output.mkdir(parents=True, exist_ok=True)
    raw = output / "monitoring-pvalues.npz"
    if raw.exists():
        raise ValueError("use a new output folder to retain the previous monitoring evidence")
    repetitions = 30 if smoke else DESIGN["repetitions"]
    strata = DESIGN["clusters_per_group"][:1] if smoke else DESIGN["clusters_per_group"]
    alt = (0, DESIGN["disparity_gap"])
    shifts = (0, DESIGN["input_shift_sd"])
    core = list(product(strata, alt, shifts))
    extra = (
        [
            (count, effect, 0)
            for count in DESIGN["detectable_effect_clusters"]
            for effect in DESIGN["detectable_effect_grid"]
            if effect != DESIGN["disparity_gap"]
        ]
        if not smoke
        else []
    )
    values, records = {}, []
    for index, (count, disparity, drift) in enumerate((*core, *extra)):
        result, pvalues = cohort(count, repetitions, disparity, drift, index)
        records.append(result)
        values[f"cell_{index:02}"] = pvalues
        print(f"Checked monitoring cell {index + 1} of {len(core) + len(extra)}.", flush=True)
    np.savez_compressed(raw, **values)
    design_effect = 1 + (DESIGN["cluster_size"] - 1) * DESIGN["intracluster_correlation"]
    baseline = DESIGN["baseline_rate"]
    threshold = DESIGN["familywise_alpha"] / 2
    power = DESIGN["target_power"]
    independent = required_per_group(baseline, baseline + DESIGN["disparity_gap"], threshold, power)
    with_clustering = required_per_group(
        baseline,
        baseline + DESIGN["disparity_gap"],
        threshold,
        power,
        design_effect,
    )
    result = {
        "scope": "smoke" if smoke else "clustered H9 monitoring",
        "repetitions": repetitions,
        "cells": records,
        "calibration": calibration(source),
        "power_design": {
            "independent_per_group": independent,
            "clustered_per_group": math.ceil(with_clustering / DESIGN["cluster_size"])
            * DESIGN["cluster_size"],
            "design_effect": design_effect,
            "gap_at_250_per_group": detectable_gap(baseline, 250, threshold, power, design_effect),
        },
        "hypothetical_independent_zero_failures_upper_60": zero_event_upper_bound(60),
        "independent_zero_failures_trials_at_1_percent": math.ceil(math.log(0.05) / math.log(0.99)),
        "raw_sha256": sha256(raw.read_bytes()).hexdigest(),
        "design_sha256": sha256(DESIGN_PATH.read_bytes()).hexdigest(),
    }
    (output / "monitoring-summary.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument(
        "--authorization-source",
        type=Path,
        default=Path("artifacts/research/h5-primary/authorization-summary.json"),
    )
    args = parser.parse_args()
    start = perf_counter()
    run(args.output, args.authorization_source, args.smoke)
    print(f"Completed the clustered monitoring study in {perf_counter() - start:.1f}s.")


if __name__ == "__main__":
    main()
