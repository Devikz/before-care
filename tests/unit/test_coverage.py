import json
from datetime import date
from pathlib import Path

import pytest

from before_care.core.coverage import (
    AuthorizationScope,
    CoverageResolution,
    ManualCoverageReview,
    ResolvedCoverage,
    ReviewReason,
    load_demo_catalogs,
    resolve_coverage,
)
from before_care.episodes import CoverageRecord, Episode
from before_care.finance_contracts import BenefitCatalog
from before_care.policy_contracts import PolicyBundle

ROOT = Path(__file__).resolve().parents[2]
type Catalogs = tuple[AuthorizationScope, BenefitCatalog, tuple[PolicyBundle, ...]]


@pytest.fixture
def scenario() -> tuple[Episode, CoverageRecord, Catalogs]:
    data = json.loads((ROOT / "tests/fixtures/contracts/golden.json").read_text())
    return (
        Episode.model_validate(data["Episode"]),
        CoverageRecord.model_validate(data["CoverageRecord"]),
        load_demo_catalogs(),
    )


def change_order(episode: Episode, **change: object) -> Episode:
    raw = episode.model_dump(mode="json")
    raw["request"].update(change)
    return Episode.model_validate(raw)


def resolve(
    episode: Episode, coverage: CoverageRecord, catalogs: Catalogs
) -> CoverageResolution:
    scope, benefit, versions = catalogs
    return resolve_coverage(episode, [coverage], [scope], [benefit], versions)


@pytest.mark.parametrize(
    "day,version,mcd", [("2026-04-08", "2025.1", 55), ("2026-04-09", "2026.1", 59)]
)
def test_intended_date_selects_historical_or_current_source(
    scenario: tuple[Episode, CoverageRecord, Catalogs], day: str, version: str, mcd: int,
) -> None:
    episode, coverage, catalogs = scenario
    result = resolve(change_order(episode, intended_date=day), coverage, catalogs)
    assert isinstance(result, ResolvedCoverage)
    assert result.policy.version == version
    assert {rule.citation.mcd_version for rule in result.policy.requirements} == {mcd}
    assert len(result.policy.requirements) == 18


def test_fictional_benefit_selection_is_tied_to_coverage(
    scenario: tuple[Episode, CoverageRecord, Catalogs],
) -> None:
    episode, coverage, catalogs = scenario
    for plan, expected in (("BC-DEMO-MA-A", "copay"), ("BC-DEMO-MA-B", "coinsurance")):
        result = resolve(episode, coverage.model_copy(update={"plan_id": plan}), catalogs)
        assert isinstance(result, ResolvedCoverage)
        assert result.benefit.cost_share.kind == expected


@pytest.mark.parametrize(("changes", "reason"), [
    ({"intended_date": None}, ReviewReason.MISSING_REQUEST_SCOPE),
    ({"site": None}, ReviewReason.MISSING_REQUEST_SCOPE),
    ({"site": "office"}, ReviewReason.SERVICE_OUT_OF_SCOPE),
    ({"procedure_phase": "ablation_initial"}, ReviewReason.SERVICE_OUT_OF_SCOPE),
    ({"jurisdiction": "US-IL-J06"}, ReviewReason.JURISDICTION_MISMATCH),
    ({"service_id": "PROC-OTHER"}, ReviewReason.SERVICE_OUT_OF_SCOPE),
    ({"clinician_urgency": "urgent"}, ReviewReason.CLINICIAN_URGENCY),
    ({"clinician_urgency": "expedited"}, ReviewReason.CLINICIAN_URGENCY),
    ({"intended_date": "2025-07-16"}, ReviewReason.COVERAGE_NOT_FOUND),
])
def test_incomplete_urgent_or_out_of_scope_requests_abstain(
    scenario: tuple[Episode, CoverageRecord, Catalogs], changes: dict, reason: ReviewReason,
) -> None:
    episode, coverage, catalogs = scenario
    request = change_order(episode, **changes)
    result = resolve(request, coverage, catalogs)
    assert isinstance(result, ManualCoverageReview)
    assert result.reason is reason
    assert result.clinician_urgency == request.request.clinician_urgency
    assert result.authorization_required is None


def test_overlaps_fail_closed(scenario: tuple[Episode, CoverageRecord, Catalogs]) -> None:
    episode, coverage, (scope, benefit, versions) = scenario
    for records, rules, benefits, policies, reason in (
        ([coverage, coverage], [scope], [benefit], versions, ReviewReason.COVERAGE_AMBIGUOUS),
        (
            [coverage], [scope, scope], [benefit], versions,
            ReviewReason.AUTHORIZATION_RULE_AMBIGUOUS,
        ),
        ([coverage], [scope], [benefit, benefit], versions, ReviewReason.BENEFIT_AMBIGUOUS),
        ([coverage], [scope], [benefit], (versions[1], versions[1]), ReviewReason.POLICY_AMBIGUOUS),
        ([coverage], [scope], [], versions, ReviewReason.BENEFIT_NOT_FOUND),
        ([coverage], [scope], [benefit], (), ReviewReason.POLICY_NOT_FOUND),
    ):
        result = resolve_coverage(episode, records, rules, benefits, policies)
        assert isinstance(result, ManualCoverageReview)
        assert result.reason is reason


def test_selected_coverage_must_apply_to_the_patient_and_date(
    scenario: tuple[Episode, CoverageRecord, Catalogs],
) -> None:
    episode, coverage, catalogs = scenario
    for change in (
        {"coverage_id": "COVERAGE-OTHER"},
        {"patient_id": "SYN-OTHER"},
        {"effective_to_exclusive": date(2026, 4, 22)},
    ):
        result = resolve(episode, coverage.model_copy(update=change), catalogs)
        assert isinstance(result, ManualCoverageReview)
        assert result.reason is ReviewReason.COVERAGE_NOT_FOUND


def test_not_required_is_an_explicit_scope_decision(
    scenario: tuple[Episode, CoverageRecord, Catalogs],
) -> None:
    episode, coverage, (scope, benefit, policies) = scenario
    current = scope.services[0].model_copy(update={"authorization_required": False})
    alternate = scope.model_copy(update={"services": (current,)})
    result = resolve_coverage(episode, [coverage], [alternate], [benefit], policies)
    assert isinstance(result, ManualCoverageReview)
    assert result.reason is ReviewReason.AUTHORIZATION_NOT_REQUIRED
    assert result.authorization_required is False
