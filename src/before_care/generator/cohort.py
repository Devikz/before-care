"""Generate the independent latent, documentation and payer/operations layers."""

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from random import Random
from typing import Annotated, Literal

from pydantic import Field

from before_care.contracts import Contract
from before_care.core.coverage import ResolvedCoverage, load_demo_catalogs, resolve_coverage
from before_care.core.predicates import evaluate_readiness
from before_care.episodes import CoverageRecord, Episode
from before_care.evidence import AtomicFact, SourceDocument, TextReference, text_sha256

GENERATOR_VERSION = "1.1"
DEFAULT_SEED = 20261124
DEFAULT_COUNT = 400
ROOT = Path(__file__).resolve().parents[3]


class Background(Contract):
    age: Annotated[int, Field(strict=True, ge=18, le=110)]
    gender: Literal["female", "male", "other", "unknown"]


class BackgroundPool(Contract):
    schema_version: Literal[1]
    provenance: Literal["synthea_v3.4.0_sanitized"]
    generator_seed: int
    source_sha256: str
    records: Annotated[tuple[Background, ...], Field(min_length=1)]


@dataclass(frozen=True)
class Regime:
    label: str
    start: date
    documentation_prob: int
    template_families: tuple[str, str]


REGIMES = (
    Regime("simulation_development", date(2025, 8, 1), 91, ("intake_check", "intake_summary")),
    Regime("simulation_validation", date(2026, 1, 1), 84, ("referral_form", "staff_handoff")),
    Regime("simulation_stress", date(2026, 6, 1), 75, ("review_memo", "followup_letter")),
)

TEMPLATE_PREFIX = {
    "intake_check": "Intake",
    "intake_summary": "Clinic summary",
    "referral_form": "Referral record",
    "staff_handoff": "Specialist handoff",
    "review_memo": "Chart review",
    "followup_letter": "Follow-up correspondence",
}


@dataclass(frozen=True)
class Latent:
    age: int
    gender: str
    pain_months: int
    moderate_axial: bool
    functional_limitation: bool
    prior_care_failed: bool
    radiculopathy_absent: bool
    alternate_cause_absent: bool
    block_one_pre_tenths: int
    block_one_post_tenths: int
    block_two_pre_tenths: int
    block_two_post_tenths: int
    block_one_relief_bps: int
    block_two_relief_bps: int
    distinct_levels: int
    functional_odi_score: int
    conservative_care_days_ago: int
    prior_ablation_days_ago: int | None
    block_one_days_ago: int
    block_two_days_ago: int


@dataclass(frozen=True)
class Statement:
    key: str
    value: bool | int | str | date | tuple[int, int]
    text: str
    unit: str | None = None
    event_id: str | None = None
    event_day: date | None = None
    hedged: bool = False

    def value_json(self) -> dict[str, object]:
        if isinstance(self.value, bool):
            return {"kind": "boolean", "value": self.value}
        if isinstance(self.value, tuple):
            return {
                "kind": "range",
                "lower": self.value[0],
                "upper": self.value[1],
                "unit": self.unit,
            }
        if isinstance(self.value, int):
            return {"kind": "integer", "value": self.value, "unit": self.unit}
        if isinstance(self.value, date):
            return {"kind": "date", "value": self.value.isoformat()}
        return {"kind": "text", "value": self.value}


@dataclass(frozen=True)
class GeneratedCase:
    episode: Episode
    coverage: CoverageRecord
    patient: dict[str, object]
    split: str
    template_family: str
    latent: Latent
    documents: tuple[SourceDocument, ...]
    facts: tuple[AtomicFact, ...]
    policy_version: str
    statuses: dict[str, str]
    operations: dict[str, object]


def rng(seed: int, label: str, sequence: int) -> Random:
    seed_bytes = sha256(f"{seed}:{label}:{sequence}".encode()).digest()
    return Random(int.from_bytes(seed_bytes[:16], "big"))


def select_regime(sequence: int, count: int) -> Regime:
    # Every generated cohort has disjoint regimes. The sealed manual test is separate.
    index = sequence % 10
    if count < 10:
        return REGIMES[sequence % len(REGIMES)]
    return REGIMES[0 if index < 6 else 1 if index < 8 else 2]


