"""Load the sealed synthetic ESI cohort and run the frozen facet extractor once."""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from random import Random
from statistics import quantiles
from time import perf_counter
from typing import Any

from before_care.episodes import Episode
from before_care.evidence import FactCandidate, SourceDocument, TextReference
from before_care.extraction.baseline import extract_baseline
from before_care.extraction.benchmark import VALUE, Gold, Target, match_count, retrieval_rank
from before_care.extraction.evaluation import (
    BASELINE_TRACE,
    Score,
    research_assessment,
    status_metrics,
)
from before_care.extraction.retrieval import query_terms, retrieve, scoped_windows
from before_care.policy_contracts import PolicyBundle, RequirementStatus

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "evaluation/esi-split-manifest.json"
POLICY = ROOT / "policy/esi/bc-esi-2026.1.json"
MARKER = ROOT / "artifacts/research/esi-transfer.started.json"
SPLITS = {
    "transfer": "evaluation/heldout/sealed/esi",
    "adaptation": "data/local/esi-adaptation",
    "development": "data/local/esi-development",
}
INDEX = datetime(2026, 11, 14, 15, 0, tzinfo=UTC)


def digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def file_manifest() -> dict[str, Any]:
    manifest = json.loads(MANIFEST.read_bytes())
    if manifest["policy_sha256"] != digest(POLICY):
        raise ValueError("ESI policy differs from the originally sealed version")
    if any(digest(ROOT / source) != value for source, value in manifest["baseline_source"].items()):
        raise ValueError("The frozen facet comparator source changed.")
    return manifest


def load_cases(split: str, manifest: dict[str, Any]) -> tuple[Target, ...]:
    entry = manifest["splits"][split]
    if entry["path"] != SPLITS[split]:
        raise ValueError("ESI dataset directory differs from the prospective seal")
    folder = ROOT / SPLITS[split]
    for name in ("inputs.jsonl", "labels.jsonl"):
        if entry["sha256"][name] != digest(folder / name):
            raise ValueError(f"ESI {split} data failed its sealed checksum")
    inputs = [json.loads(row) for row in (folder / "inputs.jsonl").read_bytes().splitlines()]
    labels = [json.loads(row) for row in (folder / "labels.jsonl").read_bytes().splitlines()]
    policy = PolicyBundle.model_validate_json(POLICY.read_bytes())
    by_case = {row["case"]: row for row in labels}
    if (
        len(inputs) != len(labels)
        or len(by_case) != len(labels)
        or len({row["case"] for row in inputs}) != entry["cases"]
        or len({row["patient"] for row in inputs}) != entry["cases"]
    ):
        raise ValueError("ESI split lost case or patient identities")
    rules = {rule.requirement_id: rule for rule in policy.requirements}
    targets = []
    prefix = f"ESI-{split.upper()}-"
    for row in inputs:
        if (
            row["synthetic"] is not True
            or not row["case"].startswith(prefix)
            or row["patient"] != "SYN-" + row["case"]
            or not row["family"].startswith(prefix)
        ):
            raise ValueError("ESI split identity mismatch")
        source = row["source"]
        rule = rules[row["target"]]
        document = SourceDocument.model_validate(
            {
                "synthetic": True,
                "identity": {key: source[key] for key in ("document_id", "version", "sha256")},
                "original_sha256": source["sha256"],
                "episode_id": row["case"],
                "patient_id": row["patient"],
                "recorded_at": INDEX,
                "authored_at": INDEX,
                "author_role": "clinician",
                "original_text": source["text"],
            }
        )
        episode = Episode.model_validate(
            {
                "synthetic": True,
                "episode_id": row["case"],
                "patient_id": row["patient"],
                "index_time": INDEX,
                "documents": [document.identity],
                "request": {
                    "request_id": "ORDER-" + row["case"],
                    "ordered_at": INDEX,
                    "intended_date": "2026-11-26",
                    "procedure_phase": "other",
                    "service_id": "PROC-LUMBAR-ESI",
                    "site": "hospital_outpatient",
                    "jurisdiction": "US-NY-JK",
                    "laterality": "right",
                    "levels": ["L4-L5"],
                    "clinician_urgency": "routine",
                    "units": 1,
                },
            }
        )
        label = by_case[row["case"]]
        gold = []
        for annotation in label["facts"]:
            start, end = annotation["start"], annotation["end"]
            quote = document.canonical_text[start:end]
            anchor = TextReference(
                kind="text",
                document=document.identity,
                char_start=start,
                char_end=end,
                quote=quote,
                quote_sha256=annotation["quote_sha256"],
            )
            if annotation["key"] not in rule.fact_keys or not anchor.matches(document, episode):
                raise ValueError("A sealed ESI gold span failed source verification")
            gold.append(Gold(annotation["key"], VALUE.validate_python(annotation["value"]), anchor))
        targets.append(
            Target(
                episode,
                rule,
                (document,),
                tuple(gold),
                RequirementStatus(label["status"]),
                row["family"],
            )
        )
    return tuple(targets)


