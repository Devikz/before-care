"""Offline-only evidence measurement against the separately authored benchmark."""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import TypeAdapter

from before_care.core.coverage import load_demo_catalogs
from before_care.episodes import Episode
from before_care.evidence import (
    FactCandidate,
    FactValue,
    SourceDocument,
    TextReference,
    text_sha256,
)
from before_care.extraction.retrieval import Window
from before_care.policy_contracts import Requirement, RequirementStatus

VALUE = TypeAdapter[FactValue](FactValue)


@dataclass(frozen=True)
class Gold:
    key: str
    value: FactValue
    source: TextReference


@dataclass(frozen=True)
class Target:
    episode: Episode
    requirement: Requirement
    documents: tuple[SourceDocument, ...]
    gold: tuple[Gold, ...]
    gold_status: RequirementStatus
    family: str


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def load_targets(directory: Path) -> tuple[Target, ...]:
    _, _, policies = load_demo_catalogs()
    rules = {
        (bundle.version, rule.requirement_id): rule
        for bundle in policies
        for rule in bundle.requirements
    }
    by_id = {row["case_id"]: row for row in _read_jsonl(directory / "inputs.jsonl")}
    targets = []
    for label in _read_jsonl(directory / "labels.jsonl"):
        row = by_id[label["case_id"]]
        recorded = datetime.fromisoformat(row["index_time"])
        docs = tuple(
            SourceDocument.model_validate(
                {
                    "synthetic": row["synthetic"],
                    "identity": {key: doc[key] for key in ("document_id", "sha256", "version")},
                    "original_sha256": doc["sha256"],
                    "patient_id": row["patient_id"],
                    "episode_id": row["case_id"],
                    "recorded_at": doc["recorded_at"],
                    "authored_at": doc["recorded_at"],
                    "author_role": doc["author_role"],
                    "original_text": doc["text"],
                }
            )
            for doc in row["documents"]
        )
        case_id = row["case_id"]
        phase = row["procedure_phase"]
        episode = Episode.model_validate(
            {
                "synthetic": row["synthetic"],
                "episode_id": case_id,
                "patient_id": row["patient_id"],
                "index_time": recorded,
                "documents": tuple(doc.identity for doc in docs),
                "request": {
                    "request_id": f"ORDER-{case_id}",
                    "ordered_at": recorded,
                    "intended_date": row["intended_date"],
                    "procedure_phase": phase,
                    "service_id": "PROC-LUMBAR-RFA"
                    if phase.startswith("ablation")
                    else "PROC-LUMBAR-MBB",
                    "site": "hospital_outpatient",
                    "jurisdiction": "US-NY-JK",
                    "laterality": None,
                    "levels": None,
                    "clinician_urgency": "routine",
                },
            }
        )
        gold = tuple(
            Gold(
                item["fact_key"],
                VALUE.validate_python(item["value"]),
                TextReference.model_validate(
                    {
                        "kind": "text",
                        "document": {
                            key: item["source"][key] for key in ("document_id", "sha256", "version")
                        },
                        "char_start": item["source"]["char_start"],
                        "char_end": item["source"]["char_end"],
                        "quote": item["source"]["quote"],
                        "quote_sha256": text_sha256(item["source"]["quote"]),
                    }
                ),
            )
            for item in label["facts"]
        )
        rule = rules[(row["policy_version"], label["requirement_id"])]
        targets.append(
            Target(
                episode, rule, docs, gold, RequirementStatus(label["status"]), row["note_family"]
            )
        )
    return tuple(targets)


def _overlap(first: TextReference, second: TextReference) -> bool:
    return first.document == second.document and max(first.char_start, second.char_start) < min(
        first.char_end, second.char_end
    )


def match_count(
    predicted: Sequence[FactCandidate],
    gold: Sequence[Gold],
    mode: Literal["value", "span"],
) -> int:
    adjacencies = []
    for item in predicted:
        source = item.provenance
        adjacencies.append(
            tuple(
                i
                for i, row in enumerate(gold)
                if item.fact_key == row.key
                and not item.negated
                and item.context.subject_scope == "patient"
                and isinstance(source, TextReference)
                and _overlap(source, row.source)
                and (mode == "span" or item.value == row.value)
            )
        )
    assigned: dict[int, int] = {}

    def assign(candidate: int, tried: set[int]) -> bool:
        for reference in adjacencies[candidate]:
            if reference in tried:
                continue
            tried.add(reference)
            if reference not in assigned or assign(assigned[reference], tried):
                assigned[reference] = candidate
                return True
        return False

    return sum(assign(j, set()) for j in range(len(adjacencies)))


def retrieval_rank(windows: Sequence[Window], source: TextReference) -> int | None:
    return next(
        (
            idx
            for idx, item in enumerate(windows, 1)
            if (
                item.document.identity == source.document
                and item.start <= source.char_start < source.char_end <= item.end
            )
        ),
        None,
    )
