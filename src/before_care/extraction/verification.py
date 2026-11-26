"""Establish scoped evidence support before a human can acknowledge it."""

import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from hashlib import sha256
from typing import Literal

from before_care.contracts import Site
from before_care.core.predicates import window_start
from before_care.episodes import Episode
from before_care.evidence import (
    AtomicFact,
    BooleanValue,
    DateValue,
    EvidenceAcknowledgement,
    EvidenceVerification,
    ExtractionBatch,
    ExtractionTrace,
    FactCandidate,
    FactContext,
    IntegerValue,
    RangeValue,
    SourceDocument,
    StructuredReference,
    TextReference,
    VerificationVerdict,
)
from before_care.extraction.baseline import (
    DIAGNOSTIC_SCALE_KEY,
    FUTURE,
    evidence_context,
    extract_baseline,
    values_for_text,
)
from before_care.extraction.retrieval import scoped_windows
from before_care.extraction.structured import StructuredSource, extract_structured
from before_care.policy_contracts import Requirement

VERIFIER_VERSION = "CONTEXT-2"
ISO_DATE = re.compile(r"\b[0-9]{4}-[0-9]{2}-[0-9]{2}\b")
UNRELATED = re.compile(
    r"\b(?:different patient|other patient|wrong side|different site|unrelated)\b", re.I
)
UNCERTAIN = re.compile(r"\b(?:possibly|uncertain|roughly|about|maybe|estimated)\b", re.I)
PERFORMED = re.compile(
    r"\b(?:completed|performed|underwent|after|following|prior|earlier|diary)\b", re.I
)
PROCEDURE = re.compile(r"\b(?:medial branch block|diagnostic block|MBB|RFA|ablation)\b", re.I)
BLOCK_ONE = re.compile(r"\b(?:first|initial)\b.{0,55}\b(?:MBB|procedure|block|session)\b", re.I)
BLOCK_TWO = re.compile(
    r"\b(?:second|confirmatory)\b.{0,55}\b(?:MBB|procedure|block|session)\b", re.I
)
CLINICAL_BLOCK = re.compile(r"\b(?:block|MBB)\b", re.I)
RFA = re.compile(r"\b(?:RFA|ablation)\b", re.I)
CERVICAL = re.compile(r"\b(?:cervical|thoracic)\b", re.I)
EXPLICIT_OUTPATIENT = re.compile(r"\bhospital outpatient\b", re.I)
TARGET_LINK = re.compile(r"\b(?:matching|same[- ](?:site|level|target))\b", re.I)
OTHER_SITE = re.compile(r"\b(?:inpatient|office-based|surgery center)\b", re.I)
CLAUSE_BOUNDARY = re.compile(r"(?<=[.!?])\s+|[\r\n]")
EVENT_KEYS = frozenset(
    {
        "relief_bps",
        "ablation_relief_bps",
        "ablation_function_improvement_bps",
        "initial_block_date",
        "first_block_matches_target",
        "diagnostic_session",
        "ablation_session",
        "is_first_diagnostic_block",
        "qualifying_block",
        "duration_consistent",
    }
)
TEXT_ONLY_PROHIBITED = frozenset({"provider_credential_verified"})


def _source_context(text: str, ref: TextReference) -> str:
    left = max(0, ref.char_start - 160)
    right = min(len(text), ref.char_end + 160)
    before = tuple(CLAUSE_BOUNDARY.finditer(text, left, ref.char_start))
    if before:
        left = before[-1].end()
    after = CLAUSE_BOUNDARY.search(text, ref.char_end, right)
    if after:
        right = after.start()
    return text[left:right]


