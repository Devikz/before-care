"""Paired SimPy authorization work-queue experiment with hard clinical priority."""

from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from collections.abc import Generator, Sequence
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from time import perf_counter
from typing import Any, Literal

import numpy as np
import simpy

DESIGN_PATH = Path(__file__).with_name("queue-design.json")
DESIGN = json.loads(DESIGN_PATH.read_bytes())
URGENCY = ("urgent", "expedited", "routine")
POLICIES = ("eligible_fifo", "urgency_deadline", "urgency_deadline_gap")
COMPETING = ("served", "abandoned", "denied", "manual")
HOURS = DESIGN["cumulative_incidence_hours"]
START = 24 * DESIGN["warmup_days"]
ACCRUAL_END = START + 24 * DESIGN["accrual_days"]
HORIZON = ACCRUAL_END + 24 * DESIGN["followup_days"]
DAY = 24


@dataclass(frozen=True)
class Case:
    case_id: int
    arrival: float
    urgency: str
    gap: float
    document_wait: float
    review_hours: float
    deadline: float
    eligible_wait_limit: float
    reviewable: bool
    patience: float
    outcome_lag: float
    predetermined_outcome: Literal["served", "abandoned", "denied"]


@dataclass
class State:
    started: float | None = None
    ready: float | None = None
    completed: float | None = None
    outcome: str | None = None


