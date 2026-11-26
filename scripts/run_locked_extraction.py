"""Run the sealed extraction benchmark once after checking the committed candidate lock."""

import argparse
import json
import sys
from hashlib import sha256
from pathlib import Path
from statistics import median, quantiles
from typing import Any, Literal

from before_care.evidence import ExtractionBatch, ExtractionTrace
from before_care.extraction.baseline import extract_baseline
from before_care.extraction.benchmark import Target, load_targets, match_count, retrieval_rank
from before_care.extraction.direct_research import compare_direct
from before_care.extraction.evaluation import (
    BASELINE_TRACE,
    DECISIVE,
    Score,
    clustered_rate_interval,
    paired_f1_interval,
    research_assessment,
    status_metrics,
)
from before_care.extraction.local_model import MODELS, PROMPT_VERSION, LocalModel, ModelUnavailable
from before_care.extraction.retrieval import query_terms, retrieve, scoped_windows
from before_care.extraction.verification import VERIFIER_VERSION
from before_care.policy_contracts import RequirementStatus

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "evaluation/extraction-lock.json"
SPLITS = ROOT / "evaluation/split-manifest.json"
SEALED = ROOT / "evaluation/heldout/sealed"
OUTPUT = ROOT / "artifacts/extraction/locked-final.json"
MODE_NAMES = ("baseline", "context", "span", "unchecked", "direct")


def digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def load_lock() -> dict[str, Any]:
    lock: dict[str, Any] = json.loads(LOCK.read_bytes())
    if lock["protocol"] != digest(SPLITS):
        raise ValueError("split manifest differs from the registered lock")
    if lock["prompt_version"] != PROMPT_VERSION or lock["verifier_version"] != VERIFIER_VERSION:
        raise ValueError("prompt or verifier differs from the release candidate lock")
    if MODELS[lock["candidate"]].manifest_sha256 != lock["model_manifest_sha256"]:
        raise ValueError("model pin differs from the candidate lock")
    for name, checksum in lock["code_sha256"].items():
        if digest(ROOT / name) != checksum:
            raise ValueError(f"locked evaluation code differs: {name}")
    return lock


def compare(target: Target, model: LocalModel, k: int) -> dict[str, Any]:
    episode, rule = target.episode, target.requirement
    windows = retrieve(scoped_windows(episode, target.documents, rule), query_terms(rule), k=k)
    baseline = extract_baseline(episode, rule, windows)
    result: dict[str, Any] = {
        "episode_id": episode.episode_id,
        "family": target.family,
        "patient": episode.patient_id,
        "requirement_id": rule.requirement_id,
        "gold_status": target.gold_status.value,
        "gold_facts": len(target.gold),
        "retrieval_ranks": [retrieval_rank(windows, gold.source) for gold in target.gold],
        "baseline": summarize_batch(target, baseline, BASELINE_TRACE, "context"),
    }
    trace = ExtractionTrace(
        extractor_id="OFFLINE-LOCAL-MODEL",
        extractor_version="OLLAMA-04016",
        prompt_version=PROMPT_VERSION,
        model_sha256=model.pin.weights_sha256,
    )
    try:
        observed = model.extract(episode, rule, windows)
        model_batch = observed.batch
        result["model_latency_ms"] = observed.latency_ms
        result["model_load_ms"] = observed.load_ms
        result["model_resident_bytes"] = model.memory_bytes()
        result["model_rejected_candidates"] = observed.invalid_candidates
    except ModelUnavailable as error:
        result["model_failure"] = str(error)
        model_batch = ExtractionBatch(
            episode_id=episode.episode_id,
            requirement_id=rule.requirement_id,
            abstain_reason="unavailable",
        )
    for mode in ("context", "span", "unchecked"):
        result[mode] = summarize_batch(target, model_batch, trace, mode)
    try:
        direct, latency = compare_direct(model, target, windows)
        result["direct"] = {"prediction": direct.value, "latency_ms": latency}
    except ModelUnavailable as error:
        result["direct"] = {
            "prediction": RequirementStatus.NOT_DOCUMENTED.value,
            "failure": str(error),
        }
    return result


