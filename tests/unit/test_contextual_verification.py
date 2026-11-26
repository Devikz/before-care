from datetime import timedelta
from itertools import product
from pathlib import Path

import pytest
from pydantic import ValidationError

from before_care.evidence import (
    BooleanValue,
    ExtractionBatch,
    ExtractionTrace,
    FactCandidate,
    FactContext,
    IntegerValue,
    RangeValue,
    SourceDocument,
    VerificationVerdict,
    text_sha256,
)
from before_care.extraction.baseline import extract_baseline
from before_care.extraction.benchmark import load_targets
from before_care.extraction.retrieval import scoped_windows
from before_care.extraction.verification import (
    acknowledge_fact,
    recheck_legacy_scale_fact,
    verify_batch,
)

ROOT = Path(__file__).resolve().parents[2]
TRACE = ExtractionTrace(
    extractor_id="UNIT-TEST",
    extractor_version="V01",
    prompt_version=None,
    model_sha256=None,
)


def review(text, quote, *, value=9000, unit="basis_points", future=False):
    target = next(
        t
        for t in load_targets(ROOT / "evaluation/development")
        if t.requirement.requirement_id == "FCT-10"
    )
    now = target.episode.index_time
    doc = SourceDocument.model_validate(
        {
            "synthetic": True,
            "identity": {
                "document_id": "DOC-CONTEXTUAL",
                "version": 1,
                "sha256": text_sha256(text),
            },
            "original_sha256": text_sha256(text),
            "patient_id": target.episode.patient_id,
            "episode_id": target.episode.episode_id,
            "recorded_at": now + timedelta(days=1 if future else -1),
            "authored_at": now - timedelta(days=2),
            "author_role": "clinician",
            "original_text": text,
        }
    )
    request = target.episode.request.model_copy(
        update={"laterality": "right", "levels": ("L4-L5",)}
    )
    case = target.episode.model_copy(update={"documents": (doc.identity,), "request": request})
    start = text.index(quote)
    candidate = FactCandidate.model_validate(
        {
            "fact_key": "relief_bps",
            "value": value
            if isinstance(value, RangeValue)
            else IntegerValue(
                kind="integer",
                value=value,
                unit=unit,
            ),
            "effective_date": None,
            "negated": False,
            "hedged": isinstance(value, RangeValue),
            "context": FactContext(subject_scope="patient", event_status="completed"),
            "provenance": {
                "kind": "text",
                "document": doc.identity,
                "char_start": start,
                "char_end": start + len(quote),
                "quote": quote,
                "quote_sha256": text_sha256(quote),
            },
        }
    )
    packet = ExtractionBatch(
        episode_id=case.episode_id,
        requirement_id=target.requirement.requirement_id,
        facts=(candidate,),
    )
    return case, target.requirement, doc, packet


@pytest.mark.parametrize(
    ("text", "quote", "affirmed"),
    (
        (
            "Reviewers found no record of the same rating instrument.",
            "same rating instrument",
            False,
        ),
        ("The two entries did not use the same NRS instrument.", "same NRS instrument", False),
        ("The intake and recovery records both use NRS.", "both use NRS", True),
        ("No forms were lost; the two visits used the same instrument.", "same instrument", True),
    ),
)
def test_scale_comparison_requires_affirmative_evidence(text, quote, affirmed):
    episode, _, document, packet = review(text, quote)
    rule = next(
        target.requirement
        for target in load_targets(ROOT / "evaluation/development")
        if target.requirement.requirement_id == "FCT-06"
    )
    batch = packet.model_copy(update={
        "requirement_id": rule.requirement_id,
        "facts": (packet.facts[0].model_copy(update={
            "fact_key": "same_diagnostic_pain_scale",
            "value": BooleanValue(kind="boolean", value=True),
        }),),
    })
    generated = extract_baseline(episode, rule, scoped_windows(episode, (document,), rule))
    detected = any(fact.fact_key == "same_diagnostic_pain_scale" for fact in generated.facts)
    assert detected is affirmed
    (verified,) = verify_batch(episode, rule, batch, (document,), TRACE, episode.index_time)
    assert (verified.verification.verdict == VerificationVerdict.SUPPORTED) is affirmed
    old = acknowledge_fact(verified.model_copy(update={
        "verification": verified.verification.model_copy(update={
            "verdict": VerificationVerdict.SUPPORTED,
            "reason": "contextual_match",
            "verifier_version": "CONTEXT-1",
        }),
    }), "SYN-REVIEWER", episode.index_time)
    checked = recheck_legacy_scale_fact(old, episode, (document,))
    if affirmed:
        assert checked == old
    else:
        assert checked.verification.verdict == VerificationVerdict.UNVERIFIED
        assert checked.acknowledgement is None and checked.fact_id == old.fact_id
        assert old.acknowledgement is not None


