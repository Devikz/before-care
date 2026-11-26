"""Typed inputs for fictional benefits, accumulator balances and scenario estimates."""

from typing import Annotated, Literal

from pydantic import Field, StrictBool, model_validator

from before_care.contracts import (
    BasisPoints,
    Cents,
    Contract,
    EffectiveInterval,
    Identifier,
    Jurisdiction,
    PositiveVersion,
    ReleaseVersion,
    Synthetic,
)

type CalendarYear = Annotated[int, Field(strict=True, ge=2000, le=2200)]
type DurationDays = Annotated[int, Field(strict=True, ge=0, le=3650)]
type DurationMinutes = Annotated[int, Field(strict=True, ge=0, le=60_000)]


class Copay(Contract):
    kind: Literal["copay"]
    amount_cents: Cents


class Coinsurance(Contract):
    kind: Literal["coinsurance"]
    rate_basis_points: BasisPoints


class NoCostShare(Contract):
    kind: Literal["none"]


type CostShare = Annotated[Copay | Coinsurance | NoCostShare, Field(discriminator="kind")]


class BenefitVariant(Contract):
    plan_id: Identifier
    label: Annotated[str, Field(strict=True, min_length=1, max_length=100)]
    cost_share: CostShare
    deductible_applies: StrictBool
    annual_deductible_cents: Cents
    annual_out_of_pocket_cap_cents: Cents

    @model_validator(mode="after")
    def check_deductible(self) -> "BenefitVariant":
        if not self.deductible_applies and self.annual_deductible_cents != 0:
            raise ValueError("a disabled deductible must be zero in this benefit catalog")
        return self


class BenefitCatalog(EffectiveInterval):
    schema_version: Literal[1]
    synthetic: Synthetic
    payer_id: Identifier
    jurisdiction: Jurisdiction
    service_category: Identifier
    ordering: Literal["deductible_first"]
    benefit_year: Literal["calendar_year"]
    variants: Annotated[tuple[BenefitVariant, ...], Field(min_length=1, max_length=20)]

    @model_validator(mode="after")
    def check_plan_ids(self) -> "BenefitCatalog":
        if len({variant.plan_id for variant in self.variants}) != len(self.variants):
            raise ValueError("benefit plan identifiers must be unique")
        return self


class AccumulatorSnapshot(Contract):
    member_id: Identifier
    plan_id: Identifier
    benefit_year: CalendarYear
    deductible_remaining_cents: Cents
    oop_remaining_cents: Cents
    row_version: PositiveVersion


class ClaimAllocation(Contract):
    allowed_cents: Cents
    patient_responsibility_cents: Cents
    payer_responsibility_cents: Cents
    deductible_credit_cents: Cents
    out_of_pocket_credit_cents: Cents

    @model_validator(mode="after")
    def check_conservation(self) -> "ClaimAllocation":
        total_responsibility = self.patient_responsibility_cents + self.payer_responsibility_cents
        if total_responsibility != self.allowed_cents:
            raise ValueError("responsibilities must add to total allowed cents")
        if self.deductible_credit_cents > self.out_of_pocket_credit_cents:
            raise ValueError("deductible credit cannot exceed eligible out-of-pocket credit")
        if self.out_of_pocket_credit_cents != self.patient_responsibility_cents:
            raise ValueError("out-of-pocket credit must match patient responsibility")
        return self


class AuthorizationPath(Contract):
    probability_bps: BasisPoints
    service_completion_bps: BasisPoints
    paid_claim_bps: BasisPoints
    patient_collection_bps: BasisPoints
    service_delay_days: DurationDays
    payer_delay_days: DurationDays
    patient_delay_days: DurationDays
    labor_minutes: DurationMinutes
    allowed_cents: Cents
    variable_service_cost_cents: Cents


class FinanceAssumptionSet(Contract):
    schema_version: Literal[1]
    synthetic: Synthetic
    assumption_id: Identifier
    version: ReleaseVersion
    annual_discount_rate_bps: BasisPoints
    loaded_labor_cents_per_hour: Cents
    first_pass: AuthorizationPath
    pend_recovered: AuthorizationPath
    denial_recovered: AuthorizationPath
    unrecovered: AuthorizationPath

    @model_validator(mode="after")
    def check_probabilities(self) -> "FinanceAssumptionSet":
        paths = (self.first_pass, self.pend_recovered, self.denial_recovered, self.unrecovered)
        if sum(path.probability_bps for path in paths) != 10_000:
            raise ValueError("authorization path probabilities must sum to 10000 basis points")
        if self.unrecovered.service_completion_bps != 0:
            raise ValueError("the unrecovered path has no modeled service or claim")
        return self