def recheck_legacy_scale_fact(
    fact: AtomicFact, episode: Episode, documents: Sequence[SourceDocument]
) -> AtomicFact:
    """Withdraw older unsupported scale comparisons without changing stored history."""
    candidate = fact.candidate
    ref = candidate.provenance
    if (
        fact.verification.verifier_version != "CONTEXT-1"
        or fact.verification.verdict is not VerificationVerdict.SUPPORTED
        or candidate.fact_key != DIAGNOSTIC_SCALE_KEY
        or candidate.value != BooleanValue(kind="boolean", value=True)
        or not isinstance(ref, TextReference)
    ):
        return fact
    source = next((doc for doc in documents if doc.identity == ref.document), None)
    if source is not None and ref.matches(source, episode) and all(
        any(
            value == candidate.value
            for _, value, _, _ in values_for_text(text, {DIAGNOSTIC_SCALE_KEY})
        )
        for text in (ref.quote, _source_context(source.canonical_text, ref))
    ):
        return fact
    return fact.model_copy(update={
        "verification": fact.verification.model_copy(update={
            "verdict": VerificationVerdict.UNVERIFIED,
            "reason": "legacy_measurement_support_withdrawn",
            "verifier_version": VERIFIER_VERSION,
        }),
        "acknowledgement": None,
    })


def _date_in_source(text: str) -> date | None:
    try:
        found = {date.fromisoformat(item) for item in ISO_DATE.findall(text)}
    except ValueError:
        return None
    return next(iter(found)) if len(found) == 1 else None


def _with_source_context(candidate: FactCandidate, source: FactContext, text: str) -> FactCandidate:
    key = candidate.fact_key
    event_id = None
    event_status = source.event_status
    if key in EVENT_KEYS and PERFORMED.search(text) and PROCEDURE.search(text):
        event_status = "completed"
        if BLOCK_ONE.search(text) and not BLOCK_TWO.search(text):
            event_id = "LINKED-FIRST-MBB"
        if BLOCK_TWO.search(text) and not BLOCK_ONE.search(text):
            event_id = "LINKED-SECOND-MBB"
    context = FactContext(
        subject_scope=source.subject_scope,
        event_status=event_status,
        event_id=event_id,
        laterality=source.laterality,
        levels=source.levels,
        site=Site.HOSPITAL_OUTPATIENT if EXPLICIT_OUTPATIENT.search(text) else None,
    )
    return candidate.model_copy(update={"context": context})


def _event_scope(
    episode: Episode,
    rule: Requirement,
    candidate: FactCandidate,
    text: str,
) -> str | None:
    reported = candidate.context
    if FUTURE.search(text) or reported.event_status in {"planned", "hypothetical"}:
        return "planned_or_hypothetical_event"
    if not PERFORMED.search(text) or not PROCEDURE.search(text):
        return "completion_not_established"
    is_ablation = candidate.fact_key.startswith("ablation_")
    if (is_ablation and not RFA.search(text)) or (
        not is_ablation and not CLINICAL_BLOCK.search(text)
    ):
        return "procedure_not_established"
    if CERVICAL.search(text) or OTHER_SITE.search(text):
        return "site_or_region_mismatch"
    request = episode.request
    if request.laterality is not None and reported.laterality not in (
        request.laterality,
        "bilateral",
    ):
        if reported.laterality is not None:
            return "side_mismatch"
        if not TARGET_LINK.search(text):
            return "side_not_established"
    if (
        request.levels is not None
        and reported.levels is not None
        and not set(request.levels).issubset(reported.levels)
    ):
        return "levels_mismatch"
    if request.levels is not None and reported.levels is None and not TARGET_LINK.search(text):
        return "levels_not_established"
    stamp = _date_in_source(text)
    if candidate.effective_date is not None and candidate.effective_date != stamp:
        return "event_date_not_supported"
    if stamp is not None and stamp > episode.index_time.date():
        return "future_event"
    if rule.lookback:
        anchor = (
            episode.index_time.date()
            if rule.lookback.anchor == "index_date"
            else request.intended_date
        )
        if stamp is None or anchor is None or stamp < window_start(anchor, rule.lookback):
            return "event_window_not_established"
    return None


