"""Explore the effect of breaking equal checklist ranks on average precision."""

import argparse
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean

import numpy as np
from authorization_study import (
    DESIGN,
    PARTITIONS,
    calibration_for_checklist,
    generate,
    intercept_for,
    project,
    regimes,
)
from sklearn.metrics import average_precision_score


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=Path("artifacts/research/h5-primary"))
    args = parser.parse_args()
    raw = args.results / "authorization-replicates.jsonl"
    grouped = defaultdict(list)
    design = regimes()
    with raw.open() as stream:
        for text in stream:
            row = json.loads(text)
            if row["arm"] != "error_free":
                continue
            regime = design[row["cell"]]
            seed = np.random.SeedSequence(
                (DESIGN["seed"], DESIGN["experiment_code"], regime.cell, row["replicate"])
            )
            streams = dict(zip(PARTITIONS, seed.spawn(len(PARTITIONS)), strict=True))
            intercept = generate(
                PARTITIONS["intercept_development"],
                np.random.default_rng(streams["intercept_development"]),
                regime,
                shifted=False,
            )
            offset = intercept_for(intercept.log_odds, regime.prevalence)
            measurements = []
            for name in ("train", "test"):
                source, measure = streams[name].spawn(2)
                cohort = generate(
                    PARTITIONS[name],
                    np.random.default_rng(source),
                    regime,
                    shifted=False,
                )
                measurements.append(
                    project(cohort, offset, np.random.default_rng(measure), observed_error=False)
                )
            train, test = measurements
            _, slope = calibration_for_checklist(train)
            direction = 1 if slope is None or slope >= 0 else -1
            sorted_rows = np.lexsort((test.tie, -direction * test.checklist))
            unique_rank = np.empty(test.y.shape)
            unique_rank[sorted_rows] = np.arange(len(test.y), 0, -1)
            distinct_ap = float(average_precision_score(test.y, unique_rank))
            grouped[regime.interaction].append(
                {
                    "checklist_ap_change": distinct_ap
                    - row["metrics"]["checklist"]["in_regime"]["ap"],
                    "logistic_minus_tie_matched_checklist": row["metrics"]["logistic"]["in_regime"][
                        "ap"
                    ]
                    - distinct_ap,
                }
            )
    result = {
        str(interaction): {
            "replicates": len(rows),
            **{key: mean(row[key] for row in rows) for key in rows[0]},
        }
        for interaction, rows in sorted(grouped.items())
    }
    output = json.dumps(result, indent=2) + "\n"
    (args.results / "tie-sensitivity.json").write_text(output)
    print(output, end="")


if __name__ == "__main__":
    main()
