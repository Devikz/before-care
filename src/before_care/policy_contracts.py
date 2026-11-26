"""Versioned policy predicates. Operators and complexity are explicitly bounded."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field, model_validator

from before_care.contracts import (
    Contract,
    EffectiveInterval,
    FactKey,
    Identifier,
    Jurisdiction,
    PositiveVersion,
    ProcedurePhase,
    ReleaseVersion,
    Site,
    Synthetic,
)
from before_care.evidence import PredicateValue

type Comparator = Literal["eq", "gt", "gte", "lt", "lte"]
type CountLimit = Annotated[int, Field(strict=True, ge=0, le=1000)]
type ShortText = Annotated[str, Field(strict=True, min_length=1, max_length=240)]


class RequirementStatus(StrEnum):
    MET = "met"
    NOT_MET = "not_met"
    AMBIGUOUS = "ambiguous"
    CONFLICTING = "conflicting"
    NOT_DOCUMENTED = "not_documented"
    NOT_DOCUMENTED_UNVERIFIED = "not_documented_unverified"


class TemporalWindow(Contract):
    amount: Annotated[int, Field(strict=True, ge=1, le=3660)]
    unit: Literal["days", "calendar_months"]
    anchor: Literal["intended_service", "index_date"]

    @model_validator(mode="after")
    def check_window(self) -> TemporalWindow:
        if self.unit == "calendar_months" and self.amount > 120:
            raise ValueError("calendar lookback cannot exceed ten years")
        return self


class PolicyCitation(Contract):
    source_id: Identifier
    lcd_id: Annotated[str, Field(strict=True, pattern=r"^L[0-9]{5}$")]
    mcd_version: PositiveVersion
    section: ShortText


class FactCompare(Contract):
    op: Literal["compare"]
    fact_key: FactKey
    comparator: Comparator
    target: PredicateValue

    @model_validator(mode="after")
    def check_ordering(self) -> FactCompare:
        if self.comparator != "eq" and self.target.kind in ("boolean", "text"):
            raise ValueError("ordered comparisons require numeric or date values")
        return self


class EventCount(Contract):
    op: Literal["count_events"]
    event_fact_key: FactKey
    history_complete_fact_key: FactKey
    comparator: Comparator
    target: CountLimit
    window: TemporalWindow | None = None
    where: PolicyPredicate | None = None
    distinct_by: Literal["event", "service_day"] = "event"


class EventInterval(Contract):
    op: Literal["event_interval"]
    first_date_fact_key: FactKey
    second_date_fact_key: FactKey | None
    comparator: Comparator
    target: Annotated[int, Field(strict=True, ge=0, le=3660)]
    unit: Literal["days", "calendar_months"]
    anchor: Literal["intended_service", "index_date"] | None = None
    first_event_status: Literal["observed", "completed"] | None = None

    @model_validator(mode="after")
    def check_end_date(self) -> EventInterval:
        if (self.second_date_fact_key is None) == (self.anchor is None):
            raise ValueError("an interval requires one end-date fact or anchor")
        return self


class AllOf(Contract):
    op: Literal["all"]
    args: Annotated[tuple[PolicyPredicate, ...], Field(min_length=1, max_length=16)]


class AnyOf(Contract):
    op: Literal["any"]
    args: Annotated[tuple[PolicyPredicate, ...], Field(min_length=1, max_length=16)]


class EitherEvidence(Contract):
    op: Literal["either_evidence"]
    args: Annotated[tuple[PolicyPredicate, ...], Field(min_length=2, max_length=8)]


type PolicyPredicate = Annotated[
    FactCompare | EventCount | EventInterval | AllOf | AnyOf | EitherEvidence,
    Field(discriminator="op"),
]


def predicate_keys(predicate: PolicyPredicate) -> set[str]:
    match predicate:
        case FactCompare():
            return {predicate.fact_key}
        case EventCount():
            keys = {predicate.event_fact_key, predicate.history_complete_fact_key}
            return keys | predicate_keys(predicate.where) if predicate.where else keys
        case EventInterval():
            keys = {predicate.first_date_fact_key}
            if predicate.second_date_fact_key:
                keys.add(predicate.second_date_fact_key)
            return keys
        case AllOf() | AnyOf() | EitherEvidence():
            return set().union(*(predicate_keys(child) for child in predicate.args))


def predicate_children(predicate: PolicyPredicate) -> tuple[PolicyPredicate, ...]:
    if isinstance(predicate, AllOf | AnyOf | EitherEvidence):
        return predicate.args
    if isinstance(predicate, EventCount) and predicate.where is not None:
        return (predicate.where,)
    return ()


class Requirement(Contract):
    requirement_id: Identifier
    label: ShortText
    rationale: ShortText
    severity: Literal["blocking", "review", "informational"]
    applies_to: Annotated[tuple[ProcedurePhase, ...], Field(min_length=1, max_length=5)]
    fact_keys: Annotated[tuple[FactKey, ...], Field(min_length=1, max_length=100)]
    lookback: TemporalWindow | None
    citation: PolicyCitation
    predicate: PolicyPredicate
    manual_when: PolicyPredicate | None = None

    @model_validator(mode="after")
    def check_predicate(self) -> Requirement:
        pending = [(self.predicate, 1)]
        expected = predicate_keys(self.predicate)
        if self.manual_when is not None:
            pending.append((self.manual_when, 1))
            expected |= predicate_keys(self.manual_when)
        nodes = 0
        while pending:
            node, depth = pending.pop()
            nodes += 1
            if depth > 8 or nodes > 64:
                raise ValueError("predicate exceeds allowed depth or node count")
            pending.extend((child, depth + 1) for child in predicate_children(node))
        if len(set(self.fact_keys)) != len(self.fact_keys):
            raise ValueError("requirement fact keys must be unique")
        if set(self.fact_keys) != expected:
            raise ValueError("declared fact keys do not match predicate keys")
        return self


class PolicyBundle(EffectiveInterval):
    schema_version: Literal[1]
    synthetic: Synthetic
    family_id: Identifier
    version: ReleaseVersion
    payer_id: Identifier
    jurisdiction: Jurisdiction
    site: Site
    service_ids: Annotated[tuple[Identifier, ...], Field(min_length=1, max_length=20)]
    requirements: Annotated[tuple[Requirement, ...], Field(min_length=1, max_length=100)]

    @model_validator(mode="after")
    def check_uniqueness(self) -> PolicyBundle:
        if len(set(self.service_ids)) != len(self.service_ids):
            raise ValueError("policy service identifiers must be unique")
        if len({rule.requirement_id for rule in self.requirements}) != len(self.requirements):
            raise ValueError("policy requirement identifiers must be unique")
        return self