def _verify_text(
    episode: Episode,
    rule: Requirement,
    candidate: FactCandidate,
    document: SourceDocument,
    ref: TextReference,
) -> tuple[FactCandidate, VerificationVerdict, str]:
    if not ref.matches(document, episode):
        return candidate, VerificationVerdict.UNVERIFIED, "source_integrity"
    if rule.lookback:
        anchor = (
            episode.index_time.date()
            if rule.lookback.anchor == "index_date"
            else episode.request.intended_date
        )
        if anchor is None or document.recorded_at.date() < window_start(anchor, rule.lookback):
            return candidate, VerificationVerdict.UNVERIFIED, "document_outside_window"
    text = _source_context(document.canonical_text, ref)
    context = evidence_context(text)
    if (
        context.subject_scope != "patient"
        or UNRELATED.search(text)
        or candidate.context.subject_scope != "patient"
    ):
        return candidate, VerificationVerdict.UNVERIFIED, "subject_or_episode_mismatch"
    if candidate.fact_key in TEXT_ONLY_PROHIBITED:
        return candidate, VerificationVerdict.UNVERIFIED, "structured_record_required"
    if candidate.fact_key in EVENT_KEYS and candidate.context.event_status in {
        "planned",
        "hypothetical",
    }:
        return candidate, VerificationVerdict.UNVERIFIED, "planned_or_hypothetical_event"
    candidate = _with_source_context(candidate, context, text)
    if candidate.fact_key in EVENT_KEYS:
        failure = _event_scope(episode, rule, candidate, text)
        if failure:
            return candidate, VerificationVerdict.UNVERIFIED, failure
    if candidate.negated:
        return candidate, VerificationVerdict.UNVERIFIED, "affirmative_value_negated"
    if isinstance(candidate.value, DateValue) and candidate.value.value > episode.index_time.date():
        return candidate, VerificationVerdict.UNVERIFIED, "future_event"
    matches = [
        (value, hedged)
        for key, value, negated, hedged in values_for_text(text, {candidate.fact_key})
        if key == candidate.fact_key and not negated
    ]
    if isinstance(candidate.value, DateValue):
        accepted = (
            candidate.fact_key in {"initial_block_date", "pain_onset"}
            and candidate.value.value == _date_in_source(ref.quote)
            and candidate.value.value == _date_in_source(text)
            and bool(re.search(r"\b(?:initial|first|onset|started|since|began)\b", text, re.I))
        )
    else:
        value_in_context = any(value == candidate.value for value, _ in matches)
        value_in_quote = any(
            value == candidate.value and not negated
            for _, value, negated, _ in values_for_text(ref.quote, {candidate.fact_key})
        )
        accepted = value_in_context and value_in_quote
    if not accepted:
        return candidate, VerificationVerdict.UNVERIFIED, "value_unit_or_context_not_supported"
    if not isinstance(candidate.value, RangeValue) and (
        candidate.hedged or UNCERTAIN.search(text) or any(hedged for _, hedged in matches)
    ):
        return candidate, VerificationVerdict.AMBIGUOUS, "uncertain_point_value"
    return candidate, VerificationVerdict.SUPPORTED, "contextual_match"


