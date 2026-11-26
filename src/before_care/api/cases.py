"""Immutable synthetic sources and one authorization policy for clinical objects."""

import json
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from datetime import date
from pathlib import Path
from time import time
from typing import Annotated
from uuid import uuid4

from fastapi import HTTPException
from pydantic import Field, model_validator

from before_care.api.audit import AuditEvent, AuditStore
from before_care.api.permissions import (
    CASE_ROLES,
    WORKFLOW_PERMISSIONS,
    Capability,
    permit,
    require_current,
)
from before_care.contracts import Contract, Identifier
from before_care.episodes import CoverageRecord, DocumentIdentity, Episode, ServiceRequest
from before_care.evidence import SourceDocument
from before_care.extraction.structured import StructuredSource
from before_care.lifecycle import Actor, WorkflowConflict, WorkflowSnapshot
from before_care.mock_payer.gateway import Scenario
from before_care.storage.workflow import WorkflowStore

DDL = """
CREATE TABLE IF NOT EXISTS local_case_fixture (
    case_id TEXT PRIMARY KEY, patient_id TEXT NOT NULL,
    due TEXT NOT NULL, urgency TEXT NOT NULL, payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS local_case_assignment (
    case_id TEXT NOT NULL REFERENCES local_case_fixture(case_id),
    actor_id TEXT NOT NULL REFERENCES local_user(actor_id),
    PRIMARY KEY(case_id, actor_id)
);
CREATE INDEX IF NOT EXISTS local_case_due ON local_case_fixture(urgency, due, case_id);
CREATE TABLE IF NOT EXISTS local_settings (
    singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
    queue_limit INTEGER NOT NULL CHECK(queue_limit BETWEEN 5 AND 50)
);
INSERT OR IGNORE INTO local_settings VALUES (1, 25);
"""


class CaseFixture(Contract):
    episode: Episode
    coverage: CoverageRecord
    documents: Annotated[tuple[SourceDocument, ...], Field(max_length=25)]
    title: Annotated[str, Field(min_length=1, max_length=120)]
    scenario: Scenario
    structured: StructuredSource | None = None
    structured_fields: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def match_sources(self) -> "CaseFixture":
        episode = self.episode
        if (self.coverage.coverage_id, self.coverage.patient_id) != (
            episode.coverage_id,
            episode.patient_id,
        ):
            raise ValueError("coverage belongs to another synthetic case")
        expected = set(episode.documents)
        identities = {source.identity for source in self.documents}
        if expected != identities or len(identities) != len(self.documents):
            raise ValueError("fixture sources differ from the episode snapshot")
        for source in self.documents:
            if (source.episode_id, source.patient_id) != (episode.episode_id, episode.patient_id):
                raise ValueError("source belongs to another synthetic case")
            if source.recorded_at > episode.index_time:
                raise ValueError("fixture contains an out-of-time note")
        structured = self.structured
        if structured is not None and (
            structured.identity not in episode.structured_sources
            or (structured.patient_id, structured.episode_id)
            != (episode.patient_id, episode.episode_id)
        ):
            raise ValueError("structured source belongs to another synthetic case")
        if bool(self.structured) != bool(self.structured_fields):
            raise ValueError("structured observations require an allowlisted field map")
        return self


class QueueRow(Contract):
    case_id: Identifier
    patient_id: Identifier
    title: str
    requested_service: str
    intended_date: str | None
    urgency: str
    snapshot: WorkflowSnapshot
    request: ServiceRequest
    source_refs: tuple[DocumentIdentity, ...]


BILLING_STATES = (
    "PAYER_APPROVED", "SCHEDULED", "SERVICE_PERFORMED", "CLAIM_READY", "CLAIM_SUBMITTED",
    "ADJUDICATED", "CLOSED",
)


class AssignmentInfo(Contract):
    case_id: Identifier
    assignees: tuple[Identifier, ...]


class CaseStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.audit = AuditStore(path)
        self.workflow = WorkflowStore(path, event_sink=self._audit_transition)
        with self.connect() as db:
            db.executescript(DDL)

    @staticmethod
    def _audit_transition(
        connection: sqlite3.Connection,
        current: WorkflowSnapshot,
        action: str,
        actor: Actor,
    ) -> None:
        if actor.role != "system":
            capability = WORKFLOW_PERMISSIONS.get(action)
            if capability is None:
                raise HTTPException(403, "This workflow action is restricted")
            permit(actor, capability)
            require_current(connection, actor, current.case_id)
        if action == "approve" and connection.execute(
            "SELECT 1 FROM local_case_fact f JOIN local_evidence_confirmation c "
            "USING(case_id, requirement_id, fact_id) "
            "WHERE f.case_id = ? "
            "AND json_extract(f.payload_json, '$.acknowledgement.actor_id') = ?",
            (current.case_id, actor.actor_id),
        ).fetchone():
            raise WorkflowConflict("The evidence confirmer cannot approve the same draft")
        if action in {"approve", "start_submission"}:
            authorized = connection.execute(
                "SELECT 1 FROM workflow_drafts d JOIN local_policy_bundle p ON p.bundle_id = "
                "json_extract(d.payload_json, '$.basis.policy_family') || '-' || "
                "json_extract(d.payload_json, '$.basis.policy_version') "
                "WHERE d.case_id=? AND d.version=? AND p.active=1",
                (current.case_id, current.draft_version),
            ).fetchone()
            if authorized is None:
                raise WorkflowConflict("The draft policy changed before this action")
        AuditStore.append_to(
            connection,
            AuditEvent(
                kind="workflow_transition",
                actor_id=actor.actor_id,
                role=actor.role,
                object_id=current.case_id,
                outcome=action,
                recorded_epoch=int(time()),
                row_version=current.row_version,
            ),
        )

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            yield db

    def add(self, fixture: CaseFixture, assigned: Sequence[Actor]) -> None:
        episode = fixture.episode
        if not assigned or assigned[0].role != "specialist":
            raise ValueError("assign a specialist before creating the case")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "INSERT INTO local_case_fixture VALUES (?, ?, ?, ?, ?)",
                (
                    episode.episode_id,
                    episode.patient_id,
                    str(episode.request.intended_date or ""),
                    str(episode.request.clinician_urgency),
                    fixture.model_dump_json(),
                ),
            )
            db.executemany(
                "INSERT INTO local_case_assignment VALUES (?, ?)",
                ((episode.episode_id, actor.actor_id) for actor in assigned),
            )
            self.workflow.create_in_transaction(db, episode.episode_id, assigned[0])

    def require(self, actor: Actor, case_id: str, capability: Capability) -> CaseFixture:
        permit(actor, capability)
        with self.connect() as db:
            require_current(db, actor, case_id)
            if actor.role == "reviewer" and db.execute(
                "SELECT 1 FROM workflow_drafts WHERE case_id = ? LIMIT 1", (case_id,),
            ).fetchone() is None:
                raise HTTPException(404, "Case unavailable")
            if (
                actor.role == "finance"
                and self.workflow._read(db, case_id).state not in BILLING_STATES
            ):
                raise HTTPException(404, "Case unavailable")
            row = db.execute(
                "SELECT payload_json FROM local_case_fixture WHERE case_id = ?", (case_id,),
            ).fetchone()
        if row is None:
            raise HTTPException(404, "Case unavailable")
        return CaseFixture.model_validate_json(row["payload_json"])

    def assignments(self, actor: Actor) -> tuple[AssignmentInfo, ...]:
        permit(actor, "administer")
        with self.connect() as db:
            require_current(db, actor)
            result: dict[str, list[str]] = {}
            for row in db.execute(
                "SELECT f.case_id, a.actor_id FROM local_case_fixture f "
                "LEFT JOIN local_case_assignment a USING(case_id) ORDER BY f.case_id, a.actor_id"
            ):
                people = result.setdefault(row["case_id"], [])
                if row["actor_id"] is not None:
                    people.append(row["actor_id"])
        return tuple(AssignmentInfo(case_id=case_id, assignees=tuple(people))
                     for case_id, people in result.items())

    def assign(self, actor: Actor, case_id: str, assignee: str, assigned: bool) -> AssignmentInfo:
        permit(actor, "administer")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            require_current(db, actor)
            user = db.execute("SELECT role, active FROM local_user WHERE actor_id = ?", (assignee,))
            row = user.fetchone()
            existing = db.execute(
                "SELECT 1 FROM local_case_fixture WHERE case_id=?", (case_id,),
            ).fetchone()
            if existing is None:
                raise HTTPException(404, "Case unavailable")
            if row is None or (assigned and (row["role"] not in CASE_ROLES or not row["active"])):
                raise HTTPException(422, "Select an active case-work account")
            if assigned:
                change = db.execute("INSERT OR IGNORE INTO local_case_assignment VALUES (?, ?)",
                                    (case_id, assignee))
            else:
                change = db.execute(
                    "DELETE FROM local_case_assignment WHERE case_id=? AND actor_id=?",
                    (case_id, assignee),
                )
            if change.rowcount:
                AuditStore.append_to(db, AuditEvent(
                    kind="case_assignment", actor_id=actor.actor_id, role=actor.role,
                    object_id=case_id,
                    subject_id=assignee, outcome="assigned" if assigned else "revoked",
                    recorded_epoch=int(time()),
                ))
            people = db.execute(
                "SELECT actor_id FROM local_case_assignment WHERE case_id=? ORDER BY actor_id",
                (case_id,),
            )
            return AssignmentInfo(case_id=case_id, assignees=tuple(p["actor_id"] for p in people))

    def queue_limit(self, actor: Actor, requested: int | None = None) -> int:
        with self.connect() as db:
            require_current(db, actor)
            row = db.execute("SELECT queue_limit FROM local_settings WHERE singleton=1").fetchone()
            return requested if requested is not None else int(row["queue_limit"])

    def set_queue_limit(self, actor: Actor, limit: int) -> None:
        permit(actor, "administer")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            require_current(db, actor)
            db.execute("UPDATE local_settings SET queue_limit=? WHERE singleton=1", (limit,))
            AuditStore.append_to(db, AuditEvent(
                kind="workspace_settings", actor_id=actor.actor_id, role=actor.role,
                outcome="queue_limit_updated", recorded_epoch=int(time()),
            ))

    def create_from_request(
        self, actor: Actor, source_case_id: str, intended_date: date
    ) -> QueueRow:
        source = self.require(actor, source_case_id, "case_prepare")
        previous = source.episode
        if (
            not previous.index_time.date() <= intended_date
            or (intended_date - previous.index_time.date()).days > 90
        ):
            raise HTTPException(422, "Intended date is outside the local request window")
        new_id = f"LOCAL-CASE-{uuid4().hex.upper()}"
        documents = tuple(
            note.model_copy(
                update={
                    "episode_id": new_id,
                    "identity": note.identity.model_copy(
                        update={"document_id": f"DOC-{new_id}-{number}"}
                    ),
                }
            )
            for number, note in enumerate(source.documents, 1)
        )
        request = previous.request.model_copy(
            update={
                "request_id": f"ORDER-{new_id}",
                "intended_date": intended_date,
            }
        )
        episode = previous.model_copy(
            update={
                "episode_id": new_id,
                "request": request,
                "structured_sources": (),
                "documents": tuple(note.identity for note in documents),
            }
        )
        fixture = CaseFixture(
            episode=episode,
            coverage=source.coverage,
            documents=documents,
            title="New synthetic lumbar case",
            scenario=source.scenario,
        )
        with self.connect() as db:
            coworkers = db.execute(
                "SELECT a.actor_id, u.role FROM local_case_assignment a "
                "JOIN local_user u USING(actor_id) "
                "WHERE a.case_id=? AND u.active=1 AND u.role IN ('clinician','reviewer','finance')",
                (source_case_id,),
            ).fetchall()
        self.add(fixture, (actor, *(Actor.model_validate(dict(row)) for row in coworkers)))
        return self.queue_row(fixture)

    def queue(self, actor: Actor, *, limit: int = 25, offset: int = 0) -> tuple[QueueRow, ...]:
        return tuple(
            self.queue_row(self.require(actor, case_id, "case_read"))
            for case_id in self.assigned_ids(actor, "case_read", limit, offset)
        )

    def assigned_ids(
        self, actor: Actor, capability: Capability, limit: int, offset: int
    ) -> tuple[str, ...]:
        permit(actor, capability)
        with self.connect() as db:
            require_current(db, actor)
            rows = db.execute(
                "SELECT f.case_id FROM local_case_fixture f "
                "JOIN local_case_assignment a USING(case_id) "
                "JOIN workflow_cases w USING(case_id) WHERE a.actor_id = ? "
                "AND (? != 'reviewer' OR EXISTS "
                "(SELECT 1 FROM workflow_drafts d WHERE d.case_id = f.case_id)) "
                "AND (? != 'finance' OR w.state IN (SELECT value FROM json_each(?))) "
                "ORDER BY CASE f.urgency WHEN 'urgent' THEN 0 WHEN 'expedited' THEN 1 ELSE 2 END, "
                "f.due, f.case_id LIMIT ? OFFSET ?",
                (actor.actor_id, actor.role, actor.role, json.dumps(BILLING_STATES), limit, offset),
            )
            return tuple(row["case_id"] for row in rows)

    def queue_row(self, fixture: CaseFixture) -> QueueRow:
        episode = fixture.episode
        return QueueRow(
            case_id=episode.episode_id,
            patient_id=episode.patient_id,
            title=fixture.title,
            requested_service=episode.request.service_id,
            intended_date=(
                episode.request.intended_date.isoformat() if episode.request.intended_date else None
            ),
            urgency=episode.request.clinician_urgency,
            snapshot=self.workflow.get(episode.episode_id),
            request=episode.request,
            source_refs=episode.documents,
        )
