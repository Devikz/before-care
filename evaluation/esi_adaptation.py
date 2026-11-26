"""Compare an isolated ESI source adapter with the fixed facet rules on paired synthetic cases."""

from __future__ import annotations

import argparse
import json
import re
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from time import perf_counter

from esi_transfer import MANIFEST, ROOT, Result, baseline, digest, file_manifest, load_cases, score

from before_care.core.predicates import Evidence, assess_requirement
from before_care.evidence import (
    AtomicFact,
    BooleanValue,
    EvidenceAcknowledgement,
    EvidenceVerification,
    ExtractionTrace,
    FactCandidate,
    FactValue,
    IntegerValue,
    RangeValue,
    TextValue,
    VerificationVerdict,
)
from before_care.extraction.baseline import WORDS, evidence_context
from before_care.extraction.benchmark import Target, match_count, retrieval_rank
from before_care.extraction.evaluation import Score, paired_f1_interval
from before_care.extraction.retrieval import query_terms, retrieve, scoped_windows
from before_care.policy_contracts import RequirementStatus

TRACE = ExtractionTrace(
    extractor_id="ESI-ADAPTATION",
    extractor_version="ESI-RULES-1",
    prompt_version=None,
    model_sha256=None,
)
NUMBERS = r"(?:\d{1,3}|zero|one|two|three|four|five|six|seven|eight|nine)"
SPAN = rf"(?P<first>{NUMBERS})(?:\s*(?:to|[\u2013-])\s*(?P<second>{NUMBERS}))?"
DURATION = re.compile(rf"\b{SPAN}\s+(?P<unit>days?|weeks?)\b", re.I)
SESSIONS = re.compile(rf"\b{SPAN}\s+(?:prior\s+)?(?:lumbar\s+)?sessions?\b", re.I)
PERCENT = r"\d{1,3}(?:\.\d{1,2})?"
RESPONSE = re.compile(
    rf"\b(?P<first>{PERCENT})(?:\s*%?\s*(?:to|[\u2013-])\s*(?P<second>{PERCENT}))?"
    r"\s*(?:%|percent)\s*(?:pain\s+)?(?:relief|improvement)\b",
    re.I,
)
OTHER = re.compile(r"\b(?:different patient|other patient|unrelated|cervical|thoracic)\b", re.I)
FUTURE_OBSERVATION = re.compile(
    r"\b(?:expected|estimate[sd]?|projected|hypothetical|anticipated|if|would|will)\b", re.I
)


def _search(pattern: str, text: str) -> bool:
    return re.search(pattern, text, re.I) is not None


def _count(word: str) -> int:
    return int(word) if word.isdecimal() else {"zero": 0, **WORDS}[word.lower()]


def _quantity(
    match: re.Match[str], unit: str, to_integer: Callable[[str], int]
) -> FactValue | None:
    first = to_integer(match["first"])
    second = match["second"]
    if second is None:
        return IntegerValue(kind="integer", value=first, unit=unit)
    upper = to_integer(second)
    if first <= upper:
        return RangeValue(kind="range", lower=first, upper=upper, unit=unit)
    return None


def _imaging(text: str) -> FactValue | None:
    if not (
        _search(r"\b(?:imaging|MRI|CT)\b", text)
        and _search(r"\b(?:lumbar|lumbosacral|radicular|nerve root)\b", text)
    ):
        return None
    if _search(
        r"\b(?:discordant|does not (?:correlate|match|explain)|no concordance|unmatched)\b", text
    ):
        return BooleanValue(kind="boolean", value=False)
    if _search(r"\b(?:concordant|correlates?|matches?|consistent with)\b", text):
        return BooleanValue(kind="boolean", value=True)
    return None


def _duration(text: str) -> FactValue | None:
    mentioned = _search(r"\b(?:pain|symptoms?|radicular)\b", text)
    negated = _search(r"\b(?:denies|no|without) (?:current )?(?:pain|symptoms?)\b", text)
    if mentioned and not negated and (match := DURATION.search(text)):
        multiplier = 7 if match["unit"].lower().startswith("week") else 1
        return _quantity(match, "days", lambda word: _count(word) * multiplier)
    return None


def _instrument(text: str) -> FactValue | None:
    if not _search(r"\b(?:baseline|pretreatment)\b", text):
        return None
    if _search(
        r"\b(?:no baseline (?:pain |functional )?(?:measure|scale|score)|"
        r"baseline (?:measure|score|scale) (?:is |was )?(?:absent|missing|not recorded))\b",
        text,
    ):
        return BooleanValue(kind="boolean", value=False)
    if _search(
        r"\b(?:NRS|VAS|ODI|visual analog scale|numeric rating scale|Oswestry)\b", text
    ) and _search(r"\b(?:recorded|documents?|documented|rated|score)\b", text):
        return BooleanValue(kind="boolean", value=True)
    return None


def _guidance(text: str) -> FactValue | None:
    if not _search(r"\b(?:order|request|plan)\b", text) or not _search(
        r"\b(?:guidance|guided|fluoroscopy|freehand)\b", text
    ):
        return None
    modalities = re.findall(
        r"\b(?:CT|fluoroscopy|ultrasound|freehand|without imaging)\b", text, re.I
    )
    negated = _search(r"\b(?:without|no) (?:CT|fluoroscopy|ultrasound)\b", text)
    if len(modalities) == 1 and not negated:
        observed = modalities[0].lower()
        modality = "none" if observed in {"freehand", "without imaging"} else observed
        return TextValue(kind="text", value=modality)
    return None


