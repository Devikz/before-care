"""Build deterministic browser-safe replays from the local policy and mock payer."""

import argparse
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from before_care.core.authorization import DraftPayload, payload_sha256
from before_care.core.coverage import ResolvedCoverage, load_demo_catalogs, resolve_coverage
from before_care.core.finance import assumption_sha256
from before_care.core.predicates import Readiness, evaluate_readiness
from before_care.episodes import CoverageRecord, Episode
from before_care.evidence import AtomicFact, SourceDocument, TextReference, text_sha256
from before_care.finance_contracts import FinanceAssumptionSet
from before_care.mock_payer.gateway import MockPayer, Scenario
from before_care.services.authorization import make_draft_basis

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "frontend/src/data/replays.json"
INDEX = "2026-11-12T15:00:00Z"
INTENDED = "2026-11-19"


@dataclass(frozen=True)
class SeedFact:
    key: str
    value: bool | str | int | date | tuple[int, int]
    sentence: str
    unit: str | None = None
    event: str | None = None
    day: str = "2026-11-08"


def value_for(seed: SeedFact) -> dict[str, object]:
    value = seed.value
    if isinstance(value, bool):
        return {"kind": "boolean", "value": value}
    if isinstance(value, date):
        return {"kind": "date", "value": value.isoformat()}
    if isinstance(value, tuple):
        return {"kind": "range", "lower": value[0], "upper": value[1], "unit": seed.unit}
    if isinstance(value, int):
        return {"kind": "integer", "value": value, "unit": seed.unit}
    return {"kind": "text", "value": value}


BASE = (
    SeedFact(
        "moderate_axial_lumbar_pain", True, "The current lumbar symptoms are moderate and axial."
    ),
    SeedFact("functional_deficit_documented", True, "The ODI entry documents difficulty standing."),
    SeedFact(
        "pain_duration", 5, "The same symptom has persisted for five months.", "calendar_months"
    ),
    SeedFact(
        "conservative_care_failed", True, "The tolerated exercise course gave no lasting relief."
    ),
    SeedFact("no_untreated_radiculopathy", True, "Review finds no untreated radiculopathy."),
    SeedFact("no_neurogenic_claudication", True, "Review finds no neurogenic claudication."),
    SeedFact(
        "alternative_cause_absent", True, "Exam and imaging identify no competing explanation."
    ),
    SeedFact(
        "baseline_pain_measure_documented", True, "Index pain is documented with the NRS scale."
    ),
    SeedFact(
        "diagnostic_measure_comparison_required",
        False,
        "Requested workup has no prior rating pair to compare.",
    ),
    SeedFact(
        "disability_baseline_required",
        False,
        "No additional baseline disability assessment is due for this review.",
    ),
    SeedFact("guidance_modality", "fluoroscopy", "Requested facility procedure uses fluoroscopy."),
    SeedFact("regions_count", 1, "The plan names the lumbar region alone.", "units"),
    SeedFact("lumbar_levels_count", 1, "The requested target is right L4-L5 only.", "levels"),
    SeedFact(
        "provider_credential_verified", True, "Facility roster confirms outpatient credentials."
    ),
    SeedFact(
        "case_exception_present",
        False,
        "The intake review records no additional procedure circumstances.",
    ),
)
DIAGNOSTIC = (
    SeedFact("diagnostic_intent", True, "The requested medial branch block is diagnostic."),
    SeedFact(
        "ablation_pathway_considered", True, "The original order documents the downstream pathway."
    ),
    SeedFact("diagnostic_history_complete", True, "The regional diagnostic history is reconciled."),
)
ABLATION = (
    SeedFact(
        "ablation_history_complete",
        True,
        "The reconciled regional history shows no prior ablation.",
    ),
)


def block(
    identifier: str, day: str, relief: int | tuple[int, int], quote: str
) -> tuple[SeedFact, ...]:
    common = (identifier, day)
    scope = f"{identifier} at right L4-L5"
    rows = (
        ("diagnostic_session", True, f"{scope} was completed.", None),
        ("first_block_matches_target", True, f"{scope} matches the current target.", None),
        (
            "duration_consistent",
            True,
            f"{scope} recorded duration consistent with the agent.",
            None,
        ),
        ("same_diagnostic_pain_scale", True, f"{scope} used NRS both times.", None),
        (
            "qualifying_block",
            True,
            f"The procedural review linked {scope} to the qualifying workup.",
            None,
        ),
        ("relief_bps", relief, quote, "basis_points"),
    )
    return tuple(
        SeedFact(key, value, sentence, unit, *common) for key, value, sentence, unit in rows
    )


