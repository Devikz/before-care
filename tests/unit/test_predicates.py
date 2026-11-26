import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pytest

from before_care.core.coverage import load_demo_catalogs
from before_care.core.predicates import (
    Evidence,
    RequirementAssessment,
    assess_requirement,
    evaluate_readiness,
)
from before_care.episodes import Episode
from before_care.evidence import AtomicFact, text_sha256
from before_care.policy_contracts import PolicyBundle, RequirementStatus

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Fact:
    key: str
    value: dict[str, object]
    day: str = "2026-04-01"
    event_id: str | None = None
    event: Literal["observed", "completed", "planned"] = "observed"
    side: str | None = None
    reviewed: bool = True
    negated: bool = False
    hedged: bool = False


def boolean(key: str, value: bool, **context: object) -> Fact:
    return Fact(key, {"kind": "boolean", "value": value}, **context)


def number(key: str, value: int, unit: str, **context: object) -> Fact:
    return Fact(key, {"kind": "integer", "value": value, "unit": unit}, **context)


def observed_date(key: str, day: str, **context: object) -> Fact:
    return Fact(key, {"kind": "date", "value": day}, day=day, **context)


@pytest.fixture
def fixture() -> tuple[Episode, PolicyBundle]:
    source = ROOT / "tests/fixtures/contracts/golden.json"
    raw = json.loads(source.read_text())["Episode"]
    raw["index_time"] = "2026-04-18T15:00:00Z"
    _, _, (_, policy) = load_demo_catalogs()
    return Episode.model_validate(raw), policy


def attach(episode: Episode, *specs: Fact) -> tuple[Episode, tuple[AtomicFact, ...]]:
    raw_episode = episode.model_dump(mode="json")
    facts = []
    for index, spec in enumerate(specs, 1):
        source = f"Synthetic fixture {spec.key}: {spec.value}"
        digest = text_sha256(source)
        identity = {"document_id": f"DOC-PRED-{index}", "version": 1, "sha256": digest}
        raw_episode["documents"].append(identity)
        facts.append(AtomicFact.model_validate({
            "fact_id": f"FACT-PRED-{index}",
            "episode_id": episode.episode_id,
            "candidate": {
                "fact_key": spec.key, "value": spec.value, "effective_date": spec.day,
                "provenance": {
                    "kind": "text", "document": identity, "char_start": 0, "char_end": len(source),
                    "quote": source, "quote_sha256": digest,
                },
                "context": {
                    "subject_scope": "patient", "event_status": spec.event,
                    "event_id": spec.event_id, "laterality": spec.side,
                },
                "negated": spec.negated, "hedged": spec.hedged,
            },
            "extraction": {
                "extractor_id": "FIXTURE", "extractor_version": "FIXTURE-1",
                "prompt_version": None, "model_sha256": None,
            },
            "verification": {
                "verdict": "supported", "reason": "synthetic_fixture",
                "verifier_version": "FIXTURE-1", "verified_at": "2026-04-18T13:00:00Z",
            },
            "acknowledgement": {
                "actor_id": "REVIEWER-1", "acknowledged_at": "2026-04-18T14:00:00Z",
            } if spec.reviewed else None,
        }))
    return Episode.model_validate(raw_episode), tuple(facts)


def assess(
    fixture: tuple[Episode, PolicyBundle], key: str, *specs: Fact
) -> RequirementAssessment:
    episode, policy = fixture
    episode, facts = attach(episode, *specs)
    rule = next(item for item in policy.requirements if item.requirement_id == key)
    return assess_requirement(rule, Evidence(episode, facts))


def first_block(*relief: Fact) -> list[Fact]:
    context = {"event_id": "MBB-FIRST", "event": "completed", "side": "right"}
    return [
        boolean("first_block_record_complete", True),
        boolean("diagnostic_session", True, **context),
        boolean("is_first_diagnostic_block", True, **context),
        boolean("first_block_matches_target", True, **context),
        boolean("duration_consistent", True, **context),
        boolean("same_diagnostic_pain_scale", True, **context),
        *relief,
    ]


@pytest.mark.parametrize(("value", "expected"), [
    ({"kind": "integer", "value": 8000, "unit": "basis_points"}, "met"),
    ({"kind": "integer", "value": 7990, "unit": "basis_points"}, "not_met"),
    ({"kind": "range", "lower": 7000, "upper": 8000, "unit": "basis_points"}, "ambiguous"),
])
def test_first_block_relief_boundary(
    fixture: tuple[Episode, PolicyBundle], value: dict[str, object], expected: str,
) -> None:
    measured = Fact("relief_bps", value, event_id="MBB-FIRST", event="completed", side="right")
    result = assess(fixture, "FCT-10", *first_block(measured))
    assert result.finding.status is RequirementStatus(expected)


