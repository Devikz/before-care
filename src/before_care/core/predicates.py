"""Evaluate declared policy predicates against reviewed, in-snapshot evidence."""

from calendar import monthrange
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from before_care.contracts import Urgency
from before_care.episodes import Episode
from before_care.evidence import (
    AtomicFact,
    BooleanValue,
    DateValue,
    FactValue,
    IntegerValue,
    PredicateValue,
    RangeValue,
    TextReference,
    TextValue,
    VerificationVerdict,
)
from before_care.policy_contracts import (
    AllOf,
    AnyOf,
    Comparator,
    EitherEvidence,
    EventCount,
    EventInterval,
    FactCompare,
    PolicyBundle,
    PolicyPredicate,
    Requirement,
    RequirementStatus,
    TemporalWindow,
    predicate_keys,
)

MET = RequirementStatus.MET
NOT_MET = RequirementStatus.NOT_MET
AMBIGUOUS = RequirementStatus.AMBIGUOUS
CONFLICTING = RequirementStatus.CONFLICTING
MISSING = RequirementStatus.NOT_DOCUMENTED
UNVERIFIED = RequirementStatus.NOT_DOCUMENTED_UNVERIFIED

type Ordered = int | date
type Anchor = Literal["intended_service", "index_date"]


@dataclass(frozen=True)
class Finding:
    status: RequirementStatus
    fact_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class RequirementAssessment:
    requirement_id: str
    label: str
    severity: Literal["blocking", "review", "informational"]
    finding: Finding
    manual_review: bool


@dataclass(frozen=True)
class Readiness:
    route: Literal["ready", "evidence_review", "manual_review"]
    applicable_count: int
    met_count: int
    requirements: tuple[RequirementAssessment, ...]

    @property
    def score_basis_points(self) -> int | None:
        if self.applicable_count == 0:
            return None
        return (20_000 * self.met_count + self.applicable_count) // (2 * self.applicable_count)


def _merge(status: RequirementStatus, findings: Sequence[Finding]) -> Finding:
    return Finding(status, tuple(sorted({key for found in findings for key in found.fact_ids})))


def _unresolved(findings: Sequence[Finding]) -> RequirementStatus:
    statuses = {finding.status for finding in findings}
    for status in (CONFLICTING, AMBIGUOUS, UNVERIFIED):
        if status in statuses:
            return status
    return MISSING


def _group(
    findings: Sequence[Finding], operation: Literal["all", "any", "either_evidence"]
) -> Finding:
    statuses = {finding.status for finding in findings}
    if CONFLICTING in statuses or (operation == "either_evidence" and {MET, NOT_MET} <= statuses):
        return _merge(CONFLICTING, findings)
    if operation == "all":
        status = NOT_MET if NOT_MET in statuses else MET if statuses == {MET} else (
            _unresolved(findings)
        )
    elif operation == "any":
        status = MET if MET in statuses else NOT_MET if statuses == {NOT_MET} else (
            _unresolved(findings)
        )
    elif AMBIGUOUS in statuses:
        status = AMBIGUOUS
    else:
        status = MET if MET in statuses else NOT_MET if NOT_MET in statuses else (
            _unresolved(findings)
        )
    return _merge(status, findings)


def _ordered(actual: Ordered, op: Comparator, target: Ordered) -> bool:
    if isinstance(actual, date) and isinstance(target, date):
        return _numeric(actual.toordinal(), op, target.toordinal())
    if isinstance(actual, int) and isinstance(target, int):
        return _numeric(actual, op, target)
    return False


def _numeric(value: int, op: Comparator, limit: int) -> bool:
    match op:
        case "eq":
            return value == limit
        case "gt":
            return value > limit
        case "gte":
            return value >= limit
        case "lt":
            return value < limit
        case "lte":
            return value <= limit


def _verdict(result: bool) -> RequirementStatus:
    return MET if result else NOT_MET


def _compare(value: FactValue, comparator: Comparator, target: PredicateValue) -> RequirementStatus:
    if isinstance(value, RangeValue) and isinstance(target, IntegerValue):
        if value.unit != target.unit:
            return UNVERIFIED
        if comparator == "eq":
            if not value.lower <= target.value <= value.upper:
                return NOT_MET
            return MET if value.lower == value.upper else AMBIGUOUS
        first = _numeric(value.lower, comparator, target.value)
        last = _numeric(value.upper, comparator, target.value)
        return _verdict(first) if first == last else AMBIGUOUS
    if isinstance(value, IntegerValue) and isinstance(target, IntegerValue):
        return _verdict(_ordered(value.value, comparator, target.value)) if (
            value.unit == target.unit
        ) else UNVERIFIED
    if isinstance(value, DateValue) and isinstance(target, DateValue):
        return _verdict(_ordered(value.value, comparator, target.value))
    if isinstance(value, BooleanValue) and isinstance(target, BooleanValue):
        return _verdict(value.value == target.value)
    if isinstance(value, TextValue) and isinstance(target, TextValue):
        return _verdict(value.value == target.value)
    return UNVERIFIED


