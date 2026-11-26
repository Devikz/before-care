"""Independently verify fixed Holm decisions, seed replay and binomial intervals."""

import argparse
import json
import math
from hashlib import sha256
from pathlib import Path

import numpy as np
from monitoring_study import cohort, exact_interval, multiplicity


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def verify(directory: Path) -> None:
    mask = multiplicity(
        np.array([0.024, 0.030, 0.052, 0.024]),
        np.array([0.049, 0.031, 0.020, 0.051]),
        0.05,
    )
    require(
        mask.tolist() == [[True, True], [False, False], [False, True], [True, False]],
        "Holm boundary control failed",
    )
    require(
        exact_interval(0, 2000)[0] == exact_interval(2000, 2000)[1] - 1 == 0,
        "exact interval endpoint control failed",
    )
    summary = json.loads((directory / "monitoring-summary.json").read_bytes())
    raw = directory / "monitoring-pvalues.npz"
    require(
        sha256(raw.read_bytes()).hexdigest() == summary["raw_sha256"], "p-value manifest mismatch"
    )
    count = 32 if summary["scope"] == "clustered H9 monitoring" else 4
    cases = summary["cells"]
    require(len(cases) == count, "the expected monitoring design cells are incomplete")
    with np.load(raw, allow_pickle=False) as archive:
        require(len(archive.files) == count, "p-value cell count mismatch")
        for entry in cases:
            index = entry["cell"]
            pvalues = archive[f"cell_{index:02}"]
            n = entry["repetitions"]
            require(
                pvalues.shape == (n, 2) and np.isfinite(pvalues).all(), "invalid retained p-values"
            )
            if index in {0, count - 1}:
                _, replay = cohort(
                    entry["clusters_per_group"], n, entry["gap"], entry["drift_sd"], index
                )
                require(np.array_equal(pvalues, replay), "monitoring seed replay changed")
            minimum = np.min(pvalues, axis=1)
            rejection = (pvalues <= 0.05) & (minimum[:, None] <= 0.025)
            flags = (*rejection.T, rejection.any(axis=1), rejection.all(axis=1))
            for row, estimates in zip(flags, entry["detection"].values(), strict=True):
                detected = int(row.sum())
                require(
                    detected == estimates["count"]
                    and math.isclose(detected / n, estimates["share"])
                    and exact_interval(detected, n) == estimates["ci95"],
                    "monitoring detection count or interval changed",
                )
    print(f"Verified {count} monitoring cells and independent Holm and seed controls.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--results", type=Path, default=Path("artifacts/research/monitoring-primary")
    )
    args = parser.parse_args()
    verify(args.results)


if __name__ == "__main__":
    main()