def verify_batch(
    episode: Episode,
    rule: Requirement,
    batch: ExtractionBatch,
    documents: Sequence[SourceDocument],
    trace: ExtractionTrace,
    now: datetime,
    *,
    structured: Sequence[StructuredSource] = (),
    field_map: Mapping[str, str] | None = None,
    mode: Literal["context", "span", "unchecked"] = "context",
) -> tuple[AtomicFact, ...]:
    if (batch.episode_id, batch.requirement_id) != (episode.episode_id, rule.requirement_id):
        raise ValueError("candidate batch targets another episode or requirement")
    by_identity = {document.identity: document for document in documents}
    acknowledged_sources = tuple(
        candidate
        for resource in structured
        for candidate in extract_structured(episode, rule, resource, field_map or {})
    )
    facts = []
    for candidate in batch.facts:
        ref = candidate.provenance
        verdict, reason = VerificationVerdict.UNVERIFIED, "source_integrity"
        if candidate.fact_key not in rule.fact_keys:
            continue
        if isinstance(ref, StructuredReference):
            if candidate in acknowledged_sources:
                verdict, reason = VerificationVerdict.SUPPORTED, "structured_field_match"
        elif mode == "unchecked":
            verdict, reason = VerificationVerdict.SUPPORTED, "offline_unchecked_comparator"
        elif (source := by_identity.get(ref.document)) is not None:
            if mode == "span" and ref.matches(source, episode):
                verdict, reason = VerificationVerdict.SUPPORTED, "offline_span_comparator"
            if mode == "context":
                candidate, verdict, reason = _verify_text(episode, rule, candidate, source, ref)
        material = f"{episode.episode_id}\n{rule.requirement_id}\n{candidate.model_dump_json()}"
        digest = sha256(material.encode()).hexdigest().upper()[:24]
        facts.append(
            AtomicFact(
                fact_id=f"FACT-{digest}",
                episode_id=episode.episode_id,
                candidate=candidate,
                extraction=trace,
                verification=EvidenceVerification(
                    verdict=verdict,
                    reason=reason,
                    verifier_version=VERIFIER_VERSION,
                    verified_at=now,
                ),
            )
        )
    unique = tuple({fact.fact_id: fact for fact in facts}.values())
    if mode != "context" or not unique:
        return unique
    baseline = extract_baseline(episode, rule, scoped_windows(episode, documents, rule))
    corroborating = list(acknowledged_sources)
    for other in baseline.facts:
        source_ref = other.provenance
        if not isinstance(source_ref, TextReference):
            continue
        source = by_identity[source_ref.document]
        other, verdict, _ = _verify_text(episode, rule, other, source, source_ref)
        if verdict is VerificationVerdict.SUPPORTED:
            corroborating.append(other)
    corroborating.extend(
        fact.candidate
        for fact in unique
        if fact.verification.verdict is VerificationVerdict.SUPPORTED
    )
    return tuple(_flag_conflict(fact, corroborating) for fact in unique)


def _disagrees(first: FactCandidate, second: FactCandidate) -> bool:
    if first.fact_key != second.fact_key or first.value == second.value:
        return False
    if first.fact_key in EVENT_KEYS and first.context.event_id != second.context.event_id:
        return False
    a, b = first.value, second.value
    if isinstance(a, RangeValue) and isinstance(b, RangeValue):
        return a.unit == b.unit and (a.upper < b.lower or b.upper < a.lower)
    if isinstance(a, RangeValue) and isinstance(b, IntegerValue):
        return a.unit == b.unit and not a.lower <= b.value <= a.upper
    if isinstance(a, IntegerValue) and isinstance(b, RangeValue):
        return _disagrees(second, first)
    return type(a) is type(b) and (
        not isinstance(a, IntegerValue) or (isinstance(b, IntegerValue) and a.unit == b.unit)
    )


def _flag_conflict(fact: AtomicFact, alternatives: Sequence[FactCandidate]) -> AtomicFact:
    if fact.verification.verdict is not VerificationVerdict.SUPPORTED or not any(
        _disagrees(fact.candidate, other) for other in alternatives
    ):
        return fact
    verification = fact.verification.model_copy(
        update={
            "verdict": VerificationVerdict.CONTRADICTED,
            "reason": "unsuperseded_conflict",
        }
    )
    return fact.model_copy(update={"verification": verification})


def acknowledge_fact(fact: AtomicFact, actor_id: str, now: datetime) -> AtomicFact:
    if fact.verification.reason in {"offline_unchecked_comparator", "offline_span_comparator"}:
        raise ValueError("experimental comparator evidence cannot be acknowledged")
    return AtomicFact.model_validate(
        {
            **fact.model_dump(mode="python"),
            "acknowledgement": EvidenceAcknowledgement(actor_id=actor_id, acknowledged_at=now),
        }
    )
