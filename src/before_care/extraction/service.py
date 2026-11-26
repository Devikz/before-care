"""Keep candidate generation separate from review, decisions, and persistence."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from before_care.episodes import Episode
from before_care.evidence import AtomicFact, ExtractionBatch, SourceDocument, VerificationVerdict
from before_care.extraction.baseline import extract_baseline
from before_care.extraction.local_model import LocalModel, ModelUnavailable
from before_care.extraction.retrieval import query_terms, retrieve, scoped_windows
from before_care.extraction.structured import StructuredSource
from before_care.extraction.verification import acknowledge_fact, verify_batch
from before_care.policy_contracts import Requirement


@dataclass(frozen=True)
class CandidateRun:
    batch: ExtractionBatch
    mode: Literal["template", "local_model"]
    fallback_reason: Literal["unavailable", "empty"] | None = None


def extract_candidates(
    episode: Episode,
    requirement: Requirement,
    documents: Sequence[SourceDocument],
    *,
    model: LocalModel | None = None,
) -> CandidateRun:
    windows = retrieve(scoped_windows(episode, documents, requirement), query_terms(requirement))
    if model is None:
        return CandidateRun(extract_baseline(episode, requirement, windows), "template")
    try:
        model.verify_installed()
        result = model.extract(episode, requirement, windows)
    except ModelUnavailable:
        return CandidateRun(
            extract_baseline(episode, requirement, windows), "template", "unavailable"
        )
    if not result.batch.facts:
        return CandidateRun(extract_baseline(episode, requirement, windows), "template", "empty")
    return CandidateRun(result.batch, "local_model")


def review_current_evidence(
    episode: Episode,
    requirement: Requirement,
    fact: AtomicFact,
    documents: Sequence[SourceDocument],
    *,
    actor_id: str,
    at: datetime,
    structured: Sequence[StructuredSource] = (),
    field_map: Mapping[str, str] | None = None,
) -> AtomicFact:
    """Acknowledgement binds to the evidence presented from the current snapshot."""
    if (
        fact.episode_id != episode.episode_id
        or fact.verification.verdict is not VerificationVerdict.SUPPORTED
    ):
        raise ValueError("cannot review unsupported evidence or evidence from another episode")
    if at < fact.verification.verified_at:
        raise ValueError("acknowledgement precedes the presented verification")
    batch = ExtractionBatch(
        episode_id=episode.episode_id,
        requirement_id=requirement.requirement_id,
        facts=(fact.candidate,),
    )
    checked = verify_batch(
        episode,
        requirement,
        batch,
        documents,
        fact.extraction,
        at,
        structured=structured,
        field_map=field_map,
    )
    if len(checked) != 1 or checked[0].fact_id != fact.fact_id:
        raise ValueError("evidence identity changed since it was presented for review")
    if fact.verification.reason in {"offline_unchecked_comparator", "offline_span_comparator"}:
        raise ValueError("experimental evidence is outside the human review path")
    return acknowledge_fact(checked[0], actor_id, at)
