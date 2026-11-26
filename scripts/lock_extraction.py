"""Rank the two unsealed validation results and freeze the final extraction harness."""

import argparse
import json
from hashlib import sha256
from pathlib import Path
from typing import Any

from before_care.extraction.local_model import MODELS, PROMPT_VERSION
from before_care.extraction.verification import VERIFIER_VERSION

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "evaluation/extraction-lock.json"
REPORT_PATHS = {"qwen": "validation-qwen35-context.json", "phi": "validation-phi4-context.json"}


def digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def parse_report(path: Path, name: str, n: int) -> dict[str, Any]:
    report: dict[str, Any] = json.loads(path.read_bytes())
    expected = (
        "validation",
        MODELS[name].tag,
        MODELS[name].manifest_sha256,
        PROMPT_VERSION,
        4096,
        5,
        True,
        True,
        n,
    )
    keys = (
        "split",
        "model",
        "manifest_sha256",
        "prompt_version",
        "context",
        "window_count",
        "constrained",
        "ranked",
        "cases",
    )
    if tuple(report.get(key) for key in keys) != expected or len(report["rows"]) != n:
        raise ValueError("candidate result differs from the registered validation design")
    return report


def ranking(report: dict[str, Any]) -> tuple[int, float, float, float, int]:
    metrics = report["requirement_metrics"]["model"]
    false_met = metrics["false_met"]["count"]
    coverage = metrics["decisive_coverage"]
    macro_f1 = metrics["macro_f1"]
    latency_p95 = report["model_ms_p95"]
    memory = max(
        (row["model_memory"][0] for row in report["rows"] if row.get("model_memory")),
        default=2**63 - 1,
    )
    return false_met, -coverage, -macro_f1, latency_p95, memory


def make_lock(results: Path) -> dict[str, object]:
    protocol = ROOT / "evaluation/split-manifest.json"
    manifest = json.loads(protocol.read_bytes())
    inputs = ROOT / "evaluation/validation/inputs.jsonl"
    validation = manifest["splits"]["validation"]
    if digest(inputs) != validation["sha256"]["inputs.jsonl"]:
        raise ValueError("validation input differs from the sealed protocol")
    examples = {
        (case["case_id"], key)
        for raw in inputs.read_text().splitlines()
        for case in [json.loads(raw)]
        for key in case["target_requirements"]
    }
    reports = {
        name: parse_report(results / file, name, validation["label_count"])
        for name, file in REPORT_PATHS.items()
    }
    baseline = None
    for report in reports.values():
        if {(row["case_id"], row["requirement_id"]) for row in report["rows"]} != examples:
            raise ValueError("candidate results do not cover the registered validation targets")
        comparator = report["requirement_metrics"]["baseline"]
        if baseline is not None and baseline != comparator:
            raise ValueError("candidate comparisons used different rules baseline results")
        baseline = comparator
    assert baseline is not None
    baseline_false_met = baseline["false_met"]["count"]
    scores = {name: ranking(item) for name, item in reports.items()}
    eligible = tuple(name for name, score in scores.items() if score[0] <= baseline_false_met)
    # Freeze the best candidate for research even if all checkpoints failed the product gate.
    candidate = min(eligible or tuple(scores), key=lambda name: (scores[name], name))
    extractor = ROOT / "src/before_care/extraction"
    locked_files = [
        *extractor.glob("*.py"),
        *sorted((ROOT / "policy/bundles").glob("*.json")),
        ROOT / "src/before_care/core/predicates.py",
        ROOT / "src/before_care/core/coverage.py",
        ROOT / "src/before_care/evidence.py",
        ROOT / "src/before_care/episodes.py",
        ROOT / "src/before_care/contracts.py",
        ROOT / "src/before_care/finance_contracts.py",
        ROOT / "policy/facet-authorization-scope.json",
        ROOT / "policy/benefit-variants.json",
        ROOT / "src/before_care/policy_contracts.py",
        ROOT / "scripts/run_locked_extraction.py",
        ROOT / "scripts/compare_extraction.py",
        ROOT / "scripts/lock_extraction.py",
        ROOT / "uv.lock",
    ]
    return {
        "schema_version": 1,
        "protocol": digest(protocol),
        "candidate": candidate,
        "candidate_order": sorted(scores, key=lambda name: (scores[name], name)),
        "validation_eligible": eligible,
        "validation_baseline_false_met": baseline_false_met,
        "model_manifest_sha256": MODELS[candidate].manifest_sha256,
        "prompt_version": PROMPT_VERSION,
        "verifier_version": VERIFIER_VERSION,
        "runtime": "Ollama 0.40.16",
        "context": 4096,
        "windows": 5,
        "output_tokens": 320,
        "validation_results_sha256": {
            name: digest(results / p) for name, p in REPORT_PATHS.items()
        },
        "validation_metrics": {
            name: {
                "false_met": score[0],
                "coverage": -score[1],
                "macro_f1": -score[2],
                "p95_ms": score[3],
                "max_reported_model_bytes": score[4],
            }
            for name, score in scores.items()
        },
        "code_sha256": {str(path.relative_to(ROOT)): digest(path) for path in sorted(locked_files)},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    args = parser.parse_args()
    lock = make_lock(args.results)
    with LOCK.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(lock, indent=2, sort_keys=True) + "\n")
    print(f"Frozen {lock['candidate']} for the one-shot final run (SHA-256 {digest(LOCK)}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