@pytest.mark.parametrize(
    ("source", "reason"),
    (
        (
            "Father completed the first diagnostic block at right L4-L5 with 90% relief.",
            "subject_or_episode_mismatch",
        ),
        (
            "Right L4-L5 diagnostic block planned next month with a goal of 90% relief.",
            "planned_or_hypothetical_event",
        ),
        ("The first completed diagnostic block at left L4-L5 brought 90% relief.", "side_mismatch"),
        (
            "The first completed diagnostic block at right L2-L3 brought 90% relief.",
            "levels_mismatch",
        ),
        (
            "The first completed cervical diagnostic block at right L4-L5 brought 90% relief.",
            "site_or_region_mismatch",
        ),
        (
            "The first completed right L4-L5 diagnostic block did not give 90% relief.",
            "value_unit_or_context_not_supported",
        ),
        (
            "The first completed right L4-L5 diagnostic block brought about 90% relief.",
            "uncertain_point_value",
        ),
    ),
)
def test_exact_text_is_insufficient_for_context(source, reason):
    episode, rule, doc, batch = review(source, "90% relief")
    (fact,) = verify_batch(episode, rule, batch, (doc,), TRACE, episode.index_time)
    assert fact.verification.reason == reason
    assert fact.verification.verdict is not VerificationVerdict.SUPPORTED
    with pytest.raises(ValueError, match="only supported"):
        acknowledge_fact(fact, "HUMAN-REVIEWER", episode.index_time)
    (span,) = verify_batch(episode, rule, batch, (doc,), TRACE, episode.index_time, mode="span")
    assert span.verification.verdict is VerificationVerdict.SUPPORTED
    with pytest.raises(ValueError, match="experimental"):
        acknowledge_fact(span, "HUMAN-REVIEWER", episode.index_time)


def test_range_retained_and_human_review_is_explicit():
    text = "The first completed right L4-L5 diagnostic block brought 70% to 80% relief."
    value = RangeValue(kind="range", lower=7000, upper=8000, unit="basis_points")
    episode, rule, doc, batch = review(text, "70% to 80% relief", value=value)
    (fact,) = verify_batch(episode, rule, batch, (doc,), TRACE, episode.index_time)
    assert fact.candidate.value == value
    assert fact.candidate.context.event_id == "LINKED-FIRST-MBB"
    assert fact.acknowledgement is None
    accepted = acknowledge_fact(fact, "HUMAN-REVIEWER", episode.index_time)
    assert accepted.acknowledgement.actor_id == "HUMAN-REVIEWER"


def test_unrelated_exact_quote_and_future_document_do_not_supply_evidence():
    text = (
        "The first completed right L4-L5 diagnostic block brought 90% relief and 30% therapy use."
    )
    episode, rule, doc, batch = review(text, "30% therapy use")
    (fact,) = verify_batch(episode, rule, batch, (doc,), TRACE, episode.index_time)
    assert fact.verification.reason == "value_unit_or_context_not_supported"
    episode, rule, doc, batch = review(text, "90% relief", future=True)
    assert not scoped_windows(episode, (doc,), rule)
    (fact,) = verify_batch(episode, rule, batch, (doc,), TRACE, episode.index_time)
    assert fact.verification.reason == "source_integrity"


def test_unsuperseded_conflict_keeps_both_sources_from_promoting_one_value():
    text = (
        "Completed first diagnostic block at right L4-L5 gave 90% relief. "
        "The completed first diagnostic block at right L4-L5 gave 55% relief."
    )
    episode, rule, doc, batch = review(text, "90% relief")
    (fact,) = verify_batch(episode, rule, batch, (doc,), TRACE, episode.index_time)
    assert fact.verification.verdict is VerificationVerdict.CONTRADICTED
    assert fact.verification.reason == "unsuperseded_conflict"


CHALLENGES = (
    ("wrong_subject", "Father completed a right L4-L5 diagnostic block with {n}% relief."),
    ("planned", "Right L4-L5 diagnostic block planned next month with {n}% relief as the goal."),
    ("wrong_side", "A completed left L4-L5 diagnostic block gave {n}% relief."),
    ("wrong_level", "A completed right L1-L2 diagnostic block gave {n}% relief."),
    ("negated", "At the completed right L4-L5 diagnostic block the patient denies {n}% relief."),
    ("wrong_number", "A completed right L4-L5 diagnostic block gave {n}% relief."),
    ("uncertain", "A completed right L4-L5 diagnostic block gave about {n}% relief."),
    ("wrong_procedure", "The completed right L4-L5 RFA gave {n}% relief."),
    ("outside_region", "A completed right cervical diagnostic block gave {n}% relief."),
    ("future_document", "A completed right L4-L5 diagnostic block gave {n}% relief."),
)