def _shift_months(value: date, months: int) -> date:
    year, offset = divmod(value.year * 12 + value.month - 1 + months, 12)
    month = offset + 1
    return date(year, month, min(value.day, monthrange(year, month)[1]))


def _elapsed(first: date, last: date, unit: Literal["days", "calendar_months"]) -> int:
    if unit == "days":
        return (last - first).days
    distance = (last.year - first.year) * 12 + last.month - first.month
    return distance - int(_shift_months(first, distance) > last)


def window_start(anchor: date, window: TemporalWindow) -> date:
    return (
        anchor - timedelta(days=window.amount) if window.unit == "days"
        else _shift_months(anchor, -window.amount)
    )


class Evidence:
    def __init__(self, episode: Episode, facts: Sequence[AtomicFact]) -> None:
        self.episode = episode
        self.facts = tuple(fact for fact in facts if fact.episode_id == episode.episode_id)

    def anchor(self, value: Anchor | None) -> date | None:
        if value == "index_date":
            return self.episode.index_time.date()
        return self.episode.request.intended_date if value == "intended_service" else None

    def for_key(self, key: str) -> tuple[AtomicFact, ...]:
        return tuple(fact for fact in self.facts if fact.candidate.fact_key == key)

    def integrity(self, fact: AtomicFact) -> RequirementStatus:
        candidate = fact.candidate
        if isinstance(candidate.provenance, TextReference):
            in_snapshot = candidate.provenance.document in self.episode.documents
        else:
            in_snapshot = candidate.provenance.resource in self.episode.structured_sources
        if not in_snapshot or candidate.context.subject_scope != "patient":
            return UNVERIFIED
        if candidate.context.event_status == "hypothetical":
            return UNVERIFIED
        if (
            candidate.context.event_status in {"observed", "completed"}
            and candidate.effective_date is not None
            and candidate.effective_date > self.episode.index_time.date()
        ):
            return UNVERIFIED
        match fact.verification.verdict:
            case VerificationVerdict.CONTRADICTED:
                return CONFLICTING
            case VerificationVerdict.AMBIGUOUS:
                return AMBIGUOUS
            case VerificationVerdict.UNVERIFIED:
                return UNVERIFIED
        if fact.acknowledgement is None:
            return UNVERIFIED
        if candidate.negated and not (
            isinstance(candidate.value, BooleanValue) and not candidate.value.value
        ):
            return UNVERIFIED
        if candidate.hedged and not isinstance(candidate.value, RangeValue):
            return AMBIGUOUS
        return MET

    def known(self, key: str) -> tuple[FactValue | None, Finding]:
        candidates = self.for_key(key)
        check = [Finding(self.integrity(fact), (fact.fact_id,)) for fact in candidates]
        values = {
            fact.candidate.value
            for fact, status in zip(candidates, check, strict=True) if status.status is MET
        }
        if len(values) > 1 or any(item.status is CONFLICTING for item in check):
            return None, _merge(CONFLICTING, check)
        if any(item.status is AMBIGUOUS for item in check):
            return None, _merge(AMBIGUOUS, check)
        if values:
            accepted = [item for item in check if item.status is MET]
            return next(iter(values)), _merge(MET, accepted)
        return None, _merge(_unresolved(check), check)

    def evaluate(self, predicate: PolicyPredicate) -> Finding:
        match predicate:
            case FactCompare():
                return self._comparison(predicate)
            case EventInterval():
                return self._interval(predicate)
            case EventCount():
                return self._count(predicate)
            case AllOf() | AnyOf() | EitherEvidence():
                return _group([self.evaluate(arg) for arg in predicate.args], predicate.op)

    def _comparison(self, rule: FactCompare) -> Finding:
        submitted, evidence = self.known(rule.fact_key)
        if submitted is None:
            return evidence
        return Finding(_compare(submitted, rule.comparator, rule.target), evidence.fact_ids)

    def _interval(self, rule: EventInterval) -> Finding:
        first_evidence = self
        if rule.first_event_status is not None:
            first_evidence = Evidence(self.episode, [
                fact for fact in self.for_key(rule.first_date_fact_key)
                if fact.candidate.context.event_status == rule.first_event_status
            ])
        first_value, first = first_evidence.known(rule.first_date_fact_key)
        if rule.second_date_fact_key is not None:
            second_value, second = self.known(rule.second_date_fact_key)
            end = second_value.value if isinstance(second_value, DateValue) else None
        else:
            end, second = self.anchor(rule.anchor), Finding(MET)
        if first.status is not MET or second.status is not MET:
            return _group((first, second), "all")
        if not isinstance(first_value, DateValue) or end is None:
            return _merge(UNVERIFIED, (first, second))
        if end < first_value.value:
            return _merge(UNVERIFIED, (first, second))
        elapsed = _elapsed(first_value.value, end, rule.unit)
        return _merge(_verdict(_numeric(elapsed, rule.comparator, rule.target)), (first, second))

    def _count(self, rule: EventCount) -> Finding:
        history, proof = self.known(rule.history_complete_fact_key)
        complete = isinstance(history, BooleanValue) and history.value
        groups: dict[str, list[AtomicFact]] = {}
        loose: list[Finding] = []
        window = rule.window
        anchor = self.anchor(window.anchor) if window else self.episode.request.intended_date
        if anchor is None:
            return Finding(MISSING)
        start = window_start(anchor, window) if window else None
        for fact in self.for_key(rule.event_fact_key):
            context = fact.candidate.context
            if context.event_status == "planned":
                continue
            day = fact.candidate.effective_date
            if day is not None and (day >= anchor or (start is not None and day < start)):
                continue
            if context.event_id is None or day is None or context.event_status != "completed":
                loose.append(Finding(UNVERIFIED, (fact.fact_id,)))
            else:
                groups.setdefault(context.event_id, []).append(fact)
        dated: dict[date, list[Finding]] = {}
        found = [*loose]
        for event_id, records in groups.items():
            dates = {fact.candidate.effective_date for fact in records}
            day = next(iter(dates))
            if len(dates) != 1 or day is None:
                found.append(Finding(CONFLICTING, tuple(fact.fact_id for fact in records)))
                continue
            status = self._event(rule, event_id, records)
            if rule.distinct_by == "service_day":
                dated.setdefault(day, []).append(status)
            else:
                found.append(status)
        found.extend(_group(day_statuses, "any") for day_statuses in dated.values())

        definite = sum(item.status is MET for item in found)
        observed = (proof, *found)
        if any(item.status is CONFLICTING for item in observed):
            return _merge(CONFLICTING, observed)
        threshold_met = _numeric(definite, rule.comparator, rule.target)
        if rule.comparator in ("gte", "gt") and threshold_met:
            return _merge(MET, [item for item in found if item.status is MET])
        if rule.comparator in ("lt", "lte") and not threshold_met:
            return _merge(NOT_MET, [item for item in found if item.status is MET])
        contended = [item for item in found if item.status not in (MET, NOT_MET)]
        if not complete or contended:
            return _merge(_unresolved(observed), observed)
        return _merge(_verdict(threshold_met), observed)

    def _event(
        self, rule: EventCount, event_id: str, records: Sequence[AtomicFact]
    ) -> Finding:
        status = Evidence(self.episode, records)._comparison(FactCompare(
            op="compare", fact_key=rule.event_fact_key, comparator="eq",
            target=BooleanValue(kind="boolean", value=True),
        ))
        if status.status is not MET or rule.where is None:
            return status
        linked = [fact for fact in self.facts if fact.candidate.context.event_id == event_id]
        on_target = [fact for fact in linked if self._matches_target(fact)]
        measured = Evidence(self.episode, on_target).evaluate(rule.where)
        if measured.status is MISSING:
            keys = predicate_keys(rule.where)
            excluded = tuple(
                fact.fact_id for fact in linked
                if fact.candidate.fact_key in keys and fact not in on_target
            )
            if excluded:
                measured = _merge(UNVERIFIED, (measured, Finding(UNVERIFIED, excluded)))
        return _group((status, measured), "all")

    def _matches_target(self, fact: AtomicFact) -> bool:
        context = fact.candidate.context
        request = self.episode.request
        side, levels = context.laterality, context.levels
        if context.event_status != "completed":
            return False
        if side is not None and request.laterality is not None and side != request.laterality:
            return False
        return levels is None or request.levels is None or set(request.levels).issubset(levels)