def summarize_batch(
    target: Target,
    batch: ExtractionBatch,
    trace: ExtractionTrace,
    mode: Literal["context", "span", "unchecked"],
) -> dict[str, object]:
    if mode not in ("context", "span", "unchecked"):
        raise ValueError("unsupported verification mode")
    pre, post, verdicts = research_assessment(target, batch, trace, mode)
    return {
        "prediction": post.value,
        "pre_review": pre.value,
        "verdicts": dict(verdicts),
        "raw_count": len(batch.facts),
        "exact_count": match_count(batch.facts, target.gold, "value"),
        "span_count": match_count(batch.facts, target.gold, "span"),
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    arms = {
        mode: [
            Score(
                row["patient"],
                RequirementStatus(row["gold_status"]),
                RequirementStatus(row[mode]["prediction"]),
            )
            for row in rows
        ]
        for mode in MODE_NAMES
    }
    metrics = {mode: status_metrics(scores) for mode, scores in arms.items()}
    families = [row["family"] for row in rows]
    family_groups = {
        mode: [
            Score(family, score.gold, score.predicted)
            for family, score in zip(families, scores, strict=True)
        ]
        for mode, scores in arms.items()
    }
    differences = {
        comparator: paired_f1_interval(arms["context"], arms[comparator])
        for comparator in ("baseline", "span", "unchecked", "direct")
    }
    gold = sum(row["gold_facts"] for row in rows)
    evidence = {}
    for mode in ("baseline", "context"):
        count = sum(row[mode]["raw_count"] for row in rows)
        exact = sum(row[mode]["exact_count"] for row in rows)
        span = sum(row[mode]["span_count"] for row in rows)
        evidence[mode] = {
            "gold": gold,
            "raw_count": count,
            "exact_matches": exact,
            "span_matches": span,
            "exact_precision": exact / count if count else None,
            "exact_recall": exact / gold if gold else None,
            "exact_f1": 2 * exact / (count + gold) if count + gold else None,
            "span_precision": span / count if count else None,
            "span_recall": span / gold if gold else None,
            "span_f1": 2 * span / (count + gold) if count + gold else None,
            "exact_f1_uncertainty": clustered_rate_interval(
                [
                    (
                        row["patient"],
                        2 * row[mode]["exact_count"],
                        row[mode]["raw_count"] + row["gold_facts"],
                    )
                    for row in rows
                ]
            ),
            "span_f1_uncertainty": clustered_rate_interval(
                [
                    (
                        row["patient"],
                        2 * row[mode]["span_count"],
                        row[mode]["raw_count"] + row["gold_facts"],
                    )
                    for row in rows
                ]
            ),
        }
    bounds = {}
    for mode, scores in arms.items():
        met = RequirementStatus.MET
        bounds[mode] = {
            "false_met_among_gold_nonmet": clustered_rate_interval(
                [
                    (
                        r.patient,
                        int(r.gold is not met and r.predicted is met),
                        int(r.gold is not met),
                    )
                    for r in scores
                ]
            ),
            "false_met_among_predicted_met": clustered_rate_interval(
                [
                    (
                        r.patient,
                        int(r.gold is not met and r.predicted is met),
                        int(r.predicted is met),
                    )
                    for r in scores
                ]
            ),
            "decisive_coverage": clustered_rate_interval(
                [(r.patient, int(r.predicted in DECISIVE), 1) for r in scores]
            ),
        }
    ranks = [rank for row in rows for rank in row["retrieval_ranks"]]
    times = [row["model_latency_ms"] for row in rows if "model_latency_ms" in row]
    return {
        "requirement_metrics": metrics,
        "metric_uncertainty": bounds,
        "paired_macro_f1_delta": differences,
        "family_cluster_sensitivity": paired_f1_interval(
            family_groups["context"],
            family_groups["baseline"],
        ),
        "raw_evidence_metrics": evidence,
        "model_failures": sum("model_failure" in row for row in rows),
        "model_latency_ms_p50": median(times) if times else None,
        "model_latency_ms_p95": quantiles(times, n=20, method="inclusive")[-1]
        if len(times) > 1
        else None,
        "retrieval_recall": {
            str(k): sum(r is not None and r <= k for r in ranks) / len(ranks) if ranks else None
            for k in (1, 3, 5)
        },
        "retrieval_mrr": sum(1 / r for r in ranks if r is not None) / len(ranks) if ranks else None,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-locked-final", action="store_true", required=True)
    parser.parse_args()
    lock = load_lock()
    model = LocalModel(model=lock["candidate"], context=lock["context"])
    model.verify_installed()
    if model._request("/api/version").get("version") != lock["runtime"].removeprefix("Ollama "):
        raise ValueError("local runtime differs from the locked version")
    manifest = json.loads(SPLITS.read_bytes())["splits"]["final_test"]
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    started = OUTPUT.with_suffix(".started.json")
    with started.open("x", encoding="utf-8") as handle:
        json.dump({"lock_sha256": digest(LOCK), "case_count": manifest["case_count"]}, handle)
    for name, checksum in manifest["sha256"].items():
        if digest(SEALED / name) != checksum:
            raise ValueError("sealed benchmark digest mismatch")
    targets = load_targets(SEALED)
    if len(targets) != manifest["label_count"]:
        raise ValueError("sealed target count mismatch")
    rows = []
    ledger = OUTPUT.with_suffix(".rows.jsonl")
    with ledger.open("x", encoding="utf-8") as handle:
        for target in targets:
            row = compare(target, model, lock["windows"])
            rows.append(row)
            handle.write(json.dumps(row) + "\n")
            handle.flush()
            if len(rows) % 5 == 0:
                print(f"Scored {len(rows)} sealed targets", file=sys.stderr, flush=True)
    report = {
        "lock_sha256": digest(LOCK),
        "targets": len(rows),
        "summary": summarize(rows),
        "rows": rows,
    }
    with OUTPUT.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(report, indent=2) + "\n")
    print(f"Wrote the locked report for {len(rows)} targets to {OUTPUT}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
