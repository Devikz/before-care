"""Preregistered local simulation of initial documentation-related nonapproval."""

from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
from itertools import product
from pathlib import Path
from time import perf_counter

import numpy as np
from scipy.special import expit, logit
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import SplineTransformer, StandardScaler
from threadpoolctl import threadpool_limits

DESIGN_PATH = Path(__file__).with_name("authorization-design.json")
DESIGN = json.loads(DESIGN_PATH.read_bytes())
MECHANISM = DESIGN["mechanism"]
PARTITIONS = DESIGN["partitions"]
METHODS = ("prevalence", "checklist", "logistic", "histogram_boost")
ARMS = tuple(DESIGN["factors"]["extraction"])


@dataclass(frozen=True)
class Regime:
    cell: int
    noise: float
    payer: float
    interaction: float
    prevalence: float


def regimes() -> list[Regime]:
    factors = DESIGN["factors"]
    rows = product(
        factors["noise_sd"],
        factors["payer_sd"],
        factors["interaction_log_odds"],
        factors["prevalence"],
    )
    return [Regime(i, *row) for i, row in enumerate(rows)]


@dataclass(frozen=True)
class Cases:
    gaps: np.ndarray
    covariates: np.ndarray
    outcome_uniform: np.ndarray
    log_odds: np.ndarray


def generate(n: int, rng: np.random.Generator, regime: Regime, *, shifted: bool) -> Cases:
    random_intercept = DESIGN["random_intercept"]
    repeats = round(n * random_intercept["patient_group_repeat_fraction"])
    group = np.concatenate((np.arange(n - repeats), np.arange(repeats)))
    rng.shuffle(group)
    documentation_tendency = rng.normal(0, 0.5, n - repeats)
    fields = MECHANISM["documentation_items"]
    probability = expit(np.linspace(-2.2, -0.45, fields) + documentation_tendency[group, None])
    gaps = rng.random((n, fields)) < probability
    regular_inputs = rng.standard_normal((n, 2))
    payers = random_intercept["fictional_payers"]
    payer_effect = rng.normal(0, regime.payer, payers)
    patient_effect = rng.normal(0, random_intercept["patient_logit_sd"], n - repeats)
    log_odds = (
        MECHANISM["checklist_logit_weight_per_missing_item"] * gaps.sum(axis=1)
        + regime.interaction * regular_inputs[:, 0] * regular_inputs[:, 1]
    )
    if shifted:
        log_odds *= MECHANISM["shift_coefficient_factor"]
    log_odds += (
        payer_effect[rng.integers(0, payers, n)]
        + patient_effect[group]
        + rng.normal(0, regime.noise, n)
    )
    return Cases(gaps, regular_inputs, rng.random(n), log_odds)


def intercept_for(log_odds: np.ndarray, prevalence: float) -> float:
    low, high = -35.0, 35.0
    for _ in range(28):
        mid = (low + high) / 2
        if expit(log_odds + mid).mean() < prevalence:
            low = mid
        else:
            high = mid
    return (low + high) / 2


@dataclass(frozen=True)
class Observed:
    x: np.ndarray
    checklist: np.ndarray
    y: np.ndarray
    tie: np.ndarray
    artifact_failure: float
    missing_previsit: float
    undecided_items: float


def project(
    cases: Cases,
    offset: float,
    rng: np.random.Generator,
    *,
    observed_error: bool,
) -> Observed:
    evidence = cases.gaps.astype(float)
    covariates = cases.covariates.copy()
    previsit = rng.random(len(evidence)) < MECHANISM["independent_missing_previsit_fraction"]
    uniforms = rng.random(evidence.shape)
    artifact_uniforms = rng.random(len(evidence))
    failures = np.zeros(len(evidence), dtype=bool)
    if observed_error:
        validation = DESIGN["validation_extraction"]
        failure_rate = validation["artifact_failure"] / validation["targets"]
        failures = artifact_uniforms < failure_rate
        met = validation["detected_met"] / validation["gold_met"]
        not_met = validation["detected_not_met"] / validation["gold_explicit_not_met"]
        # Separate case-level service failure from the measured item-level decisiveness.
        retained = np.where(cases.gaps, not_met, met) / (1 - failure_rate)
        evidence[uniforms >= retained] = np.nan
        evidence[failures] = np.nan
    covariates[previsit, :] = np.nan
    unknown = np.isnan(evidence)
    checklist = np.where(unknown, 0.5, evidence).mean(axis=1)
    x = np.column_stack(
        (
            checklist,
            unknown.mean(axis=1),
            covariates,
            covariates[:, 0] * covariates[:, 1],
            unknown,
            np.isnan(covariates),
        )
    )
    return Observed(
        x,
        checklist,
        cases.outcome_uniform < expit(cases.log_odds + offset),
        rng.random(len(evidence)),
        float(failures.mean()),
        float(previsit.mean()),
        float(unknown.mean()),
    )