type Result = tuple[RequirementStatus, Sequence[FactCandidate], int, float]


def baseline(target: Target) -> Result:
    began = perf_counter()
    windows = retrieve(
        scoped_windows(target.episode, target.documents, target.requirement),
        query_terms(target.requirement),
    )
    batch = extract_baseline(target.episode, target.requirement, windows)
    _, status, _ = research_assessment(target, batch, BASELINE_TRACE)
    hits = sum(retrieval_rank(windows, row.source) is not None for row in target.gold)
    return status, batch.facts, hits, (perf_counter() - began) * 1000


def score(
    targets: Sequence[Target],
    assess: Callable[[Target], Result],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows, scores = [], []
    for case in targets:
        status, candidates, hits, elapsed = assess(case)
        rows.append(
            {
                "case": case.episode.episode_id,
                "target": case.requirement.requirement_id,
                "gold_status": case.gold_status,
                "predicted_status": status,
                "gold_facts": len(case.gold),
                "suggested_facts": len(candidates),
                "exact_matches": match_count(candidates, case.gold, "value"),
                "span_hits": hits,
                "wall_ms": elapsed,
            }
        )
        scores.append(Score(case.episode.patient_id, case.gold_status, status))
    rng = Random(20261124)
    f1_draws = [
        float(status_metrics(rng.choices(scores, k=len(scores)))["macro_f1"]) for _ in range(10_000)
    ]
    quantile = quantiles(f1_draws, n=40, method="inclusive")
    metrics = status_metrics(scores)
    metric_totals = {
        key: sum(row[key] for row in rows)
        for key in ("gold_facts", "suggested_facts", "exact_matches", "span_hits")
    }
    return rows, {
        "metrics": metrics,
        "metric_totals": metric_totals,
        "macro_f1_ci95": [quantile[0], quantile[-1]],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-development", action="store_true")
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/research/esi-transfer")
    args = parser.parse_args()
    manifest = file_manifest()
    if args.verify_development:
        reopened = load_cases("development", manifest)
        print(
            f"Verified {len(reopened)} development fixtures. The transfer seal stayed closed."
        )
        return
    args.output.mkdir(parents=True, exist_ok=True)
    MARKER.parent.mkdir(parents=True, exist_ok=True)
    with MARKER.open("x") as guard:
        json.dump(
            {"manifest_sha256": digest(MANIFEST), "began": datetime.now(UTC).isoformat()}, guard
        )
    targets = load_cases("transfer", manifest)
    if len(targets) != 30:
        raise ValueError("the registered primary transfer set contains 30 cases")
    rows, result = score(targets, baseline)
    raw = args.output / "transfer-rows.json"
    raw.write_text(json.dumps(rows, indent=2) + "\n")
    result.update(design_sha256=digest(MANIFEST), raw_sha256=digest(raw), sealed_cases=len(targets))
    (args.output / "transfer-summary.json").write_text(json.dumps(result, indent=2) + "\n")
    print(f"Scored the {len(targets)} sealed ESI targets once with the frozen facet comparator.")


if __name__ == "__main__":
    main()
