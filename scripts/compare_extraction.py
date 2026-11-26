"""Measure retrieval and raw extraction on the unsealed development or validation sets."""

import argparse
import json
import sys
from pathlib import Path
from statistics import median, quantiles
from time import perf_counter
from typing import Any

from before_care.evidence import ExtractionTrace
from before_care.extraction.baseline import extract_baseline
from before_care.extraction.benchmark import load_targets, match_count, retrieval_rank
from before_care.extraction.evaluation import (
    BASELINE_TRACE,
    Score,
    research_assessment,
    status_metrics,
)
from before_care.extraction.local_model import MODELS, PROMPT_VERSION, LocalModel, ModelUnavailable
from before_care.extraction.retrieval import query_terms, retrieve, scoped_windows
from before_care.policy_contracts import RequirementStatus

ROOT = Path(__file__).resolve().parents[1]


def summarize(rows: list[dict[str, Any]], label: str) -> dict[str, float | int | None]:
    gold = sum(row["gold_count"] for row in rows)
    count = sum(row.get(f"{label}_predicted", 0) for row in rows)
    exact = sum(row.get(f"{label}_exact", 0) for row in rows)
    span = sum(row.get(f"{label}_span", 0) for row in rows)
    rejected = sum(row.get(f"{label}_rejected_candidates", 0) for row in rows)
    return {
        "gold": gold,
        "candidate_count": count,
        "candidate_cases": sum(row.get(f"{label}_predicted", 0) > 0 for row in rows),
        "value_matches": exact,
        "value_precision": exact / count if count else None,
        "value_recall": exact / gold if gold else None,
        "value_f1": 2 * exact / (count + gold) if count + gold else None,
        "span_matches": span,
        "span_f1": 2 * span / (count + gold) if count + gold else None,
        "rejected_candidates": rejected,
        "failed_requests": sum(f"{label}_failure" in row for row in rows),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "validation"), required=True)
    parser.add_argument("--model", nargs="?", choices=tuple(MODELS), const="qwen")
    parser.add_argument("--context", type=int, choices=(2048, 4096), default=4096)
    parser.add_argument("--window-count", type=int, choices=(3, 5), default=5)
    parser.add_argument("--unconstrained", action="store_true")
    parser.add_argument("--source-order", action="store_true", help="skip BM25 reranking")
    parser.add_argument("--cold", action="store_true", help="unload after each prediction")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    model = LocalModel(model=args.model, context=args.context) if args.model else None
    if model:
        model.verify_installed()
    results = []
    arms: dict[str, list[Score]] = {"baseline": [], "model": []}
    for target in load_targets(ROOT / "evaluation" / args.split)[: args.limit]:
        episode, rule = target.episode, target.requirement
        source = scoped_windows(episode, target.documents, rule)
        windows = (
            source[: args.window_count]
            if args.source_order
            else retrieve(source, query_terms(rule), k=args.window_count)
        )
        started = perf_counter()
        baseline = extract_baseline(episode, rule, windows)
        pre, post, verdicts = research_assessment(target, baseline, BASELINE_TRACE)
        arms["baseline"].append(Score(episode.patient_id, target.gold_status, post))
        row: dict[str, Any] = {
            "case_id": episode.episode_id,
            "requirement_id": rule.requirement_id,
            "gold_count": len(target.gold),
            "gold_status": target.gold_status.value,
            "baseline_pre_review_status": pre.value,
            "baseline_status": post.value,
            "baseline_verdict_counts": dict(verdicts),
            "retrieval_ranks": [retrieval_rank(windows, gold.source) for gold in target.gold],
            "baseline_predicted": len(baseline.facts),
            "baseline_exact": match_count(baseline.facts, target.gold, "value"),
            "baseline_span": match_count(baseline.facts, target.gold, "span"),
            "baseline_ms": (perf_counter() - started) * 1000,
        }
        if model:
            started = perf_counter()
            model_post = RequirementStatus.NOT_DOCUMENTED
            try:
                result = model.extract(
                    episode,
                    rule,
                    windows,
                    constrain=not args.unconstrained,
                    keep_alive="0" if args.cold else "5m",
                )
                trace = ExtractionTrace(
                    extractor_id="OFFLINE-LOCAL-MODEL",
                    extractor_version="OLLAMA-04016",
                    prompt_version=PROMPT_VERSION,
                    model_sha256=model.pin.weights_sha256,
                )
                model_pre, model_post, model_verdicts = research_assessment(
                    target, result.batch, trace
                )
                row.update(
                    {
                        "model_pre_review_status": model_pre.value,
                        "model_status": model_post.value,
                        "model_verdict_counts": dict(model_verdicts),
                        "model_predicted": len(result.batch.facts),
                        "model_exact": match_count(result.batch.facts, target.gold, "value"),
                        "model_span": match_count(result.batch.facts, target.gold, "span"),
                        "model_rejected_candidates": result.invalid_candidates,
                        "model_load_ms": result.load_ms,
                        "model_memory": model.memory_bytes(),
                        "model_prompt_tokens": result.prompt_tokens,
                        "model_output_tokens": result.output_tokens,
                        "model_ms": result.latency_ms,
                        "model_warm": result.load_ms < 500,
                    }
                )
            except ModelUnavailable as failure:
                row.update(
                    {"model_failure": str(failure), "model_ms": (perf_counter() - started) * 1000}
                )
            arms["model"].append(Score(episode.patient_id, target.gold_status, model_post))
        results.append(row)
        if model and len(results) % 6 == 0:
            print(f"Measured {len(results)} {args.split} targets", file=sys.stderr, flush=True)
    durations = [float(row["model_ms"]) for row in results if "model_ms" in row]
    ranks = [rank for row in results for rank in row["retrieval_ranks"]]
    report = {
        "split": args.split,
        "model": model.pin.tag if model else None,
        "manifest_sha256": model.pin.manifest_sha256 if model else None,
        "prompt_version": PROMPT_VERSION if model else None,
        "context": args.context,
        "window_count": args.window_count,
        "constrained": not args.unconstrained,
        "ranked": not args.source_order,
        "cases": len(results),
        "rows": results,
        "requirement_metrics": {arm: status_metrics(rows) for arm, rows in arms.items() if rows},
        "baseline_summary": summarize(results, "baseline"),
        "model_summary": summarize(results, "model") if model else None,
        "retrieval_recall": {
            str(k): sum(rank is not None and rank <= k for rank in ranks) / len(ranks)
            if ranks
            else None
            for k in (1, 3, 5)
            if k <= args.window_count
        },
        "retrieval_mrr": sum(1.0 / rank for rank in ranks if rank is not None) / len(ranks)
        if ranks
        else None,
        "model_ms_p50": median(durations) if durations else None,
        "model_ms_p95": quantiles(durations, n=20, method="inclusive")[-1]
        if len(durations) > 1
        else None,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(results)} measurement rows to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
