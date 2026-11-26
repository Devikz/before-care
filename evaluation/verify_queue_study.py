"""Check staffed dispatch invariants and the retained paired queue metrics."""

import argparse
import json
import math
from dataclasses import asdict
from hashlib import sha256
from itertools import pairwise
from pathlib import Path
from statistics import mean

import simpy
from queue_study import (
    POLICIES,
    Case,
    Queue,
    aalen_johansen,
    schedule_cases,
    working_finish,
)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def control_cases() -> None:
    require(working_finish(4 * 24 + 16, 3) == 7 * 24 + 10, "shift carry crossed the calendar")
    curves = aalen_johansen([6, 6, 12, 18], ["served", "denied", "manual", None])
    expected = {"served": 0.25, "denied": 0.25, "manual": 0.25, "abandoned": 0}
    require(
        {name: values[-1] for name, values in curves.items()} == expected,
        "competing risk tally failed the hand calculation",
    )

    for arm in POLICIES:
        world = simpy.Environment()
        broker = Queue(world, arm, 1)
        samples = (
            Case(0, 0, "routine", 0, 0, 2, 120, 72, True, 200, 2, "served"),
            Case(1, 1, "urgent", 0, 0, 2, 18, 8, True, 100, 3, "served"),
            Case(2, 2, "routine", 0, 0, 1, 120, 72, False, 150, 2, "served"),
            Case(3, 4 * 24 + 17.5, "urgent", 0, 0, 1, 132, 8, True, 100, 1, "served"),
        )
        for case in samples:
            world.process(broker.arrive(case))
        world.run(until=200)
        require(
            broker.states[1].started == 8 and broker.states[0].started == 10,
            "hard urgency bypassed at the start of a staffed day",
        )
        require(
            broker.states[2].outcome == "manual" and broker.states[2].started is None,
            "unreviewable case entered automated dispatch",
        )
        require(
            broker.states[3].outcome == "manual" and broker.states[3].completed == 4 * 24 + 25.5,
            "eligible wait limit did not route the closed-shift case manually",
        )


def verify(directory: Path) -> None:
    found = json.loads((directory / "queue-summary.json").read_bytes())
    raw = (directory / "queue-replicates.jsonl").read_bytes()
    require(sha256(raw).hexdigest() == found["raw_sha256"], "queue audit hash differs")
    rows = [json.loads(line) for line in raw.splitlines()]
    expected = 200 if found["scope"] == "H8 matched queue study" else 2
    require(len(rows) == expected == found["replicates"], "wrong replication count")
    for i in (0, len(rows) - 1):
        cases = schedule_cases(i)
        digest = sha256(json.dumps([asdict(case) for case in cases]).encode()).hexdigest()
        require(digest == rows[i]["workload_sha256"], "case workload is not reproducible")
    for row in rows:
        first = row["policies"][POLICIES[0]]
        for name in POLICIES:
            for stratum, metrics in row["policies"][name].items():
                n = metrics["eligible"]
                require(n == first[stratum]["eligible"], "matched queue cohorts differ")
                require(
                    n == sum(metrics["events"].values()) + metrics["censored"],
                    "a competing event or censored case was counted twice or omitted",
                )
                require(0 <= metrics["missed"] <= n, "deadline denominator drifted")
                curves = list(metrics["curves"].values())
                require(
                    all(
                        all(x <= y + 1e-12 for x, y in pairwise(curve))
                        for curve in curves
                    ),
                    "incidence curves decreased",
                )
                require(
                    max(map(sum, zip(*curves, strict=True))) <= 1 + 1e-12,
                    "incidence probabilities exceeded one",
                )
    baseline = POLICIES[0]
    for arm, estimates in found["deltas_vs_fifo"].items():
        deltas = [
            (row["policies"][arm]["all"]["missed"] - row["policies"][baseline]["all"]["missed"])
            / row["policies"][baseline]["all"]["eligible"]
            for row in rows
        ]
        require(
            math.isclose(mean(deltas), estimates["missed_share"]["mean"], abs_tol=1e-12),
            "paired deadline difference did not reproduce",
        )
    print(f"Verified staffing, four competing outcomes and {len(rows)} matched workloads.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=Path("artifacts/research/queue-primary"))
    args = parser.parse_args()
    control_cases()
    verify(args.results)


if __name__ == "__main__":
    main()
