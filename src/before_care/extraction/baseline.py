"""Conservative rule candidate extraction over explicit clinical source statements."""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from before_care.episodes import Episode
from before_care.evidence import (
    BooleanValue,
    ExtractionBatch,
    FactCandidate,
    FactContext,
    FactValue,
    IntegerValue,
    RangeValue,
    TextValue,
)
from before_care.extraction.retrieval import Window
from before_care.policy_contracts import Requirement

RELATIVE = re.compile(
    r"\b(?:mother|father|parent|sibling|sister|brother|spouse|another patient)\b", re.I
)
FUTURE = re.compile(
    r"\b(?:planned|will|proposed|hypothetical|would|if performed|next month)\b", re.I
)
LEVEL = re.compile(r"\b[CTLS][0-9]{1,2}\s*-\s*[CTLS][0-9]{1,2}\b", re.I)
LATERALITY = re.compile(r"\b(right|left|bilateral)\b", re.I)
UNCERTAIN = re.compile(r"\b(?:about|roughly|possibly|uncertain|estimat(?:ed|es)|recalls)\b", re.I)
RELIEF_RANGE = re.compile(
    r"(\d{1,3}(?:\.\d+)?)\s*%?\s*(?:to|[-\u2013])\s*(\d{1,3}(?:\.\d+)?)\s*%", re.I
)
RELIEF_POINT = re.compile(r"(?P<bound>at least\s+)?(?P<number>\d{1,3}(?:\.\d+)?)\s*%", re.I)
RELIEF_TARGET = re.compile(r"\b(?:relief|change|improvement|response)\b", re.I)
RELIEF_LEFT = re.compile(
    r"\b(?:relief|change|improvement|response)\b[^0-9%;,.]{0,22}$",
    re.I,
)
RELIEF_RIGHT = re.compile(
    r"^\s*(?:sustained |pain |functional )?(?:relief|improvement|response)\b", re.I
)


def _percentage_targets_relief(text: str, start: int, end: int) -> bool:
    if RELIEF_LEFT.search(text[:start]) or RELIEF_RIGHT.search(text[end:]):
        return True
    return bool(
        re.search(r"\band reports?\s*$", text[:start], re.I) and RELIEF_TARGET.search(text[:start])
    )


NEGATED_VALUE = re.compile(r"\b(?:denies?|did not|not|never)\b(?:(?![.;,]).){0,38}$", re.I)
NEW_ASSERTION = re.compile(r"\b(?:but|instead|and reports?|and records?)\b", re.I)
DIAGNOSTIC_SCALE_KEY = "same_diagnostic_pain_scale"
UNAFFIRMED_SCALE = re.compile(
    r"\b(?:no|not|never|without|neither|cannot|can't|denies?)\b[^.;!?\n]{0,64}$", re.I
)
PAIRED_NRS = re.compile(
    r"\bNRS\s+(\d{1,2}(?:\.\d+)?)\s+at baseline\s+and\s+"
    r"(\d{1,2}(?:\.\d+)?)\s+(?:afterward|afterwards|after the block)\b",
    re.I,
)
DURATION = re.compile(
    r"\b(?:span|lasted|for|present for|started(?: about)?)\s+"
    r"(\d{1,2}|one|two|three|four|five|six|seven|eight|nine)\s+months?\b",
    re.I,
)
WORDS = dict(
    zip(
        ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine"),
        range(1, 10),
        strict=True,
    )
)


@dataclass(frozen=True)
class BooleanRule:
    key: str
    positive: str
    negative: str


