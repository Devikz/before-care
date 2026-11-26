"""Resolve synthetic eligibility, benefits and policy for the intended service date."""

from collections.abc import Sequence
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, StrictBool

from before_care.contracts import (
    Contract,
    EffectiveInterval,
    Identifier,
    Jurisdiction,
    ProcedurePhase,
    Site,
    Synthetic,
    Urgency,
)
from before_care.episodes import CoverageRecord, Episode
from before_care.finance_contracts import BenefitCatalog, BenefitVariant
from before_care.policy_contracts import PolicyBundle

POLICY_ROOT = Path(__file__).resolve().parents[3] / "policy"


class ReviewReason(StrEnum):
    CLINICIAN_URGENCY = "clinician_urgency"
    MISSING_REQUEST_SCOPE = "missing_request_scope"
    COVERAGE_NOT_FOUND = "coverage_not_found"
    COVERAGE_AMBIGUOUS = "coverage_ambiguous"
    JURISDICTION_MISMATCH = "jurisdiction_mismatch"
    SERVICE_OUT_OF_SCOPE = "service_out_of_scope"
    AUTHORIZATION_RULE_AMBIGUOUS = "authorization_rule_ambiguous"
    BENEFIT_NOT_FOUND = "benefit_not_found"
    BENEFIT_AMBIGUOUS = "benefit_ambiguous"
    AUTHORIZATION_NOT_REQUIRED = "authorization_not_required"
    POLICY_NOT_FOUND = "policy_not_found"
    POLICY_AMBIGUOUS = "policy_ambiguous"


class ScopedService(Contract):
    service_id: Identifier
    phases: Annotated[tuple[ProcedurePhase, ...], Field(min_length=1)]
    authorization_required: StrictBool


class AuthorizationScope(EffectiveInterval):
    schema_version: Literal[1]
    synthetic: Synthetic
    payer_id: Identifier
    plan_ids: Annotated[tuple[Identifier, ...], Field(min_length=1)]
    jurisdiction: Jurisdiction
    site: Site
    benefit_category: Identifier
    services: Annotated[tuple[ScopedService, ...], Field(min_length=1)]


class ManualCoverageReview(Contract):
    kind: Literal["manual_review"] = "manual_review"
    reason: ReviewReason
    clinician_urgency: Urgency
    authorization_required: Literal[False] | None = None


class ResolvedCoverage(Contract):
    kind: Literal["resolved"] = "resolved"
    eligibility: CoverageRecord
    benefit: BenefitVariant
    benefit_category: Identifier
    policy: PolicyBundle
    authorization_required: Literal[True] = True


type CoverageResolution = ResolvedCoverage | ManualCoverageReview


def resolve_coverage(
    episode: Episode,
    records: Sequence[CoverageRecord],
    scopes: Sequence[AuthorizationScope],
    benefits: Sequence[BenefitCatalog],
    policies: Sequence[PolicyBundle],
) -> CoverageResolution:
    request = episode.request

    def review(reason: ReviewReason) -> ManualCoverageReview:
        return ManualCoverageReview(reason=reason, clinician_urgency=request.clinician_urgency)

    if request.clinician_urgency is not Urgency.ROUTINE:
        return review(ReviewReason.CLINICIAN_URGENCY)
    day, site, jurisdiction, phase = (
        request.intended_date, request.site, request.jurisdiction, request.procedure_phase
    )
    if day is None or site is None or jurisdiction is None or phase is None:
        return review(ReviewReason.MISSING_REQUEST_SCOPE)

    eligible = [
        record for record in records
        if record.patient_id == episode.patient_id and record.includes(day)
        and (episode.coverage_id is None or record.coverage_id == episode.coverage_id)
    ]
    if not eligible:
        return review(ReviewReason.COVERAGE_NOT_FOUND)
    if len(eligible) != 1:
        return review(ReviewReason.COVERAGE_AMBIGUOUS)
    eligibility = eligible[0]
    if eligibility.jurisdiction != jurisdiction:
        return review(ReviewReason.JURISDICTION_MISMATCH)

    authorization_rules = [
        (scope, service) for scope in scopes
        if scope.includes(day) and scope.payer_id == eligibility.payer_id
        and eligibility.plan_id in scope.plan_ids
        and scope.jurisdiction == jurisdiction and scope.site == site
        for service in scope.services
        if service.service_id == request.service_id and phase in service.phases
    ]
    if not authorization_rules:
        return review(ReviewReason.SERVICE_OUT_OF_SCOPE)
    if len(authorization_rules) != 1:
        return review(ReviewReason.AUTHORIZATION_RULE_AMBIGUOUS)
    scope, service = authorization_rules[0]

    active_benefits = [
        variant for catalog in benefits
        if catalog.includes(day) and catalog.payer_id == eligibility.payer_id
        and catalog.jurisdiction == jurisdiction
        and catalog.service_category == scope.benefit_category
        for variant in catalog.variants if variant.plan_id == eligibility.plan_id
    ]
    if not active_benefits:
        return review(ReviewReason.BENEFIT_NOT_FOUND)
    if len(active_benefits) != 1:
        return review(ReviewReason.BENEFIT_AMBIGUOUS)
    if not service.authorization_required:
        return ManualCoverageReview(
            reason=ReviewReason.AUTHORIZATION_NOT_REQUIRED,
            clinician_urgency=request.clinician_urgency,
            authorization_required=False,
        )

    active_policies = [
        policy for policy in policies
        if policy.includes(day) and policy.payer_id == eligibility.payer_id
        and policy.jurisdiction == jurisdiction and policy.site == site
        and request.service_id in policy.service_ids
    ]
    if not active_policies:
        return review(ReviewReason.POLICY_NOT_FOUND)
    if len(active_policies) != 1:
        return review(ReviewReason.POLICY_AMBIGUOUS)
    return ResolvedCoverage(
        eligibility=eligibility,
        benefit=active_benefits[0],
        benefit_category=scope.benefit_category,
        policy=active_policies[0],
    )


def load_demo_catalogs(
    root: Path = POLICY_ROOT,
) -> tuple[AuthorizationScope, BenefitCatalog, tuple[PolicyBundle, ...]]:
    scope = AuthorizationScope.model_validate_json(
        (root / "facet-authorization-scope.json").read_bytes()
    )
    benefits = BenefitCatalog.model_validate_json((root / "benefit-variants.json").read_bytes())
    policies = tuple(
        PolicyBundle.model_validate_json(path.read_bytes())
        for path in sorted((root / "bundles").glob("bc-facet-*.json"))
    )
    if not policies:
        raise ValueError("no local facet policy versions are installed")
    return scope, benefits, policies