def recalibration(y: np.ndarray, score: np.ndarray) -> tuple[float, float | None]:
    x = logit(np.clip(score, 1e-6, 1 - 1e-6))
    prevalence = np.clip(y.mean(), 1e-6, 1 - 1e-6)
    if np.ptp(x) < 1e-10:
        return float(logit(prevalence) - x[0]), None
    intercept, slope = 0.0, 1.0
    for _ in range(24):
        pred = expit(intercept + slope * x)
        weights = pred * (1.0 - pred)
        cross = np.dot(weights, x)
        second = np.dot(weights, x * x)
        first = weights.sum()
        residual = y - pred
        grad_slope = np.dot(residual, x)
        denom = first * second - cross * cross
        if denom <= 1e-12:
            break
        step = np.array(
            [
                (second * residual.sum() - cross * grad_slope) / denom,
                (first * grad_slope - cross * residual.sum()) / denom,
            ]
        )
        scale = max(1.0, float(np.max(np.abs(step))) / 3)
        intercept, slope = np.array([intercept, slope]) + step / scale
        if np.max(np.abs(step)) < 1e-7:
            break
    return float(intercept), float(slope)


def apply_recalibration(
    score: np.ndarray,
    intercept: float,
    slope: float | None,
) -> np.ndarray:
    x = logit(np.clip(score, 1e-6, 1 - 1e-6))
    return expit(intercept + x * (1 if slope is None else slope))


def calibration_for_checklist(train: Observed) -> tuple[float, float | None]:
    return recalibration(train.y, expit(train.checklist))


def scores(
    train: Observed,
    validation: Observed,
    targets: tuple[Observed, ...],
    seed: int,
) -> dict[str, tuple[np.ndarray, ...]]:
    intercept, slope = calibration_for_checklist(train)
    predictions = {
        "prevalence": tuple(np.full(item.y.shape, train.y.mean()) for item in targets),
        "checklist": tuple(
            apply_recalibration(expit(item.checklist), intercept, slope) for item in targets
        ),
    }
    grid = DESIGN["model_grid"]
    options = {
        "logistic": [
            make_pipeline(
                SimpleImputer(strategy="median"),
                SplineTransformer(
                    n_knots=grid["spline_knots"],
                    degree=grid["spline_degree"],
                    include_bias=False,
                ),
                StandardScaler(),
                LogisticRegression(C=c, max_iter=250, random_state=seed),
            )
            for c in grid["logistic_c"]
        ],
        "histogram_boost": [
            HistGradientBoostingClassifier(
                max_iter=grid["histogram_boost_iterations"],
                max_leaf_nodes=leaf_nodes,
                max_bins=48,
                early_stopping=False,
                l2_regularization=0.15,
                random_state=seed,
            )
            for leaf_nodes in grid["histogram_boost_leaf_nodes"]
        ],
    }
    for name, candidates in options.items():
        for model in candidates:
            model.fit(train.x, train.y)
        best = max(
            candidates,
            key=lambda model: average_precision_score(
                validation.y, model.predict_proba(validation.x)[:, 1]
            ),
        )
        predictions[name] = tuple(best.predict_proba(item.x)[:, 1] for item in targets)
    return predictions


def metrics(test: Observed, predictions: np.ndarray) -> dict[str, float | None]:
    options = DESIGN["decision_curve"]
    threshold = options["threshold"]
    capacity = math.floor(len(test.y) * options["review_capacity"])
    order = np.lexsort((test.tie, -predictions))
    selected = order[predictions[order] >= threshold][:capacity]
    outcomes = test.y[selected]
    true_pos, false_pos = int(outcomes.sum()), len(outcomes) - int(outcomes.sum())
    intercept, slope = recalibration(test.y, predictions)
    return {
        "ap": float(average_precision_score(test.y, predictions)),
        "brier": float(brier_score_loss(test.y, predictions)),
        "calibration_intercept": intercept,
        "calibration_slope": slope,
        "net_benefit": (true_pos - false_pos * threshold / (1 - threshold)) / len(test.y),
        "reviewed_share": len(selected) / len(test.y),
    }


def run_one(payload: tuple[Regime, int]) -> list[dict]:
    regime, repeat = payload
    seed = np.random.SeedSequence((DESIGN["seed"], DESIGN["experiment_code"], regime.cell, repeat))
    streams = dict(zip(PARTITIONS, seed.spawn(len(PARTITIONS)), strict=True))
    offsets = {}
    for shifted, part in enumerate(("intercept_development", "intercept_shift")):
        draw = generate(
            PARTITIONS[part], np.random.default_rng(streams[part]), regime, shifted=bool(shifted)
        )
        prevalence = regime.prevalence + shifted * MECHANISM["shift_base_prevalence_increase"]
        offsets[bool(shifted)] = intercept_for(draw.log_odds, prevalence)
    cohorts = {}
    for part in ("train", "validation", "test", "shift_calibration", "shift_test"):
        shifted = part.startswith("shift_")
        source, measurement = streams[part].spawn(2)
        cohort = generate(PARTITIONS[part], np.random.default_rng(source), regime, shifted=shifted)
        cohorts[part] = (cohort, offsets[shifted], measurement)
    results = []
    with threadpool_limits(limits=1):
        for arm in ARMS:
            sampled = {
                name: project(
                    cohort,
                    offset,
                    np.random.default_rng(measure),
                    observed_error=arm == "observed_error",
                )
                for name, (cohort, offset, measure) in cohorts.items()
            }
            train, validation, test, shift_fit, shift_test = sampled.values()
            fitted = scores(
                train, validation, (test, shift_fit, shift_test), seed.generate_state(1)[0].item()
            )
            stats = {}
            for method, (same, calibration, shifted) in fitted.items():
                stats[method] = {
                    "in_regime": metrics(test, same),
                    "shift": metrics(shift_test, shifted),
                    "recalibrated": metrics(
                        shift_test,
                        apply_recalibration(shifted, *recalibration(shift_fit.y, calibration)),
                    ),
                }
            results.append(
                {
                    "cell": regime.cell,
                    "replicate": repeat,
                    "arm": arm,
                    "prevalence": float(test.y.mean()),
                    "shift_prevalence": float(shift_test.y.mean()),
                    "artifact_failure": test.artifact_failure,
                    "missing_previsit": test.missing_previsit,
                    "undecided_items": test.undecided_items,
                    "metrics": stats,
                }
            )
    return results