def snapshot(
    episode: Episode,
    rows: Sequence[SeedFact],
    *,
    version: int,
    suffix: str = "",
) -> tuple[Episode, tuple[AtomicFact, ...], list[dict[str, object]]]:
    note = "\n".join(row.sentence for row in rows)
    digest = text_sha256(note)
    document = SourceDocument.model_validate(
        {
            "synthetic": True,
            "identity": {
                "document_id": f"DOC-{episode.episode_id}{suffix}",
                "version": version,
                "sha256": digest,
            },
            "original_sha256": digest,
            "patient_id": episode.patient_id,
            "episode_id": episode.episode_id,
            "authored_at": "2026-11-10T13:00:00Z",
            "recorded_at": "2026-11-10T16:00:00Z",
            "original_text": note,
            "author_role": "clinician",
        }
    )
    inputs = episode.model_dump(mode="json")
    inputs["documents"].append(document.identity.model_dump(mode="json"))
    before = Episode.model_validate(inputs)
    facts = []
    proofs = []
    cursor = 0
    for i, row in enumerate(rows, 1):
        end = cursor + len(row.sentence)
        provenance = {
            "kind": "text",
            "document": document.identity,
            "char_start": cursor,
            "char_end": end,
            "quote": row.sentence,
            "quote_sha256": text_sha256(row.sentence),
        }
        fact = AtomicFact.model_validate(
            {
                "fact_id": f"FACT-{episode.episode_id}{suffix}-{i:03}",
                "episode_id": episode.episode_id,
                "candidate": {
                    "fact_key": row.key,
                    "value": value_for(row),
                    "effective_date": row.day,
                    "provenance": provenance,
                    "context": {
                        "subject_scope": "patient",
                        "event_status": "completed" if row.event else "observed",
                        "event_id": row.event,
                        "laterality": "right",
                        "levels": ["L4-L5"],
                    },
                    "negated": False,
                    "hedged": isinstance(row.value, tuple),
                },
                "extraction": {
                    "extractor_id": "REPLAY-FIXTURE",
                    "extractor_version": "REPLAY-FIXTURE-1",
                    "prompt_version": None,
                    "model_sha256": None,
                },
                "verification": {
                    "verdict": "supported",
                    "reason": "curated_fixture",
                    "verifier_version": "REPLAY-FIXTURE-1",
                    "verified_at": "2026-11-12T14:00:00Z",
                },
                "acknowledgement": {"actor_id": "REPLAY-REVIEWER", "acknowledged_at": INDEX},
            }
        )
        candidate = fact.candidate.provenance
        if not isinstance(candidate, TextReference) or not candidate.matches(document, before):
            raise ValueError("curated evidence failed its document binding")
        facts.append(fact)
        proofs.append(
            {"id": fact.fact_id, "key": row.key, "quote": row.sentence, "start": cursor, "end": end}
        )
        cursor = end + 1
    return (
        before,
        tuple(facts),
        [
            {
                "documentId": document.identity.document_id,
                "version": version,
                "text": note,
                "recorded": "2026-11-10",
                "authorRole": "Clinician",
                "facts": proofs,
            }
        ],
    )


def present(readiness: Readiness, documents: list[dict[str, object]]) -> dict[str, object]:
    return {
        "route": readiness.route,
        "met": readiness.met_count,
        "total": readiness.applicable_count,
        "basisPoints": readiness.score_basis_points,
        "documents": documents,
        "requirements": [
            {
                "id": row.requirement_id,
                "label": row.label,
                "status": row.finding.status,
                "evidenceIds": row.finding.fact_ids,
                "manual": row.manual_review,
            }
            for row in readiness.requirements
        ],
    }


@dataclass(frozen=True)
class ReplaySpec:
    case_id: str
    title: str
    phase: str
    urgency: str
    variant: str
    focus: str
    plan: int | None = 0
    units: int = 1
    site: str = "hospital_outpatient"
    reason: str | None = None
    omit: str | None = None
    replacement: SeedFact | None = None
    payer: Scenario = Scenario.APPROVE
    authorization_day: date | None = None


