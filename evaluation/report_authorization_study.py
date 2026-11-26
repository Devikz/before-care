"""Render the H5 estimates and decision rule from checked local aggregates."""

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import mean
from typing import Any


def score(row: dict[str, Any], method: str, regime: str, metric: str) -> float:
    return float(row["methods"][method][regime][metric]["mean"])


def pooled(rows: list[dict[str, Any]]) -> dict[str, float]:
    records = [row["paired_ap_difference"]["logistic"] for row in rows]
    delta = mean(item["mean"] for item in records)
    mcse = math.sqrt(sum(item["mcse"] ** 2 for item in records)) / len(records)
    return {
        "delta": delta,
        "mcse": mcse,
        "lower": delta - 1.96 * mcse,
        "upper": delta + 1.96 * mcse,
    }


def interval(estimate: dict[str, Any]) -> str:
    lower, upper = estimate["mean_ci95"]
    return f"{estimate['mean']:+.3f} [{lower:+.3f}, {upper:+.3f}]"


def render(summary: dict[str, Any], ties: dict[str, Any]) -> str:
    if summary["scope"] != "preregistered primary":
        raise ValueError("The report requires the full preregistered run.")
    repeats = summary["replicates_per_cell"]
    count = len(summary["cells"])
    cells = list(summary["cells"].values())
    grouped: dict[tuple[str, float], list[dict[str, Any]]] = defaultdict(list)
    for row in cells:
        grouped[row["extraction"], row["design"]["interaction"]].append(row)
    precision = summary["maximum_paired_ap_mcse"]
    lines = [
        "# Synthetic authorization simulation",
        "",
        f"The completed H5 experiment contains {count} design cells and {repeats} "
        f"replicates per cell. The largest paired average-precision Monte Carlo "
        f"standard error (MCSE) was **{precision:.5f}**.",
        "",
        "The endpoint was synthetic initial documentation denial or information pend "
        "within 14 days of submission. The four methods used the same case draws. "
        "Inputs were restricted to the simulated pre-submission record.",
        "",
        "## H5 estimates",
        "",
        "| Extraction | Interaction log odds | Logistic minus checklist AP | 95% MC interval |",
        "| --- | ---: | ---: | ---: |",
    ]
    decisions = {}
    for (arm, interaction), rows in sorted(grouped.items()):
        p = pooled(rows)
        lines.append(
            f"| {arm.replace('_', ' ')} | {interaction:.2f} | {p['delta']:+.4f} | "
            f"[{p['lower']:+.4f}, {p['upper']:+.4f}] |"
        )
        decisions[arm, interaction] = p
    clean0, clean1 = [decisions["error_free", interaction] for interaction in (0.0, 1.25)]
    noisy0, noisy1 = [decisions["observed_error", interaction] for interaction in (0.0, 1.25)]
    for label, lo, hi in (
        ("Error-free arm", clean0, clean1),
        ("Observed-error arm", noisy0, noisy1),
    ):
        passed = lo["upper"] <= 0.02 and hi["lower"] > 0.02
        lines.extend(
            [
                "",
                f"{label} {'supports' if passed else 'does not support'} both registered "
                "H5 contrasts at the pooled 95% Monte Carlo interval thresholds.",
            ]
        )
    lines.extend(
        [
            "",
            "In an exploratory rank sensitivity, the common seed breaks exact checklist ties "
            "while preserving the order of non-tied categories. For the error-free "
            "checklist-only mechanism, it raises checklist AP by "
            f"{ties['0.0']['checklist_ap_change']:.4f} and changes the logistic contrast to "
            f"{ties['0.0']['logistic_minus_tie_matched_checklist']:+.4f}. With interaction the "
            "rank-matched logistic contrast remains "
            f"{ties['1.25']['logistic_minus_tie_matched_checklist']:+.4f}. The primary table "
            "retains the prespecified stepwise AP with ties grouped.",
            "",
            "Pooling gives equal weight to the eight independently seeded regimes in each "
            "extraction and interaction group. The interval describes simulation precision "
            "over those fixed regimes. The table below retains each regime and its interval.",
            "",
            "## All in-regime contrasts",
            "",
            "| Cell | Extraction | Noise SD | Payer SD | Interaction | Prevalence | Checklist AP | "
            "Logistic Δ AP (95% MC interval) | Histogram boost Δ AP (95% MC interval) |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for row in cells:
        d = row["design"]
        contrasts = row["paired_ap_difference"]

        lines.append(
            f"| {d['cell']:02} | {row['extraction'].replace('_', ' ')} | "
            f"{d['noise']:.2f} | {d['payer']:.2f} | {d['interaction']:.2f} | "
            f"{row['measurement']['prevalence']['mean']:.3f} | "
            f"{score(row, 'checklist', 'in_regime', 'ap'):.3f} | "
            f"{interval(contrasts['logistic'])} | {interval(contrasts['histogram_boost'])} |"
        )
    lines.extend(
        [
            "",
            "## Calibration, decisions and modeled shift",
            "",
            "| Extraction | Method | In-regime Brier | In-regime net benefit | Shifted Brier | "
            "Shifted slope | Slope after 200-label recalibration |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for arm in ("error_free", "observed_error"):
        rows = [row for row in cells if row["extraction"] == arm]
        for method in ("prevalence", "checklist", "logistic", "histogram_boost"):
            values = [
                mean(score(row, method, partition, metric) for row in rows)
                for partition, metric in (
                    ("in_regime", "brier"),
                    ("in_regime", "net_benefit"),
                    ("shift", "brier"),
                )
            ]
            slopes = (
                "Undefined | Undefined"
                if method == "prevalence"
                else " | ".join(
                    f"{mean(score(row, method, stage, 'calibration_slope') for row in rows):.3f}"
                    for stage in ("shift", "recalibrated")
                )
            )
            lines.append(
                f"| {arm.replace('_', ' ')} | {method.replace('_', ' ')} | "
                f"{values[0]:.4f} | {values[1]:.4f} | {values[2]:.4f} | {slopes} |"
            )
    lines.extend(
        [
            "",
            "## Methods and limitations",
            "",
            "The frozen design uses eight fictional payer intercepts, six documentation items, "
            "latent effects for repeated patients, and an interaction between two observed "
            "pre-submission covariates. An intercept-only simulator draw calibrates the event "
            "prevalence. Each replicate independently draws 2,000 train, 500 validation, 1,000 "
            "test, 200 post-shift calibration and 1,000 shifted test cases. Patient records stay "
            "in their assigned partition. A fixed 20% of events in each cohort repeat a patient. "
            "Payer labels and true outcome scores stay outside the features.",
            "",
            "The observed-error arm uses the 24-case Phi validation summary. It models two "
            "decisive met detections among nine gold met, one decisive unmet detection among "
            "eight explicitly unmet targets, and one artifact failure across 24 requests. "
            "These small-case proportions parameterize an illustrative missing-evidence "
            "mechanism. Four percent independent pre-visit covariate missingness is shared "
            "across arms. The locked final extraction labels and rows stayed closed.",
            "",
            "Training fits the checklist calibrator, median imputation and spline basis. "
            "Validation average precision selects between the two penalized logistic fits and "
            "the two histogram boosting fits. The decision curve uses a 0.20 threshold, a "
            "20% capacity cap and a common seeded tie order. Shift increases prevalence by "
            "0.10 and halves the checklist and interaction logits. Neither outcome nor the "
            "derived predictions enter the workbench.",
            "",
            "The parameter grid and typed features approximate a hypothetical mechanism. "
            "The results measure model behavior inside that mechanism. They provide no payer "
            "or real-patient accuracy estimate. MC intervals are normal approximations for "
            "replicate means. The checked full machine summary also retains intercepts, "
            "dispersion, precision and all four methods across all three phases.",
            "",
            f"Raw fixed-seed result SHA-256 `{summary['raw_sha256']}`. "
            f"Design SHA-256 `{summary['design_sha256']}`.",
            "",
            "Reproduce with `make authorization-study STUDY_OUT=<fresh-local-directory>` "
            "and verify using `python3.12 evaluation/verify_authorization_study.py`. "
            "The exploratory rank analysis is in `evaluation/authorization_tie_sensitivity.py`. "
            "Original results are under `artifacts/research/h5-primary/`. "
            "See the [protocol](protocol.md) and [design](authorization-design.json).",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=Path("artifacts/research/h5-primary"))
    parser.add_argument("--output", type=Path, default=Path("evaluation/authorization-report.md"))
    args = parser.parse_args()
    summary = json.loads((args.results / "authorization-summary.json").read_bytes())
    ties = json.loads((args.results / "tie-sensitivity.json").read_bytes())
    args.output.write_text(render(summary, ties))


if __name__ == "__main__":
    main()
