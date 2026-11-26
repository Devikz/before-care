"""Connect the immutable case registry to evidence, readiness, and draft services."""

import sqlite3
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from time import time

from before_care.api.audit import AuditEvent, AuditStore
from before_care.api.cases import CaseFixture, CaseStore
from before_care.api.permissions import require_current
from before_care.api.policy_store import SignedPolicies
from before_care.core.authorization import DraftBasis
from before_care.core.coverage import (
    CoverageResolution,
    ResolvedCoverage,
    load_demo_catalogs,
    resolve_coverage,
)
from before_care.core.finance import FinanceEstimate, assumption_sha256, estimate_episode
from before_care.core.predicates import Readiness, evaluate_readiness
from before_care.evidence import AtomicFact, ExtractionBatch, ExtractionTrace, VerificationVerdict
from before_care.extraction.service import extract_candidates, review_current_evidence
from before_care.extraction.structured import extract_structured
from before_care.extraction.verification import recheck_legacy_scale_fact, verify_batch
from before_care.finance_contracts import AccumulatorSnapshot, FinanceAssumptionSet
from before_care.lifecycle import (
    Actor,
    IllegalTransition,
    WorkflowCommand,
    WorkflowConflict,
    WorkflowSnapshot,
)
from before_care.mock_payer.gateway import MockPayer
from before_care.policy_contracts import Requirement
from before_care.services.authorization import AuthorizationWorkflow, make_draft_basis
from before_care.storage.accumulators import (
    AccumulatorLedger,
    Adjudication,
    LedgerConflict,
    LedgerKey,
    LedgerReceipt,
)

ROOT = Path(__file__).resolve().parents[3]
TRACE = ExtractionTrace(
    extractor_id="RULES-TEMPLATE",
    extractor_version="BASELINE-1",
    prompt_version=None,
    model_sha256=None,
)
DDL = """
CREATE TABLE IF NOT EXISTS local_case_fact (
    case_id TEXT NOT NULL REFERENCES local_case_fixture(case_id),
    requirement_id TEXT NOT NULL, fact_id TEXT NOT NULL, payload_json TEXT NOT NULL,
    PRIMARY KEY(case_id, requirement_id, fact_id)
);
CREATE TABLE IF NOT EXISTS local_evidence_view (
    case_id TEXT NOT NULL, fact_id TEXT NOT NULL,
    actor_id TEXT NOT NULL REFERENCES local_user(actor_id), row_version INTEGER NOT NULL,
    PRIMARY KEY(case_id, fact_id, actor_id, row_version)
);
CREATE TABLE IF NOT EXISTS local_evidence_confirmation (
    case_id TEXT NOT NULL, requirement_id TEXT NOT NULL, fact_id TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL,
    PRIMARY KEY(case_id, requirement_id, fact_id),
    FOREIGN KEY(case_id, requirement_id, fact_id)
        REFERENCES local_case_fact(case_id, requirement_id, fact_id)
);
"""
CASE_FACTS = """
SELECT f.requirement_id, f.payload_json, c.payload_sha256
FROM local_case_fact f LEFT JOIN local_evidence_confirmation c
    USING (case_id, requirement_id, fact_id)
WHERE f.case_id = ?
"""