CASES = (
    ReplaySpec(
        "BC-1024", "Documentation gap", "ablation_initial", "routine", "ambiguous", "FCT-13"
    ),
    ReplaySpec(
        "BC-1027", "Complete documentation", "diagnostic_initial", "routine", "ready", "FCT-09"
    ),
    ReplaySpec(
        "BC-1031",
        "Clinician escalation",
        "diagnostic_initial",
        "expedited",
        "manual",
        "FCT-01",
        reason="The clinician-set expedited request remains on the manual pathway.",
    ),
    ReplaySpec(
        "BC-1036", "Claim reconciliation", "diagnostic_initial", "routine", "claim", "FCT-08"
    ),
    ReplaySpec(
        "BC-1040",
        "Urgent clinical review",
        "diagnostic_initial",
        "urgent",
        "manual",
        "FCT-01",
        reason="Urgent clinician review takes priority over authorization processing.",
    ),
    ReplaySpec(
        "BC-1042",
        "Office setting",
        "diagnostic_initial",
        "routine",
        "manual",
        "FCT-01",
        site="office",
        reason="This fictional policy is scoped to hospital outpatient cases.",
    ),
    ReplaySpec(
        "BC-1044",
        "Unverified benefit",
        "diagnostic_initial",
        "routine",
        "manual",
        "FCT-01",
        plan=None,
        reason="The recorded plan requires manual benefit verification.",
    ),
    ReplaySpec(
        "BC-1046",
        "Duration below threshold",
        "diagnostic_initial",
        "routine",
        "gap",
        "FCT-02",
        replacement=SeedFact(
            "pain_duration", 2, "Pain has persisted for two months.", "calendar_months"
        ),
    ),
    ReplaySpec(
        "BC-1048",
        "Care response missing",
        "diagnostic_initial",
        "routine",
        "gap",
        "FCT-03",
        omit="conservative_care_failed",
    ),
    ReplaySpec(
        "BC-1050",
        "Guidance discrepancy",
        "diagnostic_initial",
        "routine",
        "gap",
        "FCT-07",
        replacement=SeedFact(
            "guidance_modality", "ultrasound", "The planned block uses ultrasound guidance."
        ),
    ),
    ReplaySpec(
        "BC-1052",
        "Information requested",
        "diagnostic_initial",
        "routine",
        "ready",
        "FCT-09",
        payer=Scenario.PEND,
    ),
    ReplaySpec(
        "BC-1054",
        "Administrative denial",
        "diagnostic_initial",
        "routine",
        "ready",
        "FCT-09",
        payer=Scenario.DENY,
    ),
    ReplaySpec(
        "BC-1056", "Coinsurance plan", "diagnostic_initial", "routine", "ready", "FCT-09", plan=1
    ),
    ReplaySpec(
        "BC-1058",
        "Two-unit reconciliation",
        "diagnostic_initial",
        "routine",
        "claim",
        "FCT-08",
        plan=1,
        units=2,
        replacement=SeedFact(
            "lumbar_levels_count", 2, "The requested targets are right L3-L4 and L4-L5.", "levels"
        ),
    ),
    ReplaySpec(
        "BC-1060",
        "Confirmatory block",
        "diagnostic_confirmatory",
        "routine",
        "ready",
        "FCT-10",
        plan=1,
    ),
    ReplaySpec(
        "BC-1062",
        "Authorization date check",
        "diagnostic_initial",
        "routine",
        "authorized",
        "FCT-09",
        authorization_day=date(2026, 12, 20),
    ),
)


