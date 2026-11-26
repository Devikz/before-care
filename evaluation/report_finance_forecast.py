"""Render the synthetic cash forecast report and publication-sized local figures."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from matplotlib import pyplot as plt
from matplotlib.ticker import FuncFormatter

COLORS = {"reference": "#365d7a", "documentation": "#146c5c"}


def dollars(cents: float, *, signed: bool = False) -> str:
    prefix = "-" if cents < 0 else "+" if signed else ""
    return f"{prefix}${abs(cents) / 100:,.2f}"


def make_figures(out: Path, report: dict[str, Any]) -> None:
    data = report["forecast"]["independent"]
    fig, panels = plt.subplots(2, 1, figsize=(11, 7.5), sharex=True, layout="constrained")
    fig.suptitle("Synthetic weekly cash receipts", fontsize=18, fontweight="bold")
    for ax, (metric, title) in zip(
        panels,
        (("weekly_payer_cents", "Payer cash"), ("weekly_patient_cents", "Patient cash")),
        strict=True,
    ):
        ax.set_title(title, loc="left")
        for arm, color in COLORS.items():
            p05, p50, p95 = zip(*data[arm][metric], strict=True)
            week = range(1, len(p50) + 1)
            ax.fill_between(week, p05, p95, color=color, alpha=0.16)
            ax.plot(
                week,
                p50,
                color=color,
                linewidth=2,
                linestyle="--" if arm == "reference" else "-",
                label=arm.capitalize(),
            )
        ax.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f"${value / 100:,.0f}"))
        ax.grid(axis="y", alpha=0.20)
        ax.spines[["top", "right"]].set_visible(False)
    panels[0].legend(loc="upper right", title="Path assumptions")
    panels[1].set_xticks([1, 8, 16, 24, 32, 40, 48, 52])
    panels[1].set_xlim(1, 52)
    panels[1].set_xlabel("Forecast week · shaded bands show 5th to 95th percentiles")
    fig.savefig(out / "weekly-cash.png", dpi=180, facecolor="white")
    plt.close(fig)

    tornado = report["sensitivity"]["tornado"]
    influence = sorted(
        tornado,
        key=lambda row: abs(row["lower_quantile_change"][0] - row["upper_quantile_change"][0]),
    )[-8:]
    fig, ax = plt.subplots(figsize=(11, 5.2), layout="constrained")
    ax.set_title("One-at-a-time sensitivity of cash per episode", loc="left", fontweight="bold")
    for i, row in enumerate(influence):
        for metric, color, satellite in (
            ("lower_quantile_change", "#365d7a", -0.16),
            ("upper_quantile_change", "#146c5c", 0.16),
        ):
            ax.barh(
                i + satellite,
                row[metric][0] / 100,
                color=color,
                height=0.30,
                label=metric.replace("_", " ") if i == 0 else None,
            )
    labels = [
        row["latent"]
        .replace("_", " ")
        .replace(" service", " service completion")
        .replace(" claim", " claim payment")
        for row in influence
    ]
    ax.set_yticks(range(len(influence)), labels)
    ax.set_xlabel("Change in 52-week receipts per episode (dollars)")
    ax.axvline(0, color="#222222", linewidth=1)
    ax.grid(axis="x", alpha=0.20)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(loc="lower right")
    fig.savefig(out / "cash-tornado.png", dpi=180, facecolor="white")
    plt.close(fig)


def render(report: dict[str, Any]) -> str:
    if report["scope"] != "preregistered finance":
        raise ValueError("A final report requires the full forecast.")
    rows = [
        "# Paired cash and access forecast",
        "",
        f"The simulation used {report['replicates']:,} paired runs of "
        f"{report['episodes_per_replicate']} synthetic episodes across {report['members']} "
        "fictional members and two benefit variants. Cash totals reflect 52 forecast weeks. "
        "The maximum Monte Carlo standard error (MCSE) was "
        f"**{dollars(report['max_total_cents_mcse'])} per episode** for combined receipts "
        f"and **{report['max_served_share_mcse'] * 100:.3f} percentage points** for served share.",
        "",
        "| Rate dependence | Assumptions | Payer cash per episode | Patient cash per episode | "
        "Served | Abandoned | Labor per episode |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for mode, result in report["forecast"].items():
        for name in ("reference", "documentation"):
            a = result[name]
            rows.append(
                f"| {mode} | {name} | {dollars(a['payer_cents_per_episode']['mean'])} | "
                f"{dollars(a['patient_cents_per_episode']['mean'])} | "
                f"{100 * a['served_share']['mean']:.2f}% | "
                f"{100 * a['abandoned_share']['mean']:.2f}% | "
                f"{dollars(a['labor_cents_per_episode']['mean'])} |"
            )
    rows.extend(
        [
            "",
            "| Rate dependence | Paired receipts per episode (95% MC interval) | "
            "Paired served change (95% MC interval, pp) |",
            "| --- | ---: | ---: |",
        ]
    )
    for mode, result in report["forecast"].items():
        d = result["paired_delta"]
        cash, service = d["total_cents_per_episode"], d["served_share"]
        c0, c1 = cash["mean_ci95"]
        s0, s1 = service["mean_ci95"]
        rows.append(
            f"| {mode} | {dollars(cash['mean'], signed=True)} "
            f"[{dollars(c0, signed=True)}, {dollars(c1, signed=True)}] | "
            f"{100 * service['mean']:+.2f} [{100 * s0:+.2f}, {100 * s1:+.2f}] |"
        )
    rows.extend(
        [
            "",
            "The weekly cash figures show the simulated 5th, 50th and 95th percentiles for "
            "each payer and patient series. These bands describe variation across simulated "
            "forecast realizations. The table intervals describe precision of the paired mean.",
            "",
            "## Sensitivity",
            "",
            f"SALib used {report['sensitivity']['base_draws']} base Sobol draws "
            f"and {report['sensitivity']['sample_rows']:,} evaluations. Each estimate averaged "
            "three fixed event draws. The factors are independent uniform coordinates "
            "transformed into Dirichlet sticks and Beta conditional rates. The study also "
            "varied one coordinate at a time between its 10th and 90th percentiles.",
            "",
            "| Metric | Leading independent latent | First-order index | Total-order index "
            "(95% bootstrap half-width) |",
            "| --- | --- | ---: | ---: |",
        ]
    )
    for key, result in report["sensitivity"]["indices"].items():
        for row in sorted(result, key=lambda v: v["ST"], reverse=True)[:3]:
            rows.append(
                f"| {key.replace('_', ' ')} | {row['latent'].replace('_', ' ')} | "
                f"{row['S1']:.3f} | {row['ST']:.3f} ± {row['ST_conf']:.3f} |"
            )
    baseline = report["forecast"]["independent"]["reference"]
    repeats = baseline["repeated_same_year_postings"]["mean"]
    outside = baseline["outside_horizon_cents"]["mean"]
    rows.extend(
        [
            "",
            "The correlation check uses a Gaussian copula with 0.55 latent correlation "
            "between conditional rates and retains the same marginals. It uses the same "
            "event streams as the independent run. The reported Sobol indices apply to the "
            "independent latent design.",
            "",
            "## Design and limits",
            "",
            "Path weights have Dirichlet concentration 180. Conditional Beta rates use "
            "concentration 120. These spreads are scenario assumptions. Event random streams "
            "are separate from the parameter streams and shared across both scenarios. "
            "Positive delays use shifted lognormal draws around the assumption file medians. "
            "The 52-week boundary censors receipts after week 52. An assumed 55% of episodes "
            "unserved at the horizon are assigned modeled abandonment.",
            "",
            "Eligible adjudications update the original production benefit allocation "
            "sequentially by simulated posting time. The accumulator key uses the service "
            "year. Each member may post multiple claims. The reference independent arm "
            f"averaged {repeats:.1f} repeated same-year postings and "
            f"{dollars(outside)} of cash after the reporting horizon across the cohort.",
            "",
            "Results describe the fictional scenarios. The model estimates cash receipts "
            "and access under the stated assumptions. It does not estimate measured savings, "
            "profit or clinical outcomes.",
            "",
            f"Design SHA-256 `{report['design_sha256']}`. "
            f"Raw paired run SHA-256 `{report['replicate_sha256']}`.",
            "",
            "Run `make finance-study FINANCE_STUDY_OUT=<fresh-local-directory>`. Verify "
            "with `PYTHONPATH=src uv run --locked --group research python "
            "evaluation/verify_finance_forecast.py`. The machine summary and figures remain "
            "under `artifacts/research/finance-primary/`.",
            "",
        ]
    )
    return "\n".join(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=Path("artifacts/research/finance-primary"))
    parser.add_argument("--report", type=Path, default=Path("evaluation/finance-report.md"))
    args = parser.parse_args()
    report = json.loads((args.results / "finance-summary.json").read_bytes())
    args.report.write_text(render(report))
    plt.switch_backend("Agg")
    make_figures(args.results, report)


if __name__ == "__main__":
    main()
