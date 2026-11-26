"""Synthetic draft payloads, mock outcomes and claim reconciliation."""

import json
from datetime import date
from enum import StrEnum
from hashlib import sha256
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, model_validator

from before_care.contracts import (
    Contract,
    Identifier,
    Laterality,
    PositiveVersion,
    ReleaseVersion,
    Sha256,
    Site,
    Synthetic,
)
from before_care.episodes import CoverageRecord, DocumentIdentity, Level, Units


def canonical_json(model: BaseModel) -> str:
    return json.dumps(
        model.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def payload_sha256(model: BaseModel) -> str:
    return sha256(canonical_json(model).encode("utf-8")).hexdigest()


class ServiceDetails(Contract):
    member_id: Identifier
    coverage_id: Identifier
    service_id: Identifier
    site: Site
    laterality: Laterality
    levels: Annotated[tuple[Level, ...], Field(min_length=1, max_length=2)]
    units: Units
    rendering_provider_id: Identifier

    @model_validator(mode="after")
    def check_unique_levels(self) -> Self:
        if len(set(self.levels)) != len(self.levels):
            raise ValueError("reported spinal levels must be unique")
        return self


class DraftBasis(Contract):
    synthetic: Synthetic
    case_id: Identifier
    service: ServiceDetails
    intended_date: date
    payer_id: Identifier
    plan_id: Identifier
    policy_family: Identifier
    policy_version: ReleaseVersion
    policy_sha256: Sha256
    benefit_sha256: Sha256
    assumptions_sha256: Sha256
    evidence_snapshot_sha256: Sha256
    documents: Annotated[tuple[DocumentIdentity, ...], Field(max_length=250)]
    structured_sources: Annotated[tuple[DocumentIdentity, ...], Field(max_length=250)]


class DraftPayload(Contract):
    schema_version: Literal[1] = 1
    basis: DraftBasis
    version: PositiveVersion


class Authorization(Contract):
    synthetic: Synthetic
    authorization_id: Identifier
    case_id: Identifier
    draft_version: PositiveVersion
    plan_id: Identifier
    payer_id: Identifier
    service: ServiceDetails
    valid_from: date
    valid_through: date
    provider_specific: bool

    @model_validator(mode="after")
    def check_validity(self) -> Self:
        if self.valid_through < self.valid_from:
            raise ValueError("authorization validity end precedes the start")
        return self

    def covers(self, day: date) -> bool:
        return self.valid_from <= day <= self.valid_through


class ActualService(Contract):
    synthetic: Synthetic
    case_id: Identifier
    service: ServiceDetails
    performed_on: date


class ClaimDraft(Contract):
    synthetic: Synthetic
    claim_id: Identifier
    case_id: Identifier
    authorization_id: Identifier | None
    service: ServiceDetails
    service_date: date


class Mismatch(StrEnum):
    CASE_IDENTITY = "case_identity"
    MEMBER = "member"
    COVERAGE = "coverage"
    AUTHORIZATION_IDENTITY = "authorization_identity"
    SERVICE = "service"
    UNITS = "units"
    DATES = "dates"
    SITE = "site"
    PROVIDER = "provider"
    LATERALITY = "laterality"
    LEVELS = "levels"


class Reconciliation(Contract):
    allowed: bool
    mismatches: tuple[Mismatch, ...]


def reconcile_claim(
    authorization: Authorization, actual: ActualService, claim: ClaimDraft,
    coverage: CoverageRecord,
) -> Reconciliation:
    reported, performed, authorized = claim.service, actual.service, authorization.service
    reasons = {
        Mismatch.CASE_IDENTITY: claim.case_id == actual.case_id == authorization.case_id,
        Mismatch.MEMBER: (
            reported.member_id == performed.member_id == authorized.member_id == coverage.patient_id
        ),
        Mismatch.COVERAGE: (
            reported.coverage_id == performed.coverage_id == authorized.coverage_id
            == coverage.coverage_id and coverage.plan_id == authorization.plan_id
            and coverage.payer_id == authorization.payer_id
            and coverage.includes(claim.service_date)
        ),
        Mismatch.AUTHORIZATION_IDENTITY: claim.authorization_id == authorization.authorization_id,
        Mismatch.SERVICE: reported.service_id == performed.service_id == authorized.service_id,
        Mismatch.UNITS: reported.units == performed.units and performed.units <= authorized.units,
        Mismatch.DATES: (
            claim.service_date == actual.performed_on and authorization.covers(claim.service_date)
        ),
        Mismatch.SITE: reported.site == performed.site == authorized.site,
        Mismatch.PROVIDER: (
            reported.rendering_provider_id == performed.rendering_provider_id
            and (not authorization.provider_specific
                 or performed.rendering_provider_id == authorized.rendering_provider_id)
        ),
        Mismatch.LATERALITY: reported.laterality == performed.laterality == authorized.laterality,
        Mismatch.LEVELS: set(reported.levels) == set(performed.levels) <= set(authorized.levels),
    }
    mismatches = tuple(reason for reason, matches in reasons.items() if not matches)
    return Reconciliation(allowed=not mismatches, mismatches=mismatches)
