"""Restricted synthetic research scoring and paired patient-level uncertainty."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from random import Random
from typing import Literal

from before_care.core.predicates import Evidence, assess_requirement
from before_care.evidence import (
    AtomicFact,
    EvidenceAcknowledgement,
    ExtractionBatch,
    ExtractionTrace,
    VerificationVerdict,
)
from before_care.extraction.benchmark import Target
from before_care.extraction.verification import verify_batch
from before_care.policy_contracts import RequirementStatus

STATUSES = tuple(RequirementStatus)
DECISIVE = {RequirementStatus.MET, RequirementStatus.NOT_MET}
BASELINE_TRACE = ExtractionTrace(
    extractor_id="RULES-BASELINE",
    extractor_version="BASELINE-1",
    prompt_version=None,
    model_sha256=None,
)


@dataclass(frozen=True)
class Score:
    patient: str
    gold: RequirementStatus
    predicted: RequirementStatus


def _offline_review(fact: AtomicFact) -> AtomicFact:
    if fact.verification.verdict is not VerificationVerdict.SUPPORTED:
        return fact
    return fact.model_copy(
        update={
            "acknowledgement": EvidenceAcknowledgement(
                actor_id="OFFLINE-READINESS-SIM",
                acknowledged_at=fact.verification.verified_at,
            ),
        }
    )


def research_assessment(
    target: Target,
    batch: ExtractionBatch,
    trace: ExtractionTrace,
    mode: Literal["context", "span", "unchecked"] = "context",
) -> tuple[RequirementStatus, RequirementStatus, Counter[str]]:
    verified = verify_batch(
        target.episode,
        target.requirement,
        batch,
        target.documents,
        trace,
        target.episode.index_time,
        mode=mode,
    )
    pre = assess_requirement(target.requirement, Evidence(target.episode, verified)).finding.status
    reviewed = tuple(_offline_review(fact) for fact in verified)
    post = assess_requirement(target.requirement, Evidence(target.episode, reviewed)).finding.status
    return pre, post, Counter(fact.verification.verdict.value for fact in verified)


def _f1_matrix(matrix: Counter[tuple[RequirementStatus, RequirementStatus]]) -> float:
    values = []
    for status in STATUSES:
        tp = matrix[status, status]
        denominator = sum(matrix[source, status] + matrix[status, source] for source in STATUSES)
        values.append(2 * tp / denominator if denominator else 0)
    return sum(values) / len(values)


def status_metrics(rows: Sequence[Score]) -> dict[str, object]:
    matrix = Counter((row.gold, row.predicted) for row in rows)
    not_gold = sum(row.gold is not RequirementStatus.MET for row in rows)
    predicted = sum(row.predicted is RequirementStatus.MET for row in rows)
    true_met = len(rows) - not_gold
    incorrect = sum(
        row.gold is not RequirementStatus.MET and row.predicted is RequirementStatus.MET
        for row in rows
    )
    decisive = sum(row.predicted in DECISIVE for row in rows)
    correct_decisive = sum(row.predicted in DECISIVE and row.predicted == row.gold for row in rows)
    return {
        "n": len(rows),
        "macro_f1": _f1_matrix(matrix),
        "confusion": {a.value: {b.value: matrix[a, b] for b in STATUSES} for a in STATUSES},
        "false_met": {
            "count": incorrect,
            "gold_nonmet_denominator": not_gold,
            "predicted_met_denominator": predicted,
            "among_gold_nonmet": incorrect / not_gold if not_gold else None,
            "among_predicted_met": incorrect / predicted if predicted else None,
        },
        "met_recall": (predicted - incorrect) / true_met if true_met else None,
        "decisive_coverage": decisive / len(rows) if rows else None,
        "decisive_accuracy": correct_decisive / decisive if decisive else None,
    }


def paired_f1_interval(
    first: Sequence[Score],
    second: Sequence[Score],
    *,
    n_boot: int = 10000,
) -> dict[str, object]:
    if not first or n_boot < 20 or len(first) != len(second):
        raise ValueError("paired bootstrap requires aligned scores and at least 20 replicates")
    clusters: dict[
        str,
        tuple[
            Counter[tuple[RequirementStatus, RequirementStatus]],
            Counter[tuple[RequirementStatus, RequirementStatus]],
        ],
    ] = {}
    for a, b in zip(first, second, strict=True):
        if (a.patient, a.gold) != (b.patient, b.gold):
            raise ValueError("paired scores do not share a patient and gold outcome")
        ca, cb = clusters.setdefault(a.patient, (Counter(), Counter()))
        ca[a.gold, a.predicted] += 1
        cb[b.gold, b.predicted] += 1
    seed = Random(20261124)
    pairs = tuple(clusters.values())
    bootstrap = []
    for _ in range(n_boot):
        a_matrix: Counter[tuple[RequirementStatus, RequirementStatus]] = Counter()
        b_matrix: Counter[tuple[RequirementStatus, RequirementStatus]] = Counter()
        for ca, cb in seed.choices(pairs, k=len(pairs)):
            a_matrix.update(ca)
            b_matrix.update(cb)
        bootstrap.append(_f1_matrix(a_matrix) - _f1_matrix(b_matrix))
    bootstrap.sort()
    pos = n_boot - 1
    estimates = (_f1_matrix(Counter((r.gold, r.predicted) for r in arm)) for arm in (first, second))
    estimate_a, estimate_b = estimates
    return {
        "difference": estimate_a - estimate_b,
        "percentile_ci_95": [bootstrap[round(pos * 0.025)], bootstrap[round(pos * 0.975)]],
        "seed": 20261124,
        "clusters": len(pairs),
        "resamples": n_boot,
    }


def clustered_rate_interval(
    pairs: Sequence[tuple[str, int, int]],
    *,
    n_boot: int = 10000,
) -> dict[str, object]:
    """Bootstrap whole patients and keep undefined-denominator draws visible."""
    grouped: dict[str, tuple[int, int]] = {}
    for patient, numerator, denominator in pairs:
        if not 0 <= numerator <= denominator:
            raise ValueError("invalid rate count pair")
        previous, total = grouped.get(patient, (0, 0))
        grouped[patient] = previous + numerator, total + denominator
    groups = tuple(grouped.values())
    draw = Random(20261124)
    valid = []
    for _ in range(n_boot if groups else 0):
        sampled = draw.choices(groups, k=len(groups))
        total = sum(d for _, d in sampled)
        if total:
            valid.append(sum(n for n, _ in sampled) / total)
    valid.sort()
    index = len(valid) - 1
    n, d = sum(n for n, _ in groups), sum(d for _, d in groups)
    return {
        "numerator": n,
        "denominator": d,
        "estimate": n / d if d else None,
        "percentile_ci_95": [valid[round(index * 0.025)], valid[round(index * 0.975)]]
        if valid
        else None,
        "clusters": len(groups),
        "resamples": n_boot if groups else 0,
        "undefined_resamples": n_boot - len(valid) if groups else 0,
    }