def statistics(values: list[float | None]) -> dict:
    retained = np.array([v for v in values if v is not None], dtype=float)
    if not retained.size:
        return {"n": 0, "mean": None, "mcse": None, "mean_ci95": None, "replicate_p05_p95": None}
    mean = float(retained.mean())
    mcse = float(retained.std(ddof=1) / np.sqrt(retained.size)) if retained.size > 1 else None
    return {
        "n": int(retained.size),
        "mean": mean,
        "mcse": mcse,
        "mean_ci95": [mean - 1.96 * mcse, mean + 1.96 * mcse] if mcse is not None else None,
        "replicate_p05_p95": np.quantile(retained, [0.05, 0.95]).tolist(),
    }


def summarize(rows: list[dict], design: list[Regime]) -> tuple[dict, float]:
    cells = defaultdict(list)
    for row in rows:
        cells[row["cell"], row["arm"]].append(row)
    report = {}
    maximum = 0.0
    for (cell, arm), grouped in sorted(cells.items()):
        regimen = design[cell]
        accuracy = {}
        differences = {}
        for name in METHODS:
            accuracy[name] = {
                phase: {
                    key: statistics([row["metrics"][name][phase][key] for row in grouped])
                    for key in grouped[0]["metrics"][name][phase]
                }
                for phase in ("in_regime", "shift", "recalibrated")
            }
            if name in {"logistic", "histogram_boost"}:
                diffs: list[float | None] = [
                    row["metrics"][name]["in_regime"]["ap"]
                    - row["metrics"]["checklist"]["in_regime"]["ap"]
                    for row in grouped
                ]
                differences[name] = statistics(diffs)
                maximum = max(maximum, differences[name]["mcse"] or 0.0)
        report[f"{cell:02}-{arm}"] = {
            "design": vars(regimen),
            "extraction": arm,
            "measurement": {
                name: statistics([row[name] for row in grouped])
                for name in (
                    "prevalence",
                    "shift_prevalence",
                    "artifact_failure",
                    "missing_previsit",
                    "undecided_items",
                )
            },
            "methods": accuracy,
            "paired_ap_difference": differences,
        }
    return report, maximum


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.jobs <= 8:
        parser.error("the study supports one to eight local processes")
    args.output.mkdir(parents=True, exist_ok=True)
    raw_path = args.output / "authorization-replicates.jsonl"
    if raw_path.exists():
        raise SystemExit("Use a fresh output directory to preserve earlier evidence.")
    settings = DESIGN["replications"]
    limit = 1 if args.smoke else settings["initial"]
    design = regimes()
    selected = [design[0], design[15]] if args.smoke else design
    rows: list[dict] = []
    start = 0
    began = perf_counter()
    with raw_path.open("x") as stream, ProcessPoolExecutor(max_workers=args.jobs) as executor:
        while True:
            batch = [(item, repeat) for repeat in range(start, limit) for item in selected]
            for pair in executor.map(run_one, batch, chunksize=1):
                for row in pair:
                    rows.append(row)
                    stream.write(json.dumps(row, allow_nan=False, separators=(",", ":")) + "\n")
                stream.flush()
            cells, maximum = summarize(rows, design)
            elapsed = perf_counter() - began
            print(
                f"{limit} repeats per cell. Max paired AP MCSE {maximum:.6f}. {elapsed:.1f}s",
                flush=True,
            )
            if args.smoke or maximum <= settings["maximum_ap_mcse"] or limit >= settings["cap"]:
                break
            start, limit = limit, min(settings["cap"], limit + settings["increment"])
    report = {
        "scope": "smoke" if args.smoke else "preregistered primary",
        "seed": DESIGN["seed"],
        "design_sha256": sha256(DESIGN_PATH.read_bytes()).hexdigest(),
        "replicates_per_cell": limit,
        "cells": cells,
        "maximum_paired_ap_mcse": maximum,
        "raw_sha256": sha256(raw_path.read_bytes()).hexdigest(),
    }
    (args.output / "authorization-summary.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n"
    )


if __name__ == "__main__":
    main()
