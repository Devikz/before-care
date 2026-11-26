"""Render the H8 paired queue contrasts and local cumulative-incidence figure."""

import argparse
import json
from pathlib import Path
from typing import Any

from matplotlib import pyplot as plt
from matplotlib.ticker import PercentFormatter

POLICIES = {
    "eligible_fifo": ("Eligible FIFO", "#365d7a", "--"),
    "urgency_deadline": ("Urgency and deadline", "#ac6327", "-."),
    "urgency_deadline_gap": ("Urgency, deadline and gap", "#146c5c", "-"),
}
URGENCY = ("urgent", "expedited", "routine")


def render(result: dict[str, Any]) -> str:
    if result["scope"] != "H8 matched queue study" or result["replicates"] != 200:
        raise ValueError("The completed matched queue study is required.")
    reference = result["policies"]["eligible_fifo"]["all"]
    lines = [
        "# Staffed authorization queue simulation",
        "",
        f"The SimPy study ran {result['replicates']} matched workloads across three dispatch "
        f"policies. Each policy saw {reference['accrued']:,} accrued synthetic requests, "
        f"including {reference['eligible']:,} reviewable cases. "
        f"Unreviewable requests went to manual review ({reference['unreviewable']:,}).",
        "",
        "| Policy | Eligible deadline misses | Urgent p95 wait | Expedited p95 wait | "
        "Routine p95 wait |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for key, (name, _, _) in POLICIES.items():
        metrics = result["policies"][key]
        total = metrics["all"]
        waits = " | ".join(f"{metrics[level]['p95_wait_hours']['mean']:.1f} h" for level in URGENCY)
        lines.append(
            f"| {name} | {total['missed']:,}/{total['eligible']:,} "
            f"({100 * total['missed'] / total['eligible']:.2f}%) | {waits} |"
        )
    lines.extend(
        [
            "",
            "| Policy versus eligible FIFO | Missed deadline difference (pp) | Urgent p95 "
            "difference (h) | Expedited p95 difference (h) | Routine p95 difference (h) |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
    )

    def interval(field: dict[str, Any], scale: int) -> str:
        lo, hi = field["ci95"]
        return f"{field['mean'] * scale:+.3f} [{lo * scale:+.3f}, {hi * scale:+.3f}]"

    for policy, values in result["deltas_vs_fifo"].items():
        differences = " | ".join(interval(values["p95_wait_hours"][level], 1) for level in URGENCY)
        lines.append(
            f"| {POLICIES[policy][0]} | {interval(values['missed_share'], 100)} | {differences} |"
        )
    statement = (
        "Observed H8 point estimates met the predeclared direction in all three strata."
        if result["h8_observed_gate"]
        else "Observed H8 point estimates missed the combined deadline and upper-tail wait gate."
    )
    lines.extend(
        [
            "",
            statement + " Brackets give paired 95% Monte Carlo intervals across replications.",
            "",
            "## Cumulative incidence through 30 days",
            "",
            "| Policy | Urgency | Eligible | Served | Abandoned | Denied | Manual escalation |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for key, (name, _, _) in POLICIES.items():
        for level in URGENCY:
            record = result["policies"][key][level]
            cif = record["curves"]
            values = " | ".join(
                f"{100 * cif[event][-1]:.1f}%"
                for event in ("served", "abandoned", "denied", "manual")
            )
            lines.append(f"| {name} | {level} | {record['eligible']:,} | {values} |")
    lines.extend(
        [
            "",
            "Aalen-Johansen curves treat served, abandonment, final denial and manual "
            "escalation as competing events. Administrative follow-up censors unresolved "
            "episodes. Curves are averaged over the matched replications. The plotted measure "
            "is incidence of served care, with separate urgency panels.",
            "",
            "## Design and limits",
            "",
            "After a 30-day warm-up, 90 days of arrivals accrued with 30 additional days of "
            "follow-up. Background demand continued. Three simulated reviewers worked "
            "weekdays from 08:00 to 17:00. Work in progress paused outside these hours. "
            "Matched arms received the same case arrivals, documentation delay, review "
            "durations, deadlines, patience and post-review outcomes.",
            "",
            "Every policy selects from the highest clinician-set urgency among eligible "
            "waiters. The FIFO arm uses eligibility time within that stratum. Deadline "
            "uses the assigned deadline. The gap policy advances the deadline score by up "
            "to 10 hours for documented gaps. The eligible wait limit triggers manual "
            "escalation. This bound starts at eligibility. Request-level p95 also includes "
            "time awaiting documentation and can exceed the eligible wait limit. "
            "The case inputs contain no payment or payer-based priority data.",
            "",
            "The deadline measure records whether the case became ready by its internal "
            "due time. Its denominator includes every reviewable accrual case, including "
            "those with a later manual or competing exit. Wait ends at first review or "
            "the observed exit for a case that never starts. Reported p95s are the mean "
            "replicate p95s. These are study definitions under the fictional calendar. "
            "Results provide no real waiting-time or staffing forecast.",
            "",
            f"Raw results SHA-256 `{result['raw_sha256']}`. "
            f"Design SHA-256 `{result['design_sha256']}`.",
            "",
            "Run `make queue-study QUEUE_STUDY_OUT=<fresh-local-directory>` and "
            "`uv run --locked --group research python evaluation/verify_queue_study.py`. "
            "Results and the plot are in `artifacts/research/queue-primary/`. "
            "See the [fixed design](queue-design.json).",
            "",
        ]
    )
    return "\n".join(lines)


def plot(result: dict[str, Any], output: Path) -> None:
    plt.switch_backend("Agg")
    fig, panels = plt.subplots(1, 3, figsize=(13, 4.7), sharey=True, layout="constrained")
    fig.suptitle("Simulated cumulative incidence of served care", fontsize=15, fontweight="bold")
    day = [hour / 24 for hour in result["hours"]]
    for ax, level in zip(panels, URGENCY, strict=True):
        for key, (name, color, style) in POLICIES.items():
            served = result["policies"][key][level]["curves"]["served"]
            ax.step(day, served, where="post", color=color, linestyle=style, label=name, lw=1.9)
        ax.set_title(level.capitalize(), loc="left", fontweight="normal")
        ax.grid(axis="y", alpha=0.22)
        ax.yaxis.set_major_formatter(PercentFormatter(1))
        ax.set_xlabel("Days from request")
        ax.set_xlim(0, 30)
        ax.set_ylim(0, 1)
        ax.spines[["top", "right"]].set_visible(False)
    panels[0].set_ylabel("Cumulative incidence")
    panels[-1].legend(loc="lower right", frameon=False, fontsize=8)
    fig.savefig(output, dpi=180, facecolor="white")
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=Path("artifacts/research/queue-primary"))
    parser.add_argument("--report", type=Path, default=Path("evaluation/queue-report.md"))
    args = parser.parse_args()
    result = json.loads((args.results / "queue-summary.json").read_bytes())
    args.report.write_text(render(result))
    plot(result, args.results / "queue-incidence.png")


if __name__ == "__main__":
    main()