def export() -> list[dict[str, object]]:
    scope, benefits, policies = load_demo_catalogs()
    assumptions = FinanceAssumptionSet.model_validate_json(
        (ROOT / "assumptions/facet-reference-v1.json").read_bytes()
    )
    output = []
    with TemporaryDirectory(prefix="before-care-preview-") as work:
        mock = MockPayer(Path(work) / "replay.sqlite")
        for spec in CASES:
            case_id, phase, variant = spec.case_id, spec.phase, spec.variant
            ablation = phase == "ablation_initial"
            service = "PROC-LUMBAR-RFA" if ablation else "PROC-LUMBAR-MBB"
            episode = Episode.model_validate(
                {
                    "synthetic": True,
                    "episode_id": case_id,
                    "patient_id": f"SYN-{case_id}",
                    "index_time": INDEX,
                    "coverage_id": f"COVERAGE-{case_id}",
                    "request": {
                        "request_id": f"REQ-{case_id}",
                        "ordered_at": "2026-11-08T15:00:00Z",
                        "intended_date": INTENDED,
                        "service_id": service,
                        "procedure_phase": phase,
                        "site": spec.site,
                        "jurisdiction": "US-NY-JK",
                        "laterality": "right",
                        "levels": ["L3-L4", "L4-L5"] if spec.units == 2 else ["L4-L5"],
                        "clinician_urgency": spec.urgency,
                        "units": spec.units,
                        "rendering_provider_id": "SYN-PROVIDER-1",
                    },
                }
            )
            coverage = CoverageRecord.model_validate(
                {
                    "synthetic": True,
                    "coverage_id": episode.coverage_id,
                    "patient_id": episode.patient_id,
                    "payer_id": benefits.payer_id,
                    "plan_id": benefits.variants[spec.plan].plan_id
                    if spec.plan is not None
                    else "DEMO-UNVERIFIED-PLAN",
                    "jurisdiction": "US-NY-JK",
                    "effective_from": "2025-07-17",
                }
            )
            current = resolve_coverage(episode, [coverage], [scope], [benefits], policies)
            row: dict[str, object] = {
                "id": case_id,
                "title": spec.title,
                "procedure": "Lumbar radiofrequency ablation"
                if ablation
                else "Lumbar medial branch block",
                "site": "Hospital outpatient" if spec.site == "hospital_outpatient" else "Office",
                "urgency": spec.urgency,
                "variant": variant,
                "focus": spec.focus,
                "intendedDate": INTENDED,
                "unitsPerformed": spec.units,
                "initialAppointment": spec.authorization_day.isoformat()
                if spec.authorization_day
                else None,
                "status": "MANUAL_REVIEW" if variant == "manual" else "REQUIREMENTS_RESOLVED",
            }
            if not isinstance(current, ResolvedCoverage):
                if variant != "manual":
                    raise ValueError(f"{case_id} has no verified coverage")
                row.update(
                    {
                        "plan": "Fictional MA",
                        "policy": None,
                        "baseline": None,
                        "manualReason": spec.reason,
                    }
                )
                output.append(row)
                continue

            first = block(
                "MBB-A", "2026-09-30", 8500, "First block diary records 85% index relief."
            )
            uncertain = block(
                "MBB-B", "2026-10-21", (7000, 8000), "Follow-up estimates about 70\u201380% relief."
            )
            diary = block(
                "MBB-B", "2026-10-21", 8800, "Existing same-scale diary records 88% index relief."
            )
            if ablation:
                applicable_base = tuple(
                    seed
                    for seed in BASE
                    if seed.key
                    not in {
                        "diagnostic_measure_comparison_required",
                        "disability_baseline_required",
                    }
                )
                measurements = (
                    SeedFact(
                        "same_diagnostic_pain_scale",
                        True,
                        "The original workup compares the diagnostic ratings on NRS.",
                    ),
                    SeedFact(
                        "baseline_disability_documented",
                        True,
                        "The signed baseline assessment includes the disability inventory.",
                    ),
                )
                before_facts = (*applicable_base, *measurements, *ABLATION, *first, *uncertain)
            else:
                before_facts = (*BASE, *DIAGNOSTIC)
                if phase == "diagnostic_confirmatory":
                    before_facts += (
                        *first,
                        SeedFact(
                            "first_block_record_complete",
                            True,
                            "The first block record and follow-up are reconciled.",
                        ),
                        SeedFact(
                            "is_first_diagnostic_block",
                            True,
                            "MBB-A is the first diagnostic block.",
                            event="MBB-A",
                            day="2026-09-30",
                        ),
                        SeedFact(
                            "initial_block_date",
                            date(2026, 9, 30),
                            "The documented initial block was performed September 30.",
                            event="MBB-A",
                            day="2026-09-30",
                        ),
                    )
            if spec.omit:
                before_facts = tuple(fact for fact in before_facts if fact.key != spec.omit)
            if spec.replacement:
                before_facts = tuple(
                    spec.replacement if fact.key == spec.replacement.key else fact
                    for fact in before_facts
                )
            start, facts, docs = snapshot(episode, before_facts, version=1)
            baseline = evaluate_readiness(start, current.policy, facts)
            row.update(
                plan=current.benefit.label,
                policy=current.policy.version,
                policySource=current.policy.requirements[0].citation.mcd_version,
                baseline=present(baseline, docs),
            )
            if variant == "gap":
                if baseline.route == "ready":
                    raise ValueError(f"{case_id} unexpectedly cleared its documentation gap")
                if baseline.route == "manual_review":
                    row["status"] = "MANUAL_REVIEW"
                    row["manualReason"] = "A documentation exception requires clinician review."
                output.append(row)
                continue
            revised, accepted, revised_docs = start, facts, docs
            if ablation:
                revised, diary_facts, diary_docs = snapshot(
                    start, (diary[-1],), version=1, suffix="-DIARY"
                )
                accepted = (
                    *(
                        fact
                        for fact in facts
                        if not (
                            fact.candidate.fact_key == "relief_bps"
                            and fact.candidate.context.event_id == "MBB-B"
                        )
                    ),
                    *diary_facts,
                )
                revised_docs = [*docs, *diary_docs]
            ready = evaluate_readiness(revised, current.policy, accepted)
            if ready.route != "ready" or (ablation and baseline.route == "ready"):
                raise ValueError(
                    f"{case_id} does not match its prereview and reviewed evidence states"
                )
            payload = DraftPayload(
                basis=make_draft_basis(revised, current, accepted, assumption_sha256(assumptions)),
                version=1,
            )
            receipt = mock.submit(
                payload,
                key=f"REPLAY-{case_id}",
                decided_on=date(2026, 11, 12),
                scenario=spec.payer,
            ).receipt
            authorized = receipt
            if receipt.outcome in {"pended", "denied"}:
                updated_episode, extra_facts, extra_docs = snapshot(
                    revised,
                    (
                        SeedFact(
                            "provider_credential_verified",
                            True,
                            "The signed roster confirms the rendering provider's credentials.",
                        ),
                    ),
                    version=1,
                    suffix="-ADMIN",
                )
                updated_facts = (*accepted, *extra_facts)
                updated_readiness = evaluate_readiness(
                    updated_episode, current.policy, updated_facts
                )
                if updated_readiness.route != "ready":
                    raise ValueError(f"{case_id} resubmission evidence does not support a draft")
                revised_payload = DraftPayload(
                    basis=make_draft_basis(
                        updated_episode, current, updated_facts, assumption_sha256(assumptions)
                    ),
                    version=2,
                )
                authorized = mock.submit(
                    revised_payload,
                    key=f"REPLAY-{case_id}-2",
                    decided_on=date(2026, 11, 13),
                    scenario=Scenario.APPROVE,
                ).receipt
                row.update(
                    firstOutcome=receipt.outcome,
                    resubmission=present(updated_readiness, [*revised_docs, *extra_docs]),
                    respondBy=receipt.respond_by.isoformat() if receipt.respond_by else None,
                    revisedPayloadHash=payload_sha256(revised_payload),
                )
            if authorized.authorization is None:
                raise ValueError(f"{case_id} has no synthetic authorization in its replay")
            row.update(
                {
                    "revised": present(ready, revised_docs) if ablation else None,
                    "payloadHash": payload_sha256(payload),
                    "authorization": authorized.authorization.model_dump(mode="json"),
                }
            )
            if variant == "claim":
                row["status"] = "SERVICE_PERFORMED"
            if variant == "authorized":
                row["status"] = "PAYER_APPROVED"
            output.append(row)
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    cases = export()
    content = (
        json.dumps(
            {"schemaVersion": 1, "synthetic": True, "cases": cases}, ensure_ascii=False, indent=2
        )
        + "\n"
    )
    if args.check:
        if TARGET.read_text(encoding="utf-8") != content:
            parser.exit(1, "Preview replay data differs from its deterministic export.\n")
    else:
        TARGET.write_text(content, encoding="utf-8")
    print(f"Verified {len(cases)} curated synthetic replay cases.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