def draw_latent(random: Random, pool: Sequence[Background]) -> Latent:
    background = (
        random.choice(pool)
        if pool
        else Background(
            age=random.randint(45, 78),
            gender=random.choice(("female", "male", "unknown")),
        )
    )

    def possible(percent: int) -> bool:
        return random.randrange(100) < percent

    first_pre, second_pre = random.randint(55, 100), random.randint(55, 100)
    first_post = round(first_pre * random.uniform(0.02, 0.36))
    second_post = round(second_pre * random.uniform(0.02, 0.39))

    def relief(before: int, after: int) -> int:
        return (10000 * (before - after) + before // 2) // before

    return Latent(
        background.age,
        background.gender,
        random.randrange(1, 20),
        possible(96),
        possible(94),
        possible(92),
        possible(97),
        possible(95),
        first_pre,
        first_post,
        second_pre,
        second_post,
        relief(first_pre, first_post),
        relief(second_pre, second_post),
        random.choice((1, 1, 1, 1, 2)),
        random.randint(13, 37),
        random.randint(7, 75),
        random.randint(45, 330) if possible(8) else None,
        random.randint(28, 65),
        random.randint(10, 22),
    )


def _assertion(key: str, supported: bool, yes: str, no: str) -> Statement:
    return Statement(key, supported, yes if supported else no)


def _relief(value: int, identifier: str, day: date, random: Random) -> Statement:
    place = "first block" if identifier.endswith("A") else "second block"
    choice = random.randrange(100)
    if choice < 16:
        low, upper = max(0, value - 800), min(10000, value + 800)
        return Statement(
            "relief_bps",
            (low, upper),
            f"Patient recalls {low / 100:g}% to {upper / 100:g}% relief after the {place}.",
            "basis_points",
            identifier,
            day,
            True,
        )
    return Statement(
        "relief_bps",
        value,
        f"The completed {place} diary records {value / 100:g}% index-pain relief.",
        "basis_points",
        identifier,
        day,
    )


def _block(
    identifier: str,
    day: date,
    relief: int,
    scores: tuple[int, int],
    is_first: bool,
    random: Random,
) -> tuple[Statement, ...]:
    place = "first" if is_first else "second"
    base = (
        ("diagnostic_session", f"The {place} diagnostic session was performed."),
        ("first_block_matches_target", f"The {place} block was at the requested lumbar target."),
        ("duration_consistent", f"The {place} diary records anesthetic-consistent duration."),
        ("same_diagnostic_pain_scale", f"The {place} diagnostic ratings both use NRS."),
        ("qualifying_block", f"The procedure review recognizes the {place} linked block."),
    )
    return (
        *(Statement(key, True, text, event_id=identifier, event_day=day) for key, text in base),
        Statement(
            "is_first_diagnostic_block",
            is_first,
            f"This was the {place} block in the documented sequence.",
            event_id=identifier,
            event_day=day,
        ),
        _relief(relief, identifier, day, random),
        Statement(
            "index_pain_pre",
            scores[0],
            f"Before the {place} block, index NRS measured {scores[0] / 10:g} out of 10.",
            "score_tenths",
            identifier,
            day,
        ),
        Statement(
            "index_pain_post",
            scores[1],
            f"After the {place} block, index NRS measured {scores[1] / 10:g} out of 10.",
            "score_tenths",
            identifier,
            day,
        ),
    )


def draft_statements(latent: Latent, phase: str, cutoff: date, random: Random) -> list[Statement]:
    care_end = cutoff - timedelta(days=latent.conservative_care_days_ago)
    base = [
        _assertion(
            "moderate_axial_lumbar_pain",
            latent.moderate_axial,
            "Documented lumbar pain is moderate and predominantly axial.",
            "Documented lumbar pain is mild at this review.",
        ),
        _assertion(
            "functional_deficit_documented",
            latent.functional_limitation,
            "ODI assessment records a limit in prolonged standing.",
            "ODI assessment records normal usual activity.",
        ),
        Statement(
            "pain_duration",
            latent.pain_months,
            f"Symptoms span {latent.pain_months} months.",
            "calendar_months",
        ),
        _assertion(
            "conservative_care_failed",
            latent.prior_care_failed,
            "Index pain persisted despite the completed exercise program.",
            "The completed exercise program resolved the index pain.",
        ),
        _assertion(
            "no_untreated_radiculopathy",
            latent.radiculopathy_absent,
            "Review finds no untreated radiculopathy.",
            "Current assessment identifies untreated radiculopathy.",
        ),
        Statement(
            "no_neurogenic_claudication", True, "Clinician records no neurogenic claudication."
        ),
        _assertion(
            "alternative_cause_absent",
            latent.alternate_cause_absent,
            "Imaging and assessment find no alternate explanation.",
            "The assessment identifies a different cause of the complaint.",
        ),
        Statement("baseline_pain_measure_documented", True, "The baseline index measure uses NRS."),
        Statement(
            "baseline_disability_documented", True, "The baseline disability measure uses ODI."
        ),
        Statement(
            "baseline_odi_score",
            latent.functional_odi_score,
            f"The baseline ODI raw score is {latent.functional_odi_score} of 50.",
            "units",
        ),
        Statement(
            "conservative_care_end",
            care_end,
            f"The exercise program ended {care_end.isoformat()}.",
        ),
        Statement("guidance_modality", "fluoroscopy", "The facility order specifies fluoroscopy."),
        Statement("regions_count", 1, "The request concerns only the lumbar region.", "units"),
        Statement(
            "lumbar_levels_count",
            latent.distinct_levels,
            f"The request documents {latent.distinct_levels} distinct levels.",
            "levels",
        ),
        Statement(
            "provider_credential_verified", True, "The facility verified the provider roster."
        ),
        Statement("case_exception_present", False, "The encounter review records no exceptions."),
    ]
    if phase.startswith("diagnostic"):
        base.extend(
            [
                Statement("diagnostic_intent", True, "This requested block is diagnostic."),
                Statement(
                    "ablation_pathway_considered", True, "The order records the downstream pathway."
                ),
                Statement(
                    "diagnostic_history_complete", True, "Regional diagnostic history was checked."
                ),
            ]
        )
    if phase == "diagnostic_initial":
        base.append(
            Statement(
                "diagnostic_measure_comparison_required",
                False,
                "This is the initial block and has no prior paired rating.",
            )
        )
    else:
        earlier = cutoff - timedelta(days=latent.block_one_days_ago)
        base.append(
            Statement(
                "same_diagnostic_pain_scale",
                True,
                "The historical assessments use the same NRS instrument.",
            )
        )
        base.extend(
            _block(
                "MBB-A",
                earlier,
                latent.block_one_relief_bps,
                (latent.block_one_pre_tenths, latent.block_one_post_tenths),
                True,
                random,
            )
        )
        base.extend(
            (
                Statement(
                    "initial_block_date",
                    earlier,
                    f"The first matching block was performed on {earlier.isoformat()}.",
                    event_id="MBB-A",
                    event_day=earlier,
                ),
                Statement(
                    "first_block_record_complete",
                    True,
                    "The first matching diagnostic procedure has a separate complete record.",
                ),
            )
        )
        if phase == "ablation_initial":
            base.extend(
                _block(
                    "MBB-B",
                    cutoff - timedelta(days=latent.block_two_days_ago),
                    latent.block_two_relief_bps,
                    (latent.block_two_pre_tenths, latent.block_two_post_tenths),
                    False,
                    random,
                )
            )
            base.extend(
                [
                    Statement(
                        "diagnostic_history_complete", True, "Prior block history is reconciled."
                    ),
                    Statement(
                        "ablation_history_complete",
                        True,
                        "The signed regional ablation history was reviewed.",
                    ),
                ]
            )
            if latent.prior_ablation_days_ago is not None:
                day = cutoff - timedelta(days=latent.prior_ablation_days_ago)
                base.append(
                    Statement(
                        "ablation_session",
                        True,
                        f"An earlier regional ablation occurred on {day}.",
                        event_id="RFA-A",
                        event_day=day,
                    )
                )
    return base


def document_facts(
    episode: Episode,
    statements: Sequence[Statement],
    recording: datetime,
    family: str,
    document_index: int,
) -> tuple[SourceDocument, tuple[AtomicFact, ...]]:
    stamp = recording.isoformat()
    title = TEMPLATE_PREFIX[family] + "\n"
    text = title + "\n".join(statement.text for statement in statements)
    checksum = text_sha256(text)
    document_id = f"DOC-{episode.episode_id}-{document_index}"
    document = SourceDocument.model_validate(
        {
            "synthetic": True,
            "identity": {"document_id": document_id, "version": 1, "sha256": checksum},
            "original_sha256": checksum,
            "patient_id": episode.patient_id,
            "episode_id": episode.episode_id,
            "authored_at": stamp,
            "recorded_at": stamp,
            "author_role": "clinician",
            "original_text": text,
        }
    )
    cursor = len(title)
    facts = []
    for sequence, statement in enumerate(statements, 1):
        end = cursor + len(statement.text)
        facts.append(
            AtomicFact.model_validate(
                {
                    "fact_id": f"FACT-{episode.episode_id}-{document_index}-{sequence}",
                    "episode_id": episode.episode_id,
                    "candidate": {
                        "fact_key": statement.key,
                        "value": statement.value_json(),
                        "effective_date": statement.event_day or recording.date(),
                        "context": {
                            "subject_scope": "patient",
                            "event_status": "completed" if statement.event_id else "observed",
                            "event_id": statement.event_id,
                            "laterality": "right",
                            "levels": episode.request.levels,
                        },
                        "provenance": {
                            "kind": "text",
                            "document": document.identity,
                            "char_start": cursor,
                            "char_end": end,
                            "quote": statement.text,
                            "quote_sha256": text_sha256(statement.text),
                        },
                        "negated": False,
                        "hedged": statement.hedged,
                    },
                    "extraction": {
                        "extractor_id": "GENERATOR-GOLD",
                        "extractor_version": "GENERATOR-1",
                        "prompt_version": None,
                        "model_sha256": None,
                    },
                    "verification": {
                        "verdict": "supported",
                        "reason": "generator_gold",
                        "verifier_version": "GENERATOR-1",
                        "verified_at": stamp,
                    },
                    "acknowledgement": {"actor_id": "GENERATOR-REVIEW", "acknowledged_at": stamp},
                }
            )
        )
        cursor = end + 1
    return document, tuple(facts)


def render_documentation(
    episode: Episode,
    latent: Latent,
    regime: Regime,
    family: str,
    random: Random,
) -> tuple[Episode, tuple[SourceDocument, ...], tuple[AtomicFact, ...]]:
    index = episode.index_time
    phase = episode.request.procedure_phase
    assert phase is not None
    candidates = draft_statements(latent, phase.value, index.date(), random)
    visible = [
        statement for statement in candidates if random.randrange(100) < regime.documentation_prob
    ]
    if not visible:
        visible = [candidates[0]]
    if random.randrange(100) < 12:
        visible.append(
            Statement(
                "conservative_care_failed",
                not latent.prior_care_failed,
                (
                    "A separate signed note records that exercise resolved the index pain."
                    if latent.prior_care_failed
                    else "A separate signed note records index pain persisted after exercise."
                ),
            )
        )
    first, facts = document_facts(episode, visible, index - timedelta(days=1), family, 1)
    documents: tuple[SourceDocument, ...] = (first,)
    if random.randrange(100) < 15:
        addendum, _ = document_facts(
            episode,
            (
                Statement(
                    "provider_credential_verified",
                    True,
                    "A later addendum independently confirms credentials.",
                ),
            ),
            index + timedelta(days=2),
            family,
            2,
        )
        documents += (addendum,)
    case = Episode.model_validate(
        {
            **episode.model_dump(mode="python"),
            "documents": tuple(
                document.identity for document in documents if document.recorded_at <= index
            ),
        }
    )
    for fact in facts:
        ref = fact.candidate.provenance
        if not isinstance(ref, TextReference) or not ref.matches(first, case):
            raise ValueError("generated fact does not match its in-snapshot document")
    return case, documents, facts


def simulate_operations(
    episode: Episode,
    documented: int,
    total: int,
    policy_version: str,
    random: Random,
) -> dict[str, object]:
    readiness = documented / total if total else 0.0
    strictness = random.uniform(-0.30, 0.30)
    version_shift = 0.02 if policy_version.startswith("2026") else 0.0
    quality = max(0.02, min(0.98, 0.16 + readiness * 0.66 - strictness - version_shift))
    roll = random.random()
    if roll < quality:
        path, status, resolution = "first_pass", "approved", random.randint(1, 10)
    elif roll < min(0.98, quality + 0.20):
        path, status, resolution = "pend_recovered", "pended", random.randint(7, 22)
    elif random.random() < 0.48:
        path, status, resolution = "denial_recovered", "denied", random.randint(16, 35)
    else:
        path, status, resolution = "unrecovered", "denied", None
    initial_day = resolution if path == "first_pass" else random.randint(1, 10)
    assert initial_day is not None
    if resolution is not None:
        resolution = max(resolution, initial_day)
    appeal = status == "denied" and random.random() < 0.21
    performed = resolution is not None and random.random() < (
        0.96 if path == "first_pass" else 0.85
    )
    paid = performed and random.random() < 0.96
    payer_receipts = random.randint(55000, 90000) if paid else 0
    patient_receipts = random.randint(0, 16000) if paid else 0
    return {
        "episode_id": episode.episode_id,
        "path": path,
        "initial_status": status,
        "policy_outcome_sample": strictness,
        "initial_decision_day": initial_day,
        "initial_nonapproval_14d": status in ("pended", "denied") and initial_day <= 14,
        "authorization_day": resolution,
        "resubmissions": 1 if path in ("pend_recovered", "denial_recovered") and not appeal else 0,
        "appeal_filed": appeal,
        "appeal_overturned": appeal and path == "denial_recovered",
        "delay_days": resolution + 3 if performed and resolution is not None else None,
        "abandoned": not performed,
        "service_performed": performed,
        "claim_status": "paid" if paid else "administrative_mismatch" if performed else "no_claim",
        "claim_adjustment_reason_code": "284" if performed and not paid else None,
        "payer_cents_received": payer_receipts,
        "patient_cents_received": patient_receipts,
        "synthetic": True,
    }


def generate(
    count: int = DEFAULT_COUNT,
    seed: int = DEFAULT_SEED,
    *,
    pool: Sequence[Background] = (),
    operations_seed: int | None = None,
) -> tuple[GeneratedCase, ...]:
    if type(count) is not int or not 1 <= count <= 5000:
        raise ValueError("count must be an integer from 1 through 5000")
    scope, benefits, policies = load_demo_catalogs()
    cohort = []
    for i in range(count):
        regime = select_regime(i, count)
        identity = sha256(f"{seed}:identity:{i}".encode()).hexdigest()[:12].upper()
        demographics = rng(seed, "latent", i)
        latent = draw_latent(demographics, pool)
        documentation = rng(seed, "documentation", i)
        template = rng(seed, "template", i).choice(regime.template_families)
        day = regime.start + timedelta(days=demographics.randrange(21))
        index = datetime(day.year, day.month, day.day, 18, tzinfo=UTC)
        phase = demographics.choice(
            ("diagnostic_initial", "diagnostic_confirmatory", "ablation_initial")
        )
        plan = demographics.choice(benefits.variants)
        patient_id, episode_id = f"SYN-GEN-{identity}", f"GEN-CASE-{identity}"
        appointment = (index + timedelta(days=7)).date()
        levels = ("L4-L5",) if latent.distinct_levels == 1 else ("L3-L4", "L4-L5")
        episode = Episode.model_validate(
            {
                "synthetic": True,
                "episode_id": episode_id,
                "patient_id": patient_id,
                "index_time": index,
                "coverage_id": f"GEN-COVERAGE-{identity}",
                "request": {
                    "request_id": f"GEN-ORDER-{identity}",
                    "ordered_at": index - timedelta(days=2),
                    "intended_date": appointment,
                    "service_id": "PROC-LUMBAR-RFA"
                    if phase == "ablation_initial"
                    else "PROC-LUMBAR-MBB",
                    "procedure_phase": phase,
                    "site": "hospital_outpatient",
                    "jurisdiction": "US-NY-JK",
                    "laterality": "right",
                    "levels": levels,
                    "clinician_urgency": "routine",
                    "units": len(levels),
                    "rendering_provider_id": "SYN-FACILITY-1",
                },
            }
        )
        coverage = CoverageRecord.model_validate(
            {
                "synthetic": True,
                "coverage_id": episode.coverage_id,
                "patient_id": patient_id,
                "payer_id": benefits.payer_id,
                "plan_id": plan.plan_id,
                "jurisdiction": "US-NY-JK",
                "effective_from": "2025-07-17",
            }
        )
        resolved = resolve_coverage(episode, [coverage], [scope], [benefits], policies)
        if not isinstance(resolved, ResolvedCoverage):
            raise ValueError("generator produced an out-of-registry synthetic service")
        case, documents, facts = render_documentation(
            episode, latent, regime, template, documentation
        )
        score = evaluate_readiness(case, resolved.policy, facts)
        behavior = rng(seed if operations_seed is None else operations_seed, "operations", i)
        operations = simulate_operations(
            case, score.met_count, score.applicable_count, resolved.policy.version, behavior
        )
        cohort.append(
            GeneratedCase(
                episode=case,
                coverage=coverage,
                patient={
                    "patient_id": patient_id,
                    "synthetic": True,
                    "age": latent.age,
                    "gender": latent.gender,
                    "birth_year": day.year - latent.age,
                },
                split=regime.label,
                template_family=template,
                latent=latent,
                documents=documents,
                facts=facts,
                policy_version=resolved.policy.version,
                statuses={
                    result.requirement_id: result.finding.status for result in score.requirements
                },
                operations=operations,
            )
        )
    return tuple(cohort)


def latent_row(case: GeneratedCase) -> dict[str, object]:
    return {"episode_id": case.episode.episode_id, **asdict(case.latent)}


def load_background(path: Path | None) -> tuple[Background, ...]:
    return () if path is None else BackgroundPool.model_validate_json(path.read_bytes()).records


def canonical_line(data: object) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
