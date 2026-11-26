"""Project public-safe aggregates from the retained research summaries."""

import argparse
import json
from math import sqrt
from pathlib import Path
from statistics import mean
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "artifacts/research"
OUTPUT = ROOT / "frontend/src/data/enterprise-research.json"


def read(path: Path) -> dict[str, Any]:
    result: dict[str, Any] = json.loads(path.read_bytes())
    return result


def export() -> str:
    ml = read(ARTIFACTS / "h5-primary/authorization-summary.json")
    cells = [c for c in ml["cells"].values() if c["extraction"] == "observed_error"]
    methods = []
    for key, title in (
        ("prevalence", "Prevalence baseline"), ("checklist", "Deterministic checklist"),
        ("logistic", "Logistic regression"), ("histogram_boost", "Histogram gradient boosting"),
    ):
        fits = [c["methods"][key] for c in cells]
        ap = [f["in_regime"]["ap"] for f in fits]
        center = mean(a["mean"] for a in ap)
        mcse = sqrt(sum(a["mcse"] ** 2 for a in ap)) / len(ap)
        methods.append({
            "name": title, "ap": center, "interval": [center - 1.96 * mcse, center + 1.96 * mcse],
            "shiftAveragePrecision": mean(f["shift"]["ap"]["mean"] for f in fits),
            "slope": [
                mean(f[phase]["calibration_slope"]["mean"] for f in fits)
                if key != "prevalence" else None
                for phase in ("in_regime", "shift", "recalibrated")
            ],
        })
    extraction = read(ROOT / "evaluation/extraction-summary.json")
    audit = read(ROOT / "artifacts/release/technical-review-20261125/historical-metric-audit.json")
    if audit["historical_artifact_sha256"] != extraction["sealed_artifact_sha256"]:
        raise ValueError("The reported held-out retrieval audit does not match the retained run")
    agent = read(ARTIFACTS / "h4-primary/evidence-agent-summary.json")
    finance = read(ARTIFACTS / "finance-primary/finance-summary.json")
    finance_keys = (
        "total_cents_per_episode", "payer_cents_per_episode", "patient_cents_per_episode",
        "labor_cents_per_episode", "served_share", "abandoned_share", "initial_approval_share",
        "paid_claim_share", "weekly_payer_cents", "weekly_patient_cents",
    )
    queue = read(ARTIFACTS / "queue-primary/queue-summary.json")
    forecast = finance["forecast"]["independent"]
    data = {
        "methods": methods, "mlCells": len(cells),
        "extraction": {
            "cases": extraction["cases"],
            "rules": extraction["status_metrics"]["baseline"]["macro_f1"],
            "phi": extraction["status_metrics"]["context"]["macro_f1"],
            "delta": extraction["paired_status_macro_f1_delta"],
            "interval": extraction["percentile_ci_95"],
            "ranks": {key: value for key, value in audit["retrieval"]["counts_by_rank"].items()},
        },
        "retrieval": {
            "cases": agent["n"], "gold": agent["gold_spans"],
            "arms": {key: {k: agent[key][k] for k in (
                "retrieved", "exact_matches", "p50_ms", "p95_ms",
            )} for key in ("fixed", "agent")},
        },
        "queueDelay": {
            "replicates": queue["replicates"],
            "policies": {
                policy: {urgency: values[urgency]["p95_wait_hours"]
                         for urgency in ("urgent", "expedited", "routine")}
                for policy, values in queue["policies"].items()
                if policy in ("eligible_fifo", "urgency_deadline")
            },
        },
        "forecast": {
            "replicates": finance["replicates"], "episodes": finance["episodes_per_replicate"],
            "scenarios": {label: {k: v for k, v in forecast[label].items() if k in finance_keys}
                          for label in ("reference", "documentation")},
            "delta": forecast["paired_delta"],
            "drivers": sorted(
                finance["sensitivity"]["indices"]["total_cents_per_episode"],
                key=lambda v: v["ST"], reverse=True,
            )[:4],
        },
    }
    return json.dumps(data, indent=2) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    options = parser.parse_args()
    summary = export()
    if options.check:
        if OUTPUT.read_text() != summary:
            raise SystemExit("Displayed research aggregates differ from the retained outputs")
    else:
        OUTPUT.write_text(summary)
    print("Historical research display aggregates verified.")


if __name__ == "__main__":
    main()