@pytest.mark.parametrize(("extra", "expected"), [
    ({"reviewed": False}, "not_documented_unverified"),
    ({"negated": True}, "not_documented_unverified"),
    ({"side": "left"}, "not_documented_unverified"),
    ({"event": "planned"}, "not_documented_unverified"),
    ({"day": "2026-04-19"}, "not_documented_unverified"),
])
def test_unreviewed_nonasserted_wrong_target_or_future_evidence_cannot_establish_met(
    fixture: tuple[Episode, PolicyBundle], extra: dict[str, object], expected: str,
) -> None:
    context: dict[str, object] = {"event_id": "MBB-FIRST", "event": "completed", "side": "right"}
    context.update(extra)
    measured = number("relief_bps", 8000, "basis_points", **context)
    result = assess(fixture, "FCT-10", *first_block(measured))
    assert result.finding.status is RequirementStatus(expected)


def test_missing_and_conflicting_first_block_evidence(
    fixture: tuple[Episode, PolicyBundle],
) -> None:
    absent = assess(fixture, "FCT-10", *first_block())
    assert absent.finding.status is RequirementStatus.NOT_DOCUMENTED
    detail = {"event_id": "MBB-FIRST", "event": "completed", "side": "right"}
    result = assess(
        fixture, "FCT-10",
        *first_block(number("relief_bps", 8100, "basis_points", **detail),
                     number("relief_bps", 9000, "basis_points", **detail)),
    )
    assert result.finding.status is RequirementStatus.CONFLICTING
    assert result.manual_review


@pytest.mark.parametrize(("first", "exception", "expected"), [
    ("2026-04-09", False, "not_met"),
    ("2026-04-08", False, "met"),
    ("2026-04-09", True, "ambiguous"),
])
def test_confirmatory_interval_handles_13_and_14_days(
    fixture: tuple[Episode, PolicyBundle], first: str, exception: bool, expected: str,
) -> None:
    result = assess(
        fixture, "FCT-11", observed_date("initial_block_date", first, event="completed"),
        boolean("short_interval_exception", exception),
    )
    assert result.finding.status is RequirementStatus(expected)
    assert result.manual_review is exception


@pytest.mark.parametrize(
    ("levels", "expected"), [(0, "not_met"), (1, "met"), (2, "met"), (3, "not_met")]
)
def test_region_level_boundaries(
    fixture: tuple[Episode, PolicyBundle], levels: int, expected: str,
) -> None:
    result = assess(
        fixture, "FCT-08", number("regions_count", 1, "units"),
        number("lumbar_levels_count", levels, "levels"),
    )
    assert result.finding.status is RequirementStatus(expected)


def test_rolling_calendar_boundary_and_distinct_session_day(
    fixture: tuple[Episode, PolicyBundle],
) -> None:
    history = [
        boolean("diagnostic_history_complete", True),
        *(boolean("diagnostic_session", True, event_id=f"EVT-PRED-{index}", day=day,
                  event="completed")
          for index, day in enumerate(
              ("2025-04-21", "2025-04-22", "2025-04-22", "2025-05-01", "2025-06-06"), 1)),
    ]
    assert assess(fixture, "FCT-12", *history).finding.status is RequirementStatus.MET
    fourth = boolean(
        "diagnostic_session", True, event_id="EVT-PRED-9", day="2026-04-01", event="completed",
    )
    assert assess(fixture, "FCT-12", *history, fourth).finding.status is RequirementStatus.NOT_MET
    partial = assess(fixture, "FCT-12", *history[1:])
    assert partial.finding.status is RequirementStatus.NOT_DOCUMENTED


def test_equivalent_symptom_representations_distinguish_false_and_unknown(
    fixture: tuple[Episode, PolicyBundle],
) -> None:
    result = assess(fixture, "FCT-02", number("pain_duration", 2, "calendar_months"))
    assert result.finding.status is RequirementStatus.NOT_MET
    missing = assess(fixture, "FCT-02")
    assert missing.finding.status is RequirementStatus.NOT_DOCUMENTED
    conflicting = assess(
        fixture, "FCT-02", number("pain_duration", 2, "calendar_months"),
        observed_date("pain_onset", "2025-12-01"),
    )
    assert conflicting.finding.status is RequirementStatus.CONFLICTING


