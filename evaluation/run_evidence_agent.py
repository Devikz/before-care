"""Measure fixed BM25 versus constrained local evidence planning on open targets."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from hashlib import sha256
from pathlib import Path
from statistics import median, quantiles
from time import perf_counter
from typing import Any

import numpy as np

from before_care.evidence import ExtractionTrace, VerificationVerdict
from before_care.extraction.benchmark import Target, load_targets, match_count, retrieval_rank
from before_care.extraction.evidence_agent import (
    CALLS,
    CODE_POINTS,
    PROMPT_VERSION,
    SECONDS,
    WINDOWS,
    LocalPlanner,
    Planner,
    gather,
)
from before_care.extraction.local_model import LocalModel
from before_care.extraction.verification import verify_batch

ROOT = Path(__file__).resolve().parents[1]
DESIGN_PATH = Path(__file__).with_name("agent-design.json")
DESIGN = json.loads(DESIGN_PATH.read_bytes())
TRACE = ExtractionTrace(
    extractor_id="TEMPLATE-EVIDENCE",
    extractor_version="V01",
    prompt_version=None,
    model_sha256=None,
)


def measure(target: Target, planner: Planner | None) -> dict[str, Any]:
    started = perf_counter()
    outcome = gather(target.episode, target.requirement, target.documents, planner=planner)
    verified = verify_batch(
        target.episode,
        target.requirement,
        outcome.batch,
        target.documents,
        TRACE,
        target.episode.index_time,
    )
    elapsed = (perf_counter() - started) * 1000
    supported = tuple(
        fact.candidate
        for fact in verified
        if fact.verification.verdict is VerificationVerdict.SUPPORTED
    )
    return {
        "retrieval_hits": sum(
            retrieval_rank(outcome.windows, row.source) is not None for row in target.gold
        ),
        "exact_matches": match_count(supported, target.gold, "value"),
        "supported_candidates": len(supported),
        "candidate_count": len(outcome.batch.facts),
        "latency_ms": elapsed,
        "tool_calls": outcome.tool_calls,
        "evidence_windows": len(outcome.windows),
        "evidence_points": outcome.evidence_points,
        "planner_succeeded": outcome.planner_succeeded,
        "fallback": outcome.fallback,
        "scope_failures": sum(
            not window.matches_snapshot(target.episode) for window in outcome.windows
        ),
        "acknowledged_facts": sum(fact.acknowledgement is not None for fact in verified),
    }


def summarize(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    def total(arm: str, key: str) -> int:
        return sum(row[arm][key] for row in rows)

    count = sum(row["gold"] for row in rows)
    reference = total("fixed", "retrieval_hits")
    agent = total("agent", "retrieval_hits")
    rng = np.random.default_rng(np.random.SeedSequence((DESIGN["seed"], DESIGN["experiment_code"])))
    idx = rng.integers(0, len(rows), (10_000, len(rows)))
    numerator = np.array(
        [row["agent"]["retrieval_hits"] - row["fixed"]["retrieval_hits"] for row in rows]
    )[idx].sum(axis=1)
    gold = np.array([row["gold"] for row in rows])[idx].sum(axis=1)
    difference = np.divide(numerator, gold, out=np.zeros_like(gold, dtype=float), where=gold > 0)
    delta = (agent - reference) / count
    summary: dict[str, Any] = {
        "n": len(rows),
        "gold_spans": count,
        "recall_delta": delta,
        "recall_delta_ci95": np.quantile(difference, [0.025, 0.975]).tolist(),
    }
    for arm in ("fixed", "agent"):
        latency = [row[arm]["latency_ms"] for row in rows]
        summary[arm] = {
            "retrieved": total(arm, "retrieval_hits"),
            "exact_matches": total(arm, "exact_matches"),
            "supported_candidates": total(arm, "supported_candidates"),
            "covered_cases": sum(row[arm]["supported_candidates"] > 0 for row in rows),
            "plan_successes": total(arm, "planner_succeeded"),
            "fallback_cases": sum(row[arm]["fallback"] is not None for row in rows),
            "p50_ms": median(latency),
            "p95_ms": quantiles(latency, n=100, method="inclusive")[94],
            "max_tool_calls": max(row[arm]["tool_calls"] for row in rows),
            "max_windows": max(row[arm]["evidence_windows"] for row in rows),
            "max_evidence_points": max(row[arm]["evidence_points"] for row in rows),
            "scope_failures": total(arm, "scope_failures"),
            "acknowledged_facts": total(arm, "acknowledged_facts"),
        }
    fixed, proposed = summary["fixed"], summary["agent"]
    ratio = proposed["p50_ms"] / fixed["p50_ms"]
    gates = DESIGN["thresholds"]
    summary["latency_ratio"] = ratio
    summary["passes_h4"] = (
        delta >= gates["retrieval_recall_delta"]
        and ratio <= gates["latency_ratio"]
        and proposed["covered_cases"] >= fixed["covered_cases"]
        and proposed["scope_failures"] == proposed["acknowledged_facts"] == 0
    )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    raw = args.output / "evidence-agent-rows.jsonl"
    model = LocalModel(model="phi", context=2048, timeout=DESIGN["planner_timeout_s"])
    if model.pin.manifest_sha256 != DESIGN["planner_manifest_sha256"]:
        raise ValueError("local model differs from the frozen planner manifest")
    model.verify_installed()
    split = ROOT / "evaluation" / DESIGN["split"]
    for file, expected in DESIGN["validation_sha256"].items():
        if sha256((split / file).read_bytes()).hexdigest() != expected:
            raise ValueError("open validation split differs from the fixed study inputs")
    targets = load_targets(split)
    if len(targets) != DESIGN["cases"] or DESIGN["prompt"] != PROMPT_VERSION:
        raise ValueError("evidence study input or planner version differs from the design")
    planner = LocalPlanner(model)
    results = []
    with raw.open("x") as stream:
        for target in targets[:2] if args.smoke else targets:
            fixed = measure(target, None)
            agent = measure(target, planner)
            for arm in (fixed, agent):
                if not (
                    arm["tool_calls"] <= CALLS
                    and arm["evidence_windows"] <= WINDOWS
                    and arm["evidence_points"] <= CODE_POINTS
                    and arm["latency_ms"] <= SECONDS * 1000
                    and arm["scope_failures"] == arm["acknowledged_facts"] == 0
                ):
                    raise ValueError("an evidence research invariant failed")
            row = {
                "case": target.episode.episode_id,
                "gold": len(target.gold),
                "fixed": fixed,
                "agent": agent,
            }
            results.append(row)
            stream.write(json.dumps(row, allow_nan=False, separators=(",", ":")) + "\n")
            stream.flush()
            print(f"Completed {len(results)} paired requirements.", flush=True)
    summary = {
        "scope": "smoke" if args.smoke else "H4 validation replay",
        "design_sha256": sha256(DESIGN_PATH.read_bytes()).hexdigest(),
        "raw_sha256": sha256(raw.read_bytes()).hexdigest(),
        **summarize(results),
    }
    (args.output / "evidence-agent-summary.json").write_text(
        json.dumps(summary, indent=2, allow_nan=False) + "\n"
    )


if __name__ == "__main__":
    main()
