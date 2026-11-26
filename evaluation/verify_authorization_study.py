"""Check replication completeness and the reported paired ADEMP estimators."""

import argparse
import json
import math
import statistics
from collections import defaultdict
from hashlib import file_digest, sha256
from pathlib import Path
from typing import Any

ARMS = {"error_free", "observed_error"}
LEARNED = ("logistic", "histogram_boost")
OUTCOMES = ("in_regime", "shift", "recalibrated")


def read_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_bytes())
    if not isinstance(payload, dict):
        raise ValueError("Expected an authorization simulation result object.")
    return payload


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def verify(root: Path, design_path: Path, smoke_path: Path | None) -> None:
    config = read_json(design_path)
    summary = read_json(root / "authorization-summary.json")
    raw = root / "authorization-replicates.jsonl"
    with raw.open("rb") as stream:
        digest = file_digest(stream, "sha256").hexdigest()
    require(digest == summary["raw_sha256"], "replicate hash differs from the summary")
    require(
        summary["design_sha256"] == sha256(design_path.read_bytes()).hexdigest(),
        "design differs from the result",
    )
    repeats = summary["replicates_per_cell"]
    settings = config["replications"]
    full_study = summary["scope"] == "preregistered primary"
    design_cells = math.prod(
        len(levels) for factor, levels in config["factors"].items() if factor != "extraction"
    )
    if full_study:
        require(
            repeats in range(settings["initial"], settings["cap"] + 1, settings["increment"]),
            "replication count violates the registered stop rule",
        )
        require(len(summary["cells"]) == 2 * design_cells, "missing preregistered cells")

    replication: dict[tuple[int, int], dict[str, dict[str, Any]]] = defaultdict(dict)
    contrasts: dict[tuple[int, str, str], list[float]] = defaultdict(list)
    with raw.open() as stream:
        for line in stream:
            row = json.loads(line)
            cell, i, arm = row["cell"], row["replicate"], row["arm"]
            require(
                0 <= cell < design_cells and 0 <= i < repeats and arm in ARMS, "invalid row key"
            )
            pair = replication[cell, i]
            require(arm not in pair, "duplicate replication row")
            pair[arm] = row
            data = row["metrics"]
            require(len(data) == 4, "partial scoring result")
            require(
                all(set(method) == set(OUTCOMES) for method in data.values()),
                "missing a prespecified reporting partition",
            )
            for selected in LEARNED:
                delta = data[selected]["in_regime"]["ap"] - data["checklist"]["in_regime"]["ap"]
                contrasts[cell, arm, selected].append(delta)

    if full_study:
        require(len(replication) == design_cells * repeats, "missing preregistered replicates")
    for pair in replication.values():
        require(set(pair) == ARMS, "unpaired study arms")
        clean, observed = pair["error_free"], pair["observed_error"]
        for key in ("prevalence", "shift_prevalence", "missing_previsit"):
            require(clean[key] == observed[key], f"paired seeds diverged for {key}")
        require(
            clean["artifact_failure"] == clean["undecided_items"] == 0, "error-free arm mismatch"
        )
        require(observed["undecided_items"] > 0, "observed-error arm has no uncertainty")

    if smoke_path:
        with smoke_path.open() as stream:
            for line in stream:
                row = json.loads(line)
                pair = replication[row["cell"], row["replicate"]]
                require(pair[row["arm"]] == row, "primary seed failed smoke-run parity")

    largest = 0.0
    for (cell, arm, method), values in contrasts.items():
        current = summary["cells"][f"{cell:02}-{arm}"]["paired_ap_difference"][method]
        require(current["n"] == len(values) == repeats, "wrong paired AP sample count")
        mean = statistics.mean(values)
        require(math.isclose(mean, current["mean"], abs_tol=1e-12), "wrong paired AP mean")
        if len(values) > 1:
            mcse = statistics.stdev(values) / math.sqrt(len(values))
            require(math.isclose(mcse, current["mcse"], abs_tol=1e-12), "wrong paired AP MCSE")
            largest = max(largest, mcse)
    require(
        math.isclose(largest, summary["maximum_paired_ap_mcse"], abs_tol=1e-12),
        "wrong maximum paired AP MCSE",
    )
    if full_study:
        require(
            largest <= settings["maximum_ap_mcse"] or repeats == settings["cap"],
            "primary run stopped before the precision gate or the cap",
        )
    print(f"Verified {len(replication)} paired replications. Largest AP MCSE {largest:.6f}.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=Path("artifacts/research/h5-primary"))
    parser.add_argument(
        "--design", type=Path, default=Path(__file__).with_name("authorization-design.json")
    )
    parser.add_argument("--smoke-reference", type=Path)
    args = parser.parse_args()
    verify(args.results, args.design, args.smoke_reference)


if __name__ == "__main__":
    main()