def assess_requirement(requirement: Requirement, evidence: Evidence) -> RequirementAssessment:
    finding = evidence.evaluate(requirement.predicate)
    exception = (
        evidence.evaluate(requirement.manual_when) if requirement.manual_when else Finding(MISSING)
    )
    if exception.status is MET and finding.status is not CONFLICTING:
        finding = _merge(AMBIGUOUS, (finding, exception))
    manual = exception.status in (MET, AMBIGUOUS, CONFLICTING) or finding.status is CONFLICTING
    return RequirementAssessment(
        requirement.requirement_id, requirement.label, requirement.severity, finding, manual
    )


def evaluate_readiness(
    episode: Episode, policy: PolicyBundle, facts: Sequence[AtomicFact]
) -> Readiness:
    request = episode.request
    if (
        request.intended_date is None or not policy.includes(request.intended_date)
        or request.clinician_urgency is not Urgency.ROUTINE
        or request.site != policy.site or request.jurisdiction != policy.jurisdiction
        or request.service_id not in policy.service_ids or request.procedure_phase is None
        or request.laterality is None or request.levels is None
    ):
        return Readiness("manual_review", 0, 0, ())
    evidence = Evidence(episode, facts)
    assessments = tuple(
        assess_requirement(rule, evidence)
        for rule in policy.requirements if request.procedure_phase in rule.applies_to
    )
    required = [item for item in assessments if item.severity != "informational"]
    met = sum(item.finding.status is MET for item in required)
    if not required or any(
        item.manual_review or (item.severity == "review" and item.finding.status is not MET)
        for item in required
    ):
        route: Literal["ready", "evidence_review", "manual_review"] = "manual_review"
    else:
        route = "ready" if met == len(required) else "evidence_review"
    return Readiness(route, len(required), met, assessments)