BOOLEAN_RULES = (
    BooleanRule(
        "moderate_axial_lumbar_pain",
        r"\bmoderate\b.*\baxial\b|\baxial\b.*\bmoderate\b",
        r"\bmild\b.*\b(?:pain|discomfort|review)\b|\b(?:pain|discomfort)\b.*\bmild\b",
    ),
    BooleanRule(
        "functional_deficit_documented",
        r"\b(?:ODI|Disability Index)\b.*\b(?:limit|cannot|difficulty)"
        r"|\blimits?\b.*\b(?:ODI|Disability Index)\b",
        r"no functional (?:limit|restriction)|does not interfere|normal usual activity",
    ),
    BooleanRule(
        "conservative_care_failed",
        r"(?:exercise|program|therapy|activity|care).{0,65}"
        r"(?:persisted|without (?:a )?meaningful response|insufficient response)"
        r"|persisted.{0,55}despite.{0,35}exercise",
        r"exercise.{0,50}resolved|resolved.{0,50}after exercise",
    ),
    BooleanRule(
        "no_untreated_radiculopathy",
        r"(?:no|without) (?:untreated )?radiculopathy",
        r"(?:notes|identifies|has|shows) untreated radiculopathy",
    ),
    BooleanRule(
        "no_neurogenic_claudication",
        r"(?:no|without) neurogenic claudication",
        r"(?:notes|identifies|has|shows) neurogenic claudication",
    ),
    BooleanRule(
        "alternative_cause_absent",
        r"\bno (?:alternate explanation|alternate cause|clinical or imaging alternative)\b",
        r"(?:attributes|identifies).*(?:different cause|another documented source)"
        r"|fracture explains",
    ),
    BooleanRule(
        "baseline_pain_measure_documented",
        r"baseline.{0,28}\b(?:NRS|VAS|numeric rating scale)\b|\b(?:NRS|VAS)\b.{0,20}baseline",
        r"baseline not recorded",
    ),
    BooleanRule(
        "baseline_disability_documented",
        r"(?:baseline|assessment).{0,35}\b(?:ODI|Disability Index)\b|\bODI\b.{0,20}baseline",
        r"no baseline disability",
    ),
    BooleanRule(
        DIAGNOSTIC_SCALE_KEY,
        r"\b(?:same|both use)\b.{0,30}\b(?:instrument|rating|NRS|VAS)\b",
        r"\b(?:VAS|NRS)\b rather than.{0,28}\b(?:VAS|NRS)\b|different instruments",
    ),
    BooleanRule(
        "diagnostic_intent",
        r"\bdiagnostic\b.{0,45}\b(?:requested|block|workup)\b|\brequested block is diagnostic\b",
        r"expressly therapeutic",
    ),
    BooleanRule(
        "ablation_pathway_considered",
        r"before considering.{0,20}ablation|ablation.{0,24}downstream"
        r"|order records the downstream pathway",
        r"ablation explicitly excluded",
    ),
    BooleanRule(
        "duration_consistent",
        r"duration.{0,35}(?:consistent|appropriate|match)|anesthetic-consistent duration",
        r"duration.{0,30}(?:inconsistent|did not match)",
    ),
    BooleanRule(
        "case_exception_present",
        r"separate procedure during the same encounter",
        r"records no exceptions|no sedation or associated implant concerns",
    ),
    BooleanRule(
        "short_interval_exception",
        r"cites a.{0,29}scheduling exception",
        r"no case-specific exception",
    ),
)


def evidence_context(text: str) -> FactContext:
    side = {match.group().casefold() for match in LATERALITY.finditer(text)}
    laterality = next(iter(side)) if len(side) == 1 else None
    levels = tuple(dict.fromkeys(level.replace(" ", "").upper() for level in LEVEL.findall(text)))
    return FactContext.model_validate(
        {
            "subject_scope": "relative" if RELATIVE.search(text) else "patient",
            "event_status": "planned" if FUTURE.search(text) else "observed",
            "laterality": laterality,
            "levels": levels or None,
        }
    )


def _basis_points(number: str) -> int:
    return int(Decimal(number) * 100)