def _sessions(text: str) -> FactValue | None:
    if (
        _search(r"\b(?:reconciled|audited|verified)\b", text)
        and _search(r"\b(?:rolling year|12 months|twelve months|past year)\b", text)
        and (match := SESSIONS.search(text))
    ):
        return _quantity(match, "units", _count)
    return None


def _response(text: str) -> FactValue | None:
    if (
        _search(r"\b(?:after|following)\b", text)
        and _search(r"\b(?:prior|previous|completed)\b", text)
        and _search(r"\b(?:lumbar)\b.*\b(?:injection|procedure|ESI)\b", text)
        and not _search(r"\b(?:denies|denied|never|did not)\b", text)
        and (match := RESPONSE.search(text))
        and all(Decimal(value) <= 100 for value in match.groups() if value is not None)
    ):
        return _quantity(match, "basis_points", lambda word: int(Decimal(word) * 100))
    return None


PARSERS = {
    "esi_radiology_correlates": _imaging,
    "pain_duration": _duration,
    "baseline_pain_measure_documented": _instrument,
    "guidance_modality": _guidance,
    "esi_prior_region_sessions": _sessions,
    "esi_repeat_relief": _response,
}


def adapt(target: Target) -> Result:
    began = perf_counter()
    episode, rule = target.episode, target.requirement
    windows = retrieve(scoped_windows(episode, target.documents, rule), query_terms(rule))
    facts: list[AtomicFact] = []
    for window in windows:
        quote = window.text.strip()
        source = window.reference(quote)
        context = evidence_context(quote)
        if (
            not window.matches_snapshot(episode)
            or source is None
            or not source.matches(window.document, episode)
            or context.subject_scope != "patient"
            or OTHER.search(quote)
            or FUTURE_OBSERVATION.search(quote)
        ):
            continue
        for key in rule.fact_keys:
            if not (parse := PARSERS.get(key)) or (value := parse(quote)) is None:
                continue
            uncertain = not isinstance(value, RangeValue) and _search(
                r"\b(?:about|roughly|maybe|possibly|uncertain)\b", quote
            )
            verified = EvidenceVerification(
                verdict=(
                    VerificationVerdict.AMBIGUOUS if uncertain else VerificationVerdict.SUPPORTED
                ),
                reason="uncertain_observation" if uncertain else "esi_source_rule_match",
                verifier_version="ESI-CONTEXT-1",
                verified_at=episode.index_time,
            )
            acknowledgement = None
            if verified.verdict is VerificationVerdict.SUPPORTED:
                acknowledgement = EvidenceAcknowledgement(
                    actor_id="OFFLINE-ESI-REVIEW", acknowledged_at=episode.index_time
                )
            facts.append(
                AtomicFact(
                    fact_id=f"ESI-ADAPTED-{len(facts) + 1:03d}",
                    episode_id=episode.episode_id,
                    candidate=FactCandidate(
                        fact_key=key,
                        value=value,
                        effective_date=None,
                        provenance=source,
                        context=context,
                        negated=False,
                        hedged=uncertain,
                    ),
                    extraction=TRACE,
                    verification=verified,
                    acknowledgement=acknowledgement,
                )
            )
    status = assess_requirement(rule, Evidence(episode, tuple(facts))).finding.status
    hits = sum(retrieval_rank(windows, row.source) is not None for row in target.gold)
    return status, [fact.candidate for fact in facts], hits, (perf_counter() - began) * 1000


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-development", action="store_true")
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/research/esi-adaptation")
    args = parser.parse_args()
    manifest = file_manifest()
    if args.verify_development:
        cases = load_cases("development", manifest)
        for target in cases:
            status, facts, hits, _ = adapt(target)
            if (
                status != target.gold_status
                or match_count(facts, target.gold, "value") != len(target.gold)
                or hits != len(facts)
            ):
                raise ValueError(
                    f"ESI adaptation development smoke failed for {target.requirement.label}"
                )
        print(f"Passed {len(cases)} ESI adaptation development targets.")
        return
    cases = load_cases("adaptation", manifest)
    args.output.mkdir(parents=True, exist_ok=True)
    rows_by_arm, summaries, scores_by_arm = {}, {}, {}
    for label, evaluate in (("facet", baseline), ("adapted", adapt)):
        rows, summaries[label] = score(cases, evaluate)
        rows_by_arm[label] = rows
        scores_by_arm[label] = [
            Score(
                target.episode.patient_id,
                target.gold_status,
                RequirementStatus(row["predicted_status"]),
            )
            for target, row in zip(cases, rows, strict=True)
        ]
    raw = args.output / "adaptation-rows.json"
    raw.write_text(json.dumps(rows_by_arm, indent=2) + "\n")
    result = {
        "cases": len(cases),
        "design_sha256": digest(MANIFEST),
        "adapter_sha256": digest(Path(__file__)),
        "raw_sha256": digest(raw),
        "arms": summaries,
        "paired_macro_f1": paired_f1_interval(scores_by_arm["adapted"], scores_by_arm["facet"]),
    }
    (args.output / "adaptation-summary.json").write_text(json.dumps(result, indent=2) + "\n")
    print(f"Scored both arms on {len(cases)} separate adaptation cases.")


if __name__ == "__main__":
    main()