@pytest.mark.parametrize(
    ("fixture", "percent"), tuple(product(CHALLENGES, (80, 81, 83, 87, 91, 94)))
)
def test_context_challenges_do_not_promote_exact_spans(fixture, percent):
    family, template = fixture
    episode, rule, doc, batch = review(
        template.format(n=percent),
        f"{percent}% relief",
        value=percent * 100 + (100 if family == "wrong_number" else 0),
        future=family == "future_document",
    )
    (fact,) = verify_batch(episode, rule, batch, (doc,), TRACE, episode.index_time)
    assert fact.verification.verdict is not VerificationVerdict.SUPPORTED
    with pytest.raises(ValidationError):
        acknowledge_fact(fact, "HUMAN-REVIEWER", episode.index_time)


@pytest.mark.parametrize("percent", (80, 81, 83, 87, 91, 94))
def test_offset_check_removes_false_support_given_wrong_valid_length_offset(percent):
    text = f"A completed right L4-L5 diagnostic block gave {percent}% relief."
    episode, rule, doc, batch = review(text, f"{percent}% relief", value=percent * 100)
    fact = batch.facts[0]
    ref = fact.provenance
    assert ref.kind == "text"
    shifted = ref.model_copy(
        update={"char_start": ref.char_start - 1, "char_end": ref.char_end - 1}
    )
    altered = batch.model_copy(update={"facts": (fact.model_copy(update={"provenance": shifted}),)})
    (unchecked,) = verify_batch(
        episode, rule, altered, (doc,), TRACE, episode.index_time, mode="unchecked"
    )
    (span,) = verify_batch(episode, rule, altered, (doc,), TRACE, episode.index_time, mode="span")
    assert unchecked.verification.verdict is VerificationVerdict.SUPPORTED
    assert span.verification.verdict is VerificationVerdict.UNVERIFIED


def test_review_rechecks_current_source_identity():
    from before_care.extraction.service import review_current_evidence

    text = "The completed first right L4-L5 diagnostic block gave 90% relief."
    episode, rule, doc, batch = review(text, "90% relief")
    (fact,) = verify_batch(episode, rule, batch, (doc,), TRACE, episode.index_time)
    accepted = review_current_evidence(
        episode,
        rule,
        fact,
        (doc,),
        actor_id="HUMAN-REVIEWER",
        at=episode.index_time,
    )
    assert accepted.acknowledgement.actor_id == "HUMAN-REVIEWER"
    assert accepted.fact_id == fact.fact_id
    without_source = episode.model_copy(update={"documents": ()})
    with pytest.raises(ValueError):
        review_current_evidence(
            without_source,
            rule,
            fact,
            (doc,),
            actor_id="HUMAN-REVIEWER",
            at=episode.index_time,
        )


def test_context_ablation_measures_false_met_and_coverage_at_the_relief_threshold():
    from before_care.extraction.benchmark import Target
    from before_care.extraction.evaluation import research_assessment
    from before_care.policy_contracts import FactCompare, RequirementStatus

    false_met = {"span": 0, "context": 0}
    decided = {"span": 0, "context": 0}
    negative_cases = list(product(CHALLENGES, (80, 81, 83, 87, 91, 94)))
    positive_template = "A completed right L4-L5 diagnostic block gave {n}% relief."
    samples = negative_cases + [(("positive", positive_template), n) for n in range(80, 90)]
    for (family, template), percent in samples:
        episode, rule, doc, batch = review(
            template.format(n=percent),
            f"{percent}% relief",
            value=percent * 100 + (100 if family == "wrong_number" else 0),
            future=family == "future_document",
        )
        isolated = rule.model_copy(
            update={
                "fact_keys": ("relief_bps",),
                "predicate": FactCompare(
                    op="compare",
                    fact_key="relief_bps",
                    comparator="gte",
                    target=IntegerValue(kind="integer", value=8000, unit="basis_points"),
                ),
            }
        )
        gold = RequirementStatus.MET if family == "positive" else RequirementStatus.NOT_DOCUMENTED
        target = Target(episode, isolated, (doc,), (), gold, family)
        for mode in ("span", "context"):
            _, prediction, _ = research_assessment(target, batch, TRACE, mode)
            promotion = prediction is RequirementStatus.MET
            false_met[mode] += promotion and gold is not RequirementStatus.MET
            decided[mode] += prediction in (RequirementStatus.MET, RequirementStatus.NOT_MET)
    assert false_met == {"span": 54, "context": 0}
    assert decided == {"span": 64, "context": 10}