def test_readiness_requires_reviewed_requirements_and_manual_escalation(
    fixture: tuple[Episode, PolicyBundle],
) -> None:
    episode, policy = fixture
    raw = episode.model_dump(mode="json")
    raw["request"]["procedure_phase"] = "diagnostic_initial"
    episode = Episode.model_validate(raw)
    specs = [
        boolean("moderate_axial_lumbar_pain", True),
        boolean("functional_deficit_documented", True),
        number("pain_duration", 6, "calendar_months"),
        boolean("conservative_care_failed", True),
        boolean("no_untreated_radiculopathy", True),
        boolean("no_neurogenic_claudication", True),
        boolean("alternative_cause_absent", True),
        boolean("baseline_pain_measure_documented", True),
        boolean("diagnostic_measure_comparison_required", False),
        boolean("disability_baseline_required", False),
        Fact("guidance_modality", {"kind": "text", "value": "ct"}),
        number("regions_count", 1, "units"),
        number("lumbar_levels_count", 1, "levels"),
        boolean("diagnostic_intent", True),
        boolean("ablation_pathway_considered", True),
        boolean("diagnostic_history_complete", True),
        boolean("provider_credential_verified", True),
        boolean("case_exception_present", False),
    ]
    ready_episode, facts = attach(episode, *specs)
    ready = evaluate_readiness(ready_episode, policy, facts)
    assert ready.route == "ready" and ready.met_count == ready.applicable_count == 12
    assert ready.score_basis_points == 10_000
    incomplete = [fact for fact in facts if fact.candidate.fact_key != "pain_duration"]
    gap = evaluate_readiness(ready_episode, policy, incomplete)
    assert gap.route == "evidence_review" and gap.met_count == 11
    assert gap.score_basis_points == 9167
    exception_episode, exception_facts = attach(
        episode, *specs[:-1], boolean("case_exception_present", True)
    )
    assert evaluate_readiness(exception_episode, policy, exception_facts).route == "manual_review"
    stale = ready_episode.model_copy(update={"documents": ()})
    assert evaluate_readiness(stale, policy, facts).route == "manual_review"


def test_wrong_episode_cannot_supply_evidence(fixture: tuple[Episode, PolicyBundle]) -> None:
    episode, policy = fixture
    episode, (evidence,) = attach(episode, boolean("provider_credential_verified", True))
    target = next(rule for rule in policy.requirements if rule.requirement_id == "FCT-17")
    misplaced = evidence.model_copy(update={"episode_id": "CASE-OTHER"})
    finding = assess_requirement(target, Evidence(episode, [misplaced])).finding
    assert finding.status is RequirementStatus.NOT_DOCUMENTED
    assert not finding.fact_ids


def qualifying_block(identifier: str, day: str, *, completed: bool = True) -> list[Fact]:
    context = {
        "event_id": identifier, "event": "completed" if completed else "planned",
        "day": day, "side": "right",
    }
    return [
        boolean("diagnostic_session", True, **context),
        boolean("first_block_matches_target", True, **context),
        number("relief_bps", 8000, "basis_points", **context),
        boolean("duration_consistent", True, **context),
        boolean("same_diagnostic_pain_scale", True, **context),
        boolean("qualifying_block", True, **context),
    ]


def test_initial_ablation_requires_two_distinct_completed_records(
    fixture: tuple[Episode, PolicyBundle],
) -> None:
    complete = boolean("diagnostic_history_complete", True)
    first = qualifying_block("MBB-ONE", "2026-03-21")
    second = qualifying_block("MBB-TWO", "2026-04-08")
    qualifying = assess(fixture, "FCT-13", complete, *first, *second)
    assert qualifying.finding.status is RequirementStatus.MET
    duplicate = qualifying_block("MBB-TWO", "2026-03-21")
    planned = qualifying_block("MBB-TWO", "2026-04-08", completed=False)
    for excluded in (duplicate, planned):
        result = assess(fixture, "FCT-13", complete, *first, *excluded)
        assert result.finding.status is RequirementStatus.NOT_MET


def test_repeat_ablation_compares_outcomes_on_the_linked_record(
    fixture: tuple[Episode, PolicyBundle],
) -> None:
    linked = {"event_id": "RFA-ONE", "event": "completed", "day": "2025-09-01", "side": "right"}
    evidence = [
        boolean("linked_ablation_record_complete", True),
        boolean("ablation_session", True, **linked),
        boolean("prior_ablation_same_site", True, **linked),
        number("ablation_relief_bps", 5000, "basis_points", **linked),
    ]
    six_months = number("ablation_relief_duration", 6, "calendar_months", **linked)
    assert assess(fixture, "FCT-14", *evidence, six_months).finding.status is RequirementStatus.MET
    range_ = Fact(
        "ablation_relief_duration",
        {"kind": "range", "lower": 4, "upper": 7, "unit": "calendar_months"},
        event_id="RFA-ONE", event="completed", day="2025-09-01", side="right",
    )
    result = assess(fixture, "FCT-14", *evidence, range_)
    assert result.finding.status is RequirementStatus.AMBIGUOUS


def test_two_ablation_sessions_or_outstanding_rediagnostics_are_not_met(
    fixture: tuple[Episode, PolicyBundle],
) -> None:
    existing = [
        boolean("ablation_history_complete", True),
        boolean("ablation_session", True, event_id="RFA-A", event="completed", day="2025-07-01"),
        boolean("ablation_session", True, event_id="RFA-B", event="completed", day="2026-01-02"),
    ]
    assert assess(fixture, "FCT-15", *existing).finding.status is RequirementStatus.NOT_MET
    result = assess(
        fixture, "FCT-16", boolean("repeat_diagnostic_required", True),
        boolean("renewed_diagnostics_completed", False),
    )
    assert result.finding.status is RequirementStatus.NOT_MET