def schedule_cases(replicate: int) -> tuple[Case, ...]:
    streams = np.random.SeedSequence(
        (DESIGN["seed"], DESIGN["experiment_code"], 0, replicate)
    ).spawn(5)
    arrivals, documentation, staffing, deadlines, clinical = (
        np.random.default_rng(stream) for stream in streams
    )
    urgency_weights = [DESIGN["clinician_urgency_shares"][x] for x in URGENCY]
    moments = []
    for day in range(HORIZON // DAY):
        phase = "weekend" if day % 7 >= 5 else "weekday"
        count = arrivals.poisson(DESIGN["mean_arrivals"][phase])
        moments.extend(day * DAY + np.sort(arrivals.uniform(0, DAY, count)))
    cases = []
    for i, arrival in enumerate(moments):
        urgency = str(clinical.choice(URGENCY, p=urgency_weights))
        gap = float(documentation.beta(2, 4))
        recent = documentation.random() < 0.32
        doc_hours = float(documentation.lognormal(math.log(9 + 18 * gap), 0.75)) if recent else 0.0
        review_hours = float(staffing.lognormal(math.log(0.66), 0.43) + 1.2 * gap)
        review_hours += float(staffing.random() < (0.16 + gap * 0.3)) * 0.8
        target = DESIGN["internal_deadline_hours"][urgency]
        due = arrival + float(deadlines.uniform(*DESIGN["deadline_jitter"]) * target)
        limit = DESIGN["maximum_eligible_wait_hours"][urgency]
        reviewable = documentation.random() >= DESIGN["unreviewable_probability"]
        exogenous = float(clinical.random())
        terminal: Literal["served", "abandoned", "denied"] = (
            "served" if exogenous < 0.87 else "denied" if exogenous < 0.95 else "abandoned"
        )
        cases.append(
            Case(
                i,
                float(arrival),
                urgency,
                gap,
                doc_hours,
                review_hours,
                float(due),
                limit,
                bool(reviewable),
                float(clinical.lognormal(math.log(105), 0.75)),
                float(clinical.lognormal(math.log(35), 0.70)),
                terminal,
            )
        )
    return tuple(cases)


def shift_status(now: float) -> tuple[bool, float]:
    """Return whether reviewers are staffed and when the next boundary occurs."""
    opening, closing = DESIGN["weekday_shift_hours"]
    day = math.floor(now / DAY)
    hour = now - day * DAY
    if day % 7 < 5:
        if opening <= hour < closing:
            return True, day * DAY + closing
        if hour < opening:
            return False, day * DAY + opening
    day += 1
    while day % 7 >= 5:
        day += 1
    return False, day * DAY + opening


def working_finish(start: float, hours: float) -> float:
    now = start
    while hours > 0:
        staffed, boundary = shift_status(now)
        if staffed:
            capacity = boundary - now
            if hours <= capacity:
                return now + hours
            hours -= capacity
        now = boundary
    return now


def order(case: Case, policy: str) -> tuple[float, ...]:
    urgency = URGENCY.index(case.urgency)
    eligible = case.arrival + case.document_wait
    if policy == "eligible_fifo":
        return urgency, eligible, case.case_id
    deadline = case.deadline
    if policy == "urgency_deadline_gap":
        deadline -= DESIGN["gap_priority_hours"] * case.gap
    return urgency, deadline, eligible, case.case_id


class Queue:
    """Only reviewable work joins the staffed dispatch queue."""

    def __init__(self, environment: simpy.Environment, policy: str, staff: int) -> None:
        self.env, self.policy, self.staff = environment, policy, staff
        self.occupied = 0
        self.pending: dict[int, Case] = {}
        self.states: dict[int, State] = {}
        self.signal = self.env.event()
        self.started_counts = Counter[str]()
        self.env.process(self.dispatch())

    def notify(self) -> None:
        if not self.signal.triggered:
            self.signal.succeed()

    def finish(self, state: State, outcome: str) -> None:
        state.completed = self.env.now
        state.outcome = outcome

    def arrive(self, case: Case) -> Generator[Any, Any, None]:
        yield self.env.timeout(case.arrival)
        state = self.states[case.case_id] = State()
        if not case.reviewable:
            self.finish(state, "manual")
            return
        yield self.env.timeout(min(case.patience, case.document_wait))
        if case.patience <= case.document_wait:
            self.finish(state, "abandoned")
            return
        self.pending[case.case_id] = case
        self.notify()
        remaining = case.patience - case.document_wait
        yield self.env.timeout(min(remaining, case.eligible_wait_limit))
        if self.pending.pop(case.case_id, None) is not None:
            impatient = remaining <= case.eligible_wait_limit
            self.finish(state, "abandoned" if impatient else "manual")
            self.notify()

    def dispatch(self) -> Generator[Any, Any, None]:
        while True:
            self.signal = self.env.event()
            staffed, boundary = shift_status(self.env.now)
            if self.pending and self.occupied < self.staff and staffed:
                candidates = tuple(self.pending.values())
                projected = min(candidates, key=lambda item: order(item, self.policy))
                if URGENCY.index(projected.urgency) != min(
                    URGENCY.index(item.urgency) for item in candidates
                ):
                    raise RuntimeError("clinical urgency priority was violated")
                eligible = projected.arrival + projected.document_wait
                if self.env.now > eligible + projected.eligible_wait_limit:
                    raise RuntimeError("review began after the maximum eligible wait")
                self.pending.pop(projected.case_id)
                self.occupied += 1
                self.started_counts[projected.urgency] += 1
                self.states[projected.case_id].started = self.env.now
                self.env.process(self.review(projected))
                continue
            if self.pending and not staffed and self.occupied < self.staff:
                yield self.signal | self.env.timeout(boundary - self.env.now)
            else:
                yield self.signal

    def review(self, case: Case) -> Generator[Any, Any, None]:
        state = self.states[case.case_id]
        ends = working_finish(self.env.now, case.review_hours)
        impatience = case.arrival + case.patience
        yield self.env.timeout(min(ends, impatience) - self.env.now)
        self.occupied -= 1
        self.notify()
        if impatience <= ends:
            self.finish(state, "abandoned")
            return
        state.ready = self.env.now
        settlement = self.env.now + case.outcome_lag
        yield self.env.timeout(min(impatience, settlement) - self.env.now)
        self.finish(state, "abandoned" if impatience <= settlement else case.predetermined_outcome)


def aalen_johansen(
    times: Sequence[float],
    outcomes: Sequence[str | None],
) -> dict[str, list[float]]:
    groups: dict[float, Counter[str | None]] = {}
    for t, outcome in zip(times, outcomes, strict=True):
        groups.setdefault(t, Counter())[outcome] += 1
    increments = sorted(groups.items())
    retained, previous_survival = len(times), 1.0
    incidence = dict.fromkeys(COMPETING, 0.0)
    curves: dict[str, list[float]] = {name: [] for name in COMPETING}
    step = 0
    for hour in HOURS:
        while step < len(increments) and increments[step][0] <= hour:
            count = increments[step][1]
            active = sum(count[event] for event in COMPETING)
            for event in COMPETING:
                incidence[event] += previous_survival * count[event] / retained
            previous_survival *= 1 - active / retained
            retained -= sum(count.values())
            step += 1
        for event in COMPETING:
            curves[event].append(incidence[event])
    return curves


def run_policy(cases: tuple[Case, ...], arm: str) -> dict[str, Any]:
    world = simpy.Environment()
    broker = Queue(world, arm, DESIGN["reviewers"])
    for case in cases:
        world.process(broker.arrive(case))
    world.run(until=HORIZON)
    sampled = [case for case in cases if START <= case.arrival < ACCRUAL_END]
    outcomes = {}
    for stratum in (*URGENCY, "all"):
        members = [case for case in sampled if stratum == "all" or stratum == case.urgency]
        eligible = [case for case in members if case.reviewable]
        times, events, waits, readiness = [], [], [], []
        missed = manual = 0
        for case in eligible:
            state = broker.states[case.case_id]
            horizon = min(HORIZON, case.arrival + DESIGN["followup_days"] * DAY)
            outcome_day = state.completed if state.completed is not None else horizon
            times.append(min(horizon, outcome_day) - case.arrival)
            events.append(state.outcome if outcome_day <= horizon else None)
            wait_stop = state.started if state.started is not None else outcome_day
            waits.append(min(horizon, wait_stop) - case.arrival)
            was_ready = state.ready is not None and state.ready <= horizon
            missed += int(not was_ready or state.ready > case.deadline)
            manual += int(state.outcome == "manual" and outcome_day <= horizon)
            if was_ready:
                readiness.append(state.ready - case.arrival)
        counts = Counter(events)
        outcomes[stratum] = {
            "accrued": len(members),
            "eligible": len(eligible),
            "missed": missed,
            "unreviewable": len(members) - len(eligible),
            "manual": manual,
            "p95_wait_hours": float(np.quantile(waits, 0.95)) if waits else None,
            "p50_ready_hours": float(np.median(readiness)) if readiness else None,
            "events": {event: counts[event] for event in COMPETING},
            "censored": counts[None],
            "curves": aalen_johansen(times, events),
        }
    return outcomes


def intervals(values: Sequence[float]) -> dict[str, Any]:
    array = np.array(values, dtype=float)
    mean = float(array.mean())
    mcse = float(array.std(ddof=1) / np.sqrt(len(values))) if len(values) > 1 else 0.0
    return {"mean": mean, "mcse": mcse, "ci95": [mean - 1.96 * mcse, mean + 1.96 * mcse]}


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    report: dict[str, Any] = {}
    for policy in POLICIES:
        report[policy] = {}
        for stratum in (*URGENCY, "all"):
            records = [row["policies"][policy][stratum] for row in rows]
            numbers = {
                key: sum(record[key] for record in records)
                for key in ("accrued", "eligible", "missed", "unreviewable", "manual", "censored")
            }
            curves = {
                event: np.array([record["curves"][event] for record in records])
                .mean(axis=0)
                .tolist()
                for event in COMPETING
            }
            report[policy][stratum] = {
                **numbers,
                "p95_wait_hours": intervals(
                    [
                        record["p95_wait_hours"]
                        for record in records
                        if record["p95_wait_hours"] is not None
                    ]
                ),
                "p50_ready_hours": intervals(
                    [
                        record["p50_ready_hours"]
                        for record in records
                        if record["p50_ready_hours"] is not None
                    ]
                ),
                "curves": curves,
                "events": {
                    event: sum(record["events"][event] for record in records) for event in COMPETING
                },
            }
    deltas = {}
    for arm in POLICIES[1:]:
        missing, waiting = [], {label: [] for label in URGENCY}
        for row in rows:
            selected, control = row["policies"][arm], row["policies"]["eligible_fifo"]
            missing.append(
                (selected["all"]["missed"] - control["all"]["missed"]) / control["all"]["eligible"]
            )
            for stratum in URGENCY:
                a, b = selected[stratum]["p95_wait_hours"], control[stratum]["p95_wait_hours"]
                if a is not None and b is not None:
                    waiting[stratum].append(a - b)
        deltas[arm] = {
            "missed_share": intervals(missing),
            "p95_wait_hours": {key: intervals(values) for key, values in waiting.items()},
        }
    main = deltas["urgency_deadline_gap"]
    return {
        "policies": report,
        "deltas_vs_fifo": deltas,
        "h8_observed_gate": main["missed_share"]["mean"] < 0
        and all(item["mean"] <= 0 for item in main["p95_wait_hours"].values()),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    raw = args.output / "queue-replicates.jsonl"
    n = 2 if args.smoke else DESIGN["replicates"]
    rows = []
    timer = perf_counter()
    with raw.open("x") as stream:
        for replicate in range(n):
            cases = schedule_cases(replicate)
            workload = sha256(json.dumps([asdict(case) for case in cases]).encode()).hexdigest()
            row = {
                "replicate": replicate,
                "workload_sha256": workload,
                "policies": {policy: run_policy(cases, policy) for policy in POLICIES},
            }
            rows.append(row)
            stream.write(json.dumps(row, separators=(",", ":"), allow_nan=False) + "\n")
    report = {
        "scope": "smoke" if args.smoke else "H8 matched queue study",
        "replicates": n,
        "hours": HOURS,
        "design_sha256": sha256(DESIGN_PATH.read_bytes()).hexdigest(),
        "raw_sha256": sha256(raw.read_bytes()).hexdigest(),
        **summarize(rows),
    }
    (args.output / "queue-summary.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n"
    )
    print(f"Completed {n} matched staffed queue replications in {perf_counter() - timer:.1f}s.")


if __name__ == "__main__":
    main()