class Workbench:
    def __init__(self, cases: CaseStore) -> None:
        self.cases = cases
        self.scope, self.benefits, _ = load_demo_catalogs()
        self.policies = SignedPolicies(cases)
        self.reference = FinanceAssumptionSet.model_validate_json(
            (ROOT / "assumptions/facet-reference-v1.json").read_bytes()
        )
        self.documentation = FinanceAssumptionSet.model_validate_json(
            (ROOT / "assumptions/facet-documentation-scenario-v1.json").read_bytes()
        )
        self.ledger = AccumulatorLedger(cases.path)
        self.gateway = AuthorizationWorkflow(cases.workflow, MockPayer(cases.path))
        with cases.connect() as connection:
            connection.executescript(DDL)

    def recover_at_startup(self) -> None:
        with self.cases.connect() as connection:
            interrupted = connection.execute(
                "SELECT case_id FROM workflow_cases WHERE state IN ('SUBMITTING','SUBMITTED')"
            ).fetchall()
        for row in interrupted:
            self.gateway.recover_receipt(row["case_id"])

    def coverage(self, case: CaseFixture) -> CoverageResolution:
        return resolve_coverage(
            case.episode, (case.coverage,), (self.scope,), (self.benefits,), self.policies.active()
        )

    def resolved(self, case: CaseFixture) -> ResolvedCoverage:
        coverage = self.coverage(case)
        if not isinstance(coverage, ResolvedCoverage):
            raise IllegalTransition("Coverage needs manual review")
        return coverage

    def facts(self, case: CaseFixture) -> tuple[AtomicFact, ...]:
        with self.cases.connect() as db:
            return self._read_facts(db, case)

    @classmethod
    def _read_facts(cls, db: sqlite3.Connection, case: CaseFixture) -> tuple[AtomicFact, ...]:
        rows = db.execute(
            CASE_FACTS + " ORDER BY f.fact_id",
            (case.episode.episode_id,),
        ).fetchall()
        return tuple(cls._checked_fact(case, row) for row in rows)

    @staticmethod
    def _checked_fact(case: CaseFixture, row: sqlite3.Row) -> AtomicFact:
        payload: str = row["payload_json"]
        fact = AtomicFact.model_validate_json(payload)
        if fact.acknowledgement is not None and (
            row["payload_sha256"] != sha256(payload.encode()).hexdigest()
        ):
            fact = fact.model_copy(update={"acknowledgement": None})
        return recheck_legacy_scale_fact(fact, case.episode, case.documents)

    def status(self, case: CaseFixture) -> Readiness:
        return evaluate_readiness(
            case.episode, self.resolved(case).policy, self.facts(case)
        )

    def draft_basis(self, case: CaseFixture) -> DraftBasis:
        return make_draft_basis(
            case.episode,
            self.resolved(case),
            self.facts(case),
            assumption_sha256(self.reference),
        )

    def applicable(self, case: CaseFixture) -> tuple[Requirement, ...]:
        version = self.resolved(case).policy
        return tuple(
            rule
            for rule in version.requirements
            if case.episode.request.procedure_phase in rule.applies_to
        )

    def resolve(self, case: CaseFixture, actor: Actor, version: int) -> CoverageResolution:
        result = self.coverage(case)
        case_id = case.episode.episode_id
        with self.cases.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            event = "resolve" if isinstance(result, ResolvedCoverage) else "manual_review"
            command = WorkflowCommand(
                event=event,
                actor=actor,
                expected_row_version=version,
                reason_code=None if event == "resolve" else "coverage_review_needed",
            )
            updated = self.cases.workflow.advance_in_transaction(db, case_id, command)
            self._audit(db, "coverage_resolution", actor, updated)
        return result

    def extract(self, case: CaseFixture, actor: Actor, version: int) -> tuple[AtomicFact, ...]:
        episode = case.episode
        now = datetime.now(UTC)
        grouped = {}
        resources = (case.structured,) if case.structured is not None else ()
        for rule in self.applicable(case):
            candidates = extract_candidates(episode, rule, case.documents).batch
            if case.structured is not None:
                structured = extract_structured(
                    episode, rule, case.structured, case.structured_fields
                )
                combined = candidates.facts + structured
                if combined:
                    candidates = ExtractionBatch(
                        episode_id=episode.episode_id,
                        requirement_id=rule.requirement_id,
                        facts=combined[:100],
                    )
            grouped[rule.requirement_id] = verify_batch(
                episode,
                rule,
                candidates,
                case.documents,
                TRACE,
                now,
                structured=resources,
                field_map=case.structured_fields,
            )
        with self.cases.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            require_current(db, actor, episode.episode_id)
            current = self.cases.workflow._read(db, episode.episode_id)
            self._check_version(current, version)
            if current.state != "REQUIREMENTS_RESOLVED":
                raise IllegalTransition("Resolve the case before generating evidence")
            created = 0
            for key, facts in grouped.items():
                for fact in facts:
                    cursor = db.execute(
                        "INSERT OR IGNORE INTO local_case_fact VALUES (?, ?, ?, ?)",
                        (episode.episode_id, key, fact.fact_id, fact.model_dump_json()),
                    )
                    created += cursor.rowcount
            if created:
                self._audit(db, "extraction", actor, current)
            return self._read_facts(db, case)

    def view_evidence(
        self, case: CaseFixture, actor: Actor, version: int, fact_id: str
    ) -> AtomicFact:
        episode = case.episode
        with self.cases.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            require_current(db, actor, episode.episode_id)
            current = self.cases.workflow._read(db, episode.episode_id)
            self._check_version(current, version)
            row = db.execute(
                CASE_FACTS + " AND f.fact_id = ?",
                (episode.episode_id, fact_id),
            ).fetchone()
            if row is None:
                raise IllegalTransition("Evidence is unavailable in this case")
            cursor = db.execute(
                "INSERT OR IGNORE INTO local_evidence_view VALUES (?, ?, ?, ?)",
                (episode.episode_id, fact_id, actor.actor_id, version),
            )
            if cursor.rowcount:
                self._audit(db, "view_evidence", actor, current)
            return self._checked_fact(case, row)

    def confirm_meaning(
        self, case: CaseFixture, actor: Actor, version: int, fact_id: str
    ) -> AtomicFact:
        if actor.role != "clinician":
            raise IllegalTransition("A clinician reviewer must confirm the source meaning")
        episode = case.episode
        rules = {rule.requirement_id: rule for rule in self.applicable(case)}
        resources = (case.structured,) if case.structured else ()
        with self.cases.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            require_current(db, actor, episode.episode_id)
            current = self.cases.workflow._read(db, episode.episode_id)
            self._check_version(current, version)
            if current.state != "REQUIREMENTS_RESOLVED":
                raise IllegalTransition("Evidence review is closed in this state")
            row = db.execute(
                CASE_FACTS + " AND f.fact_id = ?",
                (episode.episode_id, fact_id),
            ).fetchone()
            if row is None:
                raise IllegalTransition("Evidence is unavailable in this case")
            fact = self._checked_fact(case, row)
            if fact.verification.verdict is not VerificationVerdict.SUPPORTED:
                raise IllegalTransition("Unresolved evidence needs manual verification")
            if fact.acknowledgement is not None:
                return fact
            viewed = db.execute(
                "SELECT 1 FROM local_evidence_view WHERE case_id=? AND fact_id=? "
                "AND actor_id=? AND row_version=?",
                (episode.episode_id, fact_id, actor.actor_id, version),
            ).fetchone()
            if not viewed:
                raise IllegalTransition("Open this source before confirming its meaning")
            requirement_id = row["requirement_id"]
            try:
                accepted = review_current_evidence(
                    episode,
                    rules[requirement_id],
                    fact,
                    case.documents,
                    actor_id=actor.actor_id,
                    at=datetime.now(UTC),
                    structured=resources,
                    field_map=case.structured_fields,
                )
            except (KeyError, ValueError) as error:
                raise IllegalTransition(
                    "Current source evidence needs manual verification"
                ) from error
            payload = accepted.model_dump_json()
            digest = sha256(payload.encode()).hexdigest()
            db.execute(
                "UPDATE local_case_fact SET payload_json = ? WHERE case_id = ? "
                "AND requirement_id = ? AND fact_id = ?",
                (payload, episode.episode_id, requirement_id, fact_id),
            )
            db.execute(
                "INSERT INTO local_evidence_confirmation VALUES (?, ?, ?, ?) "
                "ON CONFLICT(case_id, requirement_id, fact_id) DO UPDATE "
                "SET payload_sha256 = excluded.payload_sha256",
                (episode.episode_id, requirement_id, fact_id, digest),
            )
            self._audit(db, "confirm_evidence_meaning", actor, current, evidence_digest=digest)
            return accepted

    def end_review(self, case: CaseFixture, actor: Actor, version: int) -> WorkflowSnapshot:
        if actor.role != "clinician":
            raise IllegalTransition("A clinician reviewer must finish evidence review")
        case_id = case.episode.episode_id
        with self.cases.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            facts = self._read_facts(db, case)
            status = evaluate_readiness(case.episode, self.resolved(case).policy, facts)
            if status.route != "ready":
                raise IllegalTransition("Requirements still need evidence review")
            saved = self.cases.workflow.advance_in_transaction(
                db,
                case_id,
                WorkflowCommand(
                    event="review_evidence",
                    actor=actor,
                    expected_row_version=version,
                ),
            )
            self._audit(db, "evidence_review_complete", actor, saved)
            return saved

    @staticmethod
    def _check_version(current: WorkflowSnapshot, version: int) -> None:
        if current.row_version != version:
            raise WorkflowConflict("case row version changed")

    @staticmethod
    def _audit(
        db: sqlite3.Connection, kind: str, actor: Actor, case: WorkflowSnapshot,
        *, evidence_digest: str | None = None,
    ) -> None:
        AuditStore.append_to(
            db,
            AuditEvent(
                kind=kind,
                actor_id=actor.actor_id,
                role=actor.role,
                object_id=case.case_id,
                outcome="completed",
                row_version=case.row_version,
                evidence_digest=evidence_digest,
                recorded_epoch=int(time()),
            ),
        )

    def finance(self, case: CaseFixture, assumption: str) -> FinanceEstimate:
        coverage = self.resolved(case)
        selected = self.reference if assumption == "reference" else self.documentation
        day = case.episode.request.intended_date
        if day is None:
            raise IllegalTransition("A dated request is required for a benefit estimate")
        key = LedgerKey(
            member_id=case.episode.patient_id,
            plan_id=coverage.benefit.plan_id,
            benefit_year=day.year,
        )
        try:
            balances = self.ledger.current(key)
        except LedgerConflict:
            balances = AccumulatorSnapshot(
                **key.model_dump(mode="python"),
                row_version=1,
                deductible_remaining_cents=coverage.benefit.annual_deductible_cents,
                oop_remaining_cents=coverage.benefit.annual_out_of_pocket_cap_cents,
            )
        return estimate_episode(selected, coverage.benefit, balances)

    def adjudicate(self, case: CaseFixture) -> LedgerReceipt:
        case_id = case.episode.episode_id
        claim = self.cases.workflow.claim_payload(case_id)
        coverage = self.resolved(case)
        key = LedgerKey(
            member_id=case.episode.patient_id,
            plan_id=coverage.benefit.plan_id,
            benefit_year=claim.service_date.year,
        )
        account = self.ledger.open_year(key, coverage.benefit)
        event = Adjudication(
            ledger=key,
            event_id=f"POST-{case_id}",
            idempotency_key=f"POST-{case_id}",
            at=datetime.combine(claim.service_date + timedelta(days=14), datetime.min.time(), UTC),
            kind="adjudicate",
            claim_line_id=f"{claim.claim_id}-LINE-1",
            service_date=claim.service_date,
            allowed_cents=self.reference.first_pass.allowed_cents,
            outcome="covered_in_network",
        )
        return self.gateway.adjudicate_claim(
            case_id, event, self.ledger, expected_accumulator_version=account.row_version
        )
