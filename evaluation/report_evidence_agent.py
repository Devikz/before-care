"""Verify complete evidence results and render the measured H4 report."""

import argparse
import json
import math
from hashlib import sha256
from pathlib import Path
from statistics import median
from typing import Any


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def report(source: Path) -> str:
    result = json.loads((source / "evidence-agent-summary.json").read_bytes())
    data = (source / "evidence-agent-rows.jsonl").read_bytes()
    require(result["scope"] == "H4 validation replay", "the full H4 replay is required")
    require(sha256(data).hexdigest() == result["raw_sha256"], "evidence result digest mismatch")
    rows = [json.loads(line) for line in data.splitlines()]
    require(
        len({row["case"] for row in rows}) == len(rows) == result["n"] == 24,
        "missing or duplicate benchmark targets",
    )
    gold = sum(row["gold"] for row in rows)
    require(gold == result["gold_spans"], "gold span count mismatch")
    for arm in ("fixed", "agent"):
        trace = [row[arm] for row in rows]
        require(
            all(
                x["tool_calls"] <= 6
                and x["evidence_windows"] <= 5
                and x["evidence_points"] <= 4000
                and x["latency_ms"] < 60_000
                and x["scope_failures"] == x["acknowledged_facts"] == 0
                for x in trace
            ),
            f"{arm} breached an evidence invariant",
        )
        require(
            sum(x["retrieval_hits"] for x in trace) == result[arm]["retrieved"],
            f"{arm} retrieval denominator mismatch",
        )
        require(
            math.isclose(median(x["latency_ms"] for x in trace), result[arm]["p50_ms"]),
            f"{arm} median mismatch",
        )
    p50 = result["latency_ratio"]
    lo, hi = result["recall_delta_ci95"]
    delta = result["recall_delta"]
    lines = [
        "# Read-only evidence planning",
        "",
        f"The paired H4 experiment scored {len(rows)} synthetic requirements from the "
        f"open validation split. Evidence recall changed by **{100 * delta:+.1f} percentage "
        f"points** with the local planner, 95% paired interval "
        f"[{100 * lo:+.1f}, {100 * hi:+.1f}]. Median wall time was **{p50:,.0f} times** "
        "that of fixed retrieval.",
        "",
        "| Retrieval | Gold spans | Supported exact facts | Cases with supported candidates | "
        "p50 / p95 wall time |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for arm, name in (("fixed", "Fixed BM25"), ("agent", "Phi planning with BM25 tools")):
        value: dict[str, Any] = result[arm]
        lines.append(
            f"| {name} | {value['retrieved']}/{gold} | {value['exact_matches']}/{gold} | "
            f"{value['covered_cases']}/{len(rows)} | {value['p50_ms']:.2f} ms / "
            f"{value['p95_ms']:.2f} ms |"
        )
    agent = result["agent"]
    decision = (
        "H4 met both registered performance thresholds."
        if result["passes_h4"]
        else "H4 missed the combined recall and latency gate. The workbench uses fixed retrieval."
    )
    lines.extend(
        [
            "",
            decision,
            "",
            f"The model returned an admissible plan in {agent['plan_successes']}/{len(rows)} "
            f"cases. The incomplete-plan fallback was observed in {agent['fallback_cases']} "
            "cases. Maximum usage was "
            f"{agent['max_tool_calls']} tool calls, {agent['max_windows']} windows and "
            f"{agent['max_evidence_points']} evidence code points in a requirement. "
            "There were zero source scope violations and zero acknowledged facts across both "
            "arms. Deterministic unit controls covered time and call limits, a separate "
            "episode, a disallowed tool name and fallback. These controls do not estimate the "
            "probability of failures in other settings.",
            "",
            "The Phi-4-mini Q4 planner used one strictly typed, local-only proposal within "
            "a 2,048-token context and a 128-token generation cap. Both arms shared the "
            "template extractor and contextual verifier. The tools work on one versioned "
            "snapshot, return bounded evidence, and expose no case write operations. The "
            "fixed arm ranks its first five scoped windows. The planner sees the first two "
            "and can propose focused scoped lookups before the same five-window limit.",
            "",
            "The short validation records supplied at most two eligible windows per case. "
            "Fixed retrieval reached the recall ceiling on this set. These data cannot "
            "estimate gains on longer records. The samples were previously available for "
            "extractor validation. The final extraction "
            "holdout stayed unopened. The 10,000 case-cluster bootstrap draws describe "
            "the paired recall uncertainty. Running wall time reflects this warmed local "
            "setup on an Apple M4 with 16 GiB memory.",
            "",
            f"Raw results SHA-256 `{result['raw_sha256']}`. "
            f"Study design SHA-256 `{result['design_sha256']}`.",
            "",
            "See the [design](agent-design.json) and [model setup](../docs/model-card.md). "
            "Run `make evidence-study EVIDENCE_STUDY_OUT=<fresh-local-directory>` "
            "with the pinned loopback model started and cloud mode disabled.",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=Path("artifacts/research/h4-primary"))
    parser.add_argument("--report", type=Path, default=Path("evaluation/evidence-agent-report.md"))
    args = parser.parse_args()
    args.report.write_text(report(args.results))


if __name__ == "__main__":
    main()