def _relief(text: str) -> Iterable[tuple[FactValue, bool, bool]]:
    if (paired := PAIRED_NRS.search(text)) is not None:
        before, after = (Decimal(score) for score in paired.groups())
        if 0 <= after <= before <= 10 and before:
            value = int(((before - after) * 10000 / before).quantize(Decimal("1"), ROUND_HALF_UP))
            yield IntegerValue(kind="integer", value=value, unit="basis_points"), False, False
        return
    if not RELIEF_TARGET.search(text):
        return
    range_match = RELIEF_RANGE.search(text)
    if range_match:
        lo, hi = (_basis_points(group) for group in range_match.groups())
        if 0 <= lo <= hi <= 10000 and _percentage_targets_relief(text, *range_match.span()):
            yield RangeValue(kind="range", lower=lo, upper=hi, unit="basis_points"), False, True
        return
    for point in RELIEF_POINT.finditer(text):
        value = _basis_points(point["number"])
        if not 0 <= value <= 10000 or not _percentage_targets_relief(text, *point.span()):
            continue
        negated = bool(NEGATED_VALUE.search(NEW_ASSERTION.split(text[: point.start()])[-1]))
        if point["bound"]:
            yield (
                RangeValue(kind="range", lower=value, upper=10000, unit="basis_points"),
                negated,
                True,
            )
        else:
            yield (
                IntegerValue(kind="integer", value=value, unit="basis_points"),
                negated,
                bool(UNCERTAIN.search(text)),
            )


def values_for_text(
    text: str,
    allowed: set[str],
) -> Iterable[tuple[str, FactValue, bool, bool]]:
    for rule in BOOLEAN_RULES:
        if rule.key not in allowed:
            continue
        if re.search(rule.negative, text, re.I):
            yield rule.key, BooleanValue(kind="boolean", value=False), False, False
        else:
            matches = re.finditer(rule.positive, text, re.I)
            if any(
                rule.key != DIAGNOSTIC_SCALE_KEY
                or not UNAFFIRMED_SCALE.search(NEW_ASSERTION.split(text[: match.end()])[-1])
                for match in matches
            ):
                yield rule.key, BooleanValue(kind="boolean", value=True), False, False
    if "pain_duration" in allowed and (match := DURATION.search(text)):
        raw = match.group(1).lower()
        count = int(raw) if raw.isdecimal() else WORDS[raw]
        yield (
            "pain_duration",
            IntegerValue(kind="integer", value=count, unit="calendar_months"),
            False,
            bool(UNCERTAIN.search(text)),
        )
    if "guidance_modality" in allowed and re.search(
        r"\b(?:guidance|imaging|fluoroscopy)\b", text, re.I
    ):
        modality = re.search(
            r"\b(fluoroscopy|CT|freehand|without imaging|ultrasound)\b", text, re.I
        )
        if modality:
            observed = modality.group().lower()
            if observed in {"freehand", "without imaging"}:
                observed = "none"
            yield "guidance_modality", TextValue(kind="text", value=observed), False, False
    if "lumbar_levels_count" in allowed:
        levels = {match.group().replace(" ", "").upper() for match in LEVEL.finditer(text)}
        if levels:
            yield (
                "lumbar_levels_count",
                IntegerValue(kind="integer", value=len(levels), unit="levels"),
                False,
                False,
            )
    for key in allowed & {"relief_bps", "ablation_relief_bps"}:
        for score, negated, hedged in _relief(text):
            yield key, score, negated, hedged


def extract_baseline(
    episode: Episode,
    requirement: Requirement,
    windows: Sequence[Window],
) -> ExtractionBatch:
    facts = []
    for source in windows:
        if not source.matches_snapshot(episode):
            continue
        quote = source.text.strip()
        reference = source.reference(quote)
        if reference is None or not reference.matches(source.document, episode):
            continue
        context = evidence_context(quote)
        if context.subject_scope != "patient":
            continue
        for key, value, negated, hedged in values_for_text(quote, set(requirement.fact_keys)):
            facts.append(
                FactCandidate.model_validate(
                    {
                        "fact_key": key,
                        "value": value,
                        "provenance": reference,
                        "context": context,
                        "effective_date": None,
                        "negated": negated,
                        "hedged": hedged,
                    }
                )
            )
    return ExtractionBatch(
        episode_id=episode.episode_id,
        requirement_id=requirement.requirement_id,
        facts=tuple(facts[:100]),
        abstain_reason=None if facts else "no_evidence",
    )
