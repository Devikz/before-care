"""Summarize the verified synthetic monitoring experiment and render power curves."""

import argparse
import json
from pathlib import Path
from typing import Any

from matplotlib import pyplot as plt
from matplotlib.ticker import PercentFormatter


def percentage(data: dict[str, Any]) -> str:
    lo, hi = data["ci95"]
    return f"{100 * data['share']:.2f}% [{100 * lo:.1f}, {100 * hi:.1f}]"


def both_shifts(cells: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [row for row in cells if row["gap"] == 0.05 and row["drift_sd"] == 0.30]


def render(d: dict[str, Any]) -> str:
    if d["scope"] != "clustered H9 monitoring" or len(d["cells"]) != 32:
        raise ValueError("The complete monitoring result is required.")
    cells = d["cells"]
    rows = [
        "# Synthetic monitoring, drift and detection power",
        "",
        "Each cell used 2,000 independent seeded trials and two fixed groups of "
        "five-person clusters. Outcomes used an ICC of 0.05. The target absolute gap "
        "was five points from 20%, and the input shift was 0.30 standard deviations.",
        "",
        "## H9 when both effects are present",
        "",
        "| Participants per group | Gap detected (95% MC interval) | Drift detected "
        "(95% MC interval) |",
        "| ---: | ---: | ---: |",
    ]
    for row in both_shifts(cells):
        tests = row["detection"]
        rows.append(
            f"| {row['participants_per_group']:,} | {percentage(tests['disparity'])} | "
            f"{percentage(tests['drift'])} |"
        )
    design = d["power_design"]
    rows.extend(
        [
            "",
            f"The design calculation was {design['independent_per_group']:,} independent "
            f"participants per group and {design['clustered_per_group']:,} after clustering. "
            f"The approximate 80%-power gap with 250 per group was "
            f"{100 * design['gap_at_250_per_group']:.2f} points. "
            "In the prespecified grid the first disparity-only gap with point-estimate "
            "power above 80% was 15 points for both 200 and 250 per group.",
            "",
            "The disparity statistic uses one mean per cluster with a two-sided Welch "
            "test. The drift statistic uses one independent observation per cluster "
            "and a two-sided asymptotic KS test. Holm controls the two comparisons at "
            "familywise 0.05. Intervals are exact binomial Monte Carlo intervals.",
            "",
            "## All simulation cells",
            "",
            "| Participants per group | Gap (pp) | Shift (SD) | Disparity rejections | "
            "Drift rejections | Any rejection |",
            "| ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for row in cells:
        results = row["detection"]
        rows.append(
            f"| {row['participants_per_group']} | {row['gap'] * 100:.1f} | "
            f"{row['drift_sd']:.2f} | {results['disparity']['count']} | "
            f"{results['drift']['count']} | {results['either_test']['count']} |"
        )
    rows.extend(
        [
            "",
            "## H6 on the already locked authorization experiment",
            "",
            "| Extraction | In-regime slope | Shift slope | Slope after 200 separate labels | "
            "H6 restoration gate |",
            "| --- | ---: | ---: | ---: | --- |",
        ]
    )

    def slope(entry: dict[str, Any]) -> str:
        lo, hi = entry["ci95"]
        return f"{entry['slope']:.3f} [{lo:.3f}, {hi:.3f}]"

    for arm, data in d["calibration"].items():
        gate = "met" if data["h6_passed"] else "missed"
        rows.append(
            f"| {arm.replace('_', ' ')} | {slope(data['in_regime'])} | "
            f"{slope(data['shift'])} | {slope(data['recalibrated'])} | {gate} |"
        )
    rows.extend(
        [
            "",
            "The shifted model used the untouched shifted test cohorts. Calibration "
            "parameters were fitted on exactly 200 separate target-regime labels in each "
            "replicate. Reported slope intervals describe Monte Carlo precision pooled "
            "equally across the 16 regime cells in each arm. The observed deterioration "
            "met the first H6 criterion. Mean restoration missed the registered range "
            "in both arms. The original model and application rules are unchanged.",
            "",
            "## Evidence-safety interpretation",
            "",
            "The independent zero-event design calculation gives a one-sided 95% bound of "
            f"{100 * d['hypothetical_independent_zero_failures_upper_60']:.2f}% "
            "for a hypothetical 60 independent trials. An upper bound of 1% after no "
            f"events requires {d['independent_zero_failures_trials_at_1_percent']} trials. "
            "The prior 60 source-context variants share ten construction families. "
            "The observed contextual count was 0/60, and 54/60 for the span-only guard. "
            "These observed fixture counts support no independence-based security bound. "
            "See the [evidence verification report](extraction-report.md).",
            "",
            "This experiment measures detection under deliberately planted distributions. "
            "It provides no real-world disparity prevalence or evidence of clinical equity.",
            "",
            f"Raw p-value archive SHA-256 `{d['raw_sha256']}`. "
            f"Design SHA-256 `{d['design_sha256']}`.",
            "",
            "Run `make monitoring-study MONITORING_STUDY_OUT=<fresh-local-directory>` "
            "after reproducing the [authorization study](authorization-report.md). "
            "Verify with `uv run --locked --group research python "
            "evaluation/verify_monitoring_study.py`. Full cell intervals and the figure are "
            "under `artifacts/research/monitoring-primary/`.",
            "",
        ]
    )
    return "\n".join(rows)


def plot(cells: list[dict[str, Any]], output: Path) -> None:
    plt.switch_backend("Agg")
    fig, ax = plt.subplots(figsize=(9, 5.4), layout="constrained")
    paired = both_shifts(cells)
    x = [cell["participants_per_group"] for cell in paired]
    for metric, title, color, symbol in (
        ("disparity", "5-point disparity", "#365d7a", "o"),
        ("drift", "0.30 SD drift", "#146c5c", "s"),
    ):
        data = [row["detection"][metric] for row in paired]
        point = [row["share"] for row in data]
        a, b = zip(*(row["ci95"] for row in data), strict=True)
        ax.errorbar(
            x,
            point,
            yerr=[
                [y - lo for y, lo in zip(point, a, strict=True)],
                [hi - y for y, hi in zip(point, b, strict=True)],
            ],
            marker=symbol,
            color=color,
            lw=2,
            capsize=3,
            label=title,
        )
    ax.axhline(0.8, linestyle="--", color="#666666", label="80% target")
    ax.set_title("Detection power under two planted shifts", loc="left", fontweight="bold")
    ax.set_ylabel("Detected across 2,000 trials")
    ax.set_xlabel("Participants per group · clusters of five")
    ax.yaxis.set_major_formatter(PercentFormatter(1))
    ax.set_ylim(0, 1.04)
    ax.grid(axis="y", alpha=0.2)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(loc="lower right", frameon=False)
    fig.savefig(output, dpi=180, facecolor="white")
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--results", type=Path, default=Path("artifacts/research/monitoring-primary")
    )
    parser.add_argument("--report", type=Path, default=Path("evaluation/monitoring-report.md"))
    args = parser.parse_args()
    d = json.loads((args.results / "monitoring-summary.json").read_bytes())
    args.report.write_text(render(d))
    plot(d["cells"], args.results / "monitoring-power.png")


if __name__ == "__main__":
    main()
