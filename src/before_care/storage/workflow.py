"""Transactional case lifecycle and immutable authorization-request revisions."""

from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from sqlite3 import Connection, IntegrityError, Row, connect
from typing import Literal

from before_care.core.authorization import (
    ActualService,
    ClaimDraft,
    DraftPayload,
    canonical_json,
    payload_sha256,
)
from before_care.lifecycle import (
    Actor,
    CaseNotFound,
    DraftAction,
    IllegalTransition,
    WorkflowCommand,
    WorkflowConflict,
    WorkflowSnapshot,
    load_workflow_table,
)

type EventSink = Callable[[Connection, WorkflowSnapshot, str, Actor], None]

SCHEMA = """
CREATE TABLE IF NOT EXISTS workflow_cases (
    case_id TEXT PRIMARY KEY NOT NULL,
    state TEXT NOT NULL,
    row_version INTEGER NOT NULL CHECK (row_version > 0),
    suspended_from TEXT,
    draft_version INTEGER,
    FOREIGN KEY (case_id, draft_version) REFERENCES workflow_drafts(case_id, version)
);
CREATE TABLE IF NOT EXISTS workflow_drafts (
    case_id TEXT NOT NULL REFERENCES workflow_cases(case_id),
    version INTEGER NOT NULL CHECK (version > 0),
    payload_sha256 TEXT NOT NULL,
    prepared_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    payload_json TEXT,
    PRIMARY KEY (case_id, version),
    UNIQUE (case_id, version, payload_sha256)
);
CREATE TABLE IF NOT EXISTS workflow_approvals (
    case_id TEXT NOT NULL,
    draft_version INTEGER NOT NULL,
    payload_sha256 TEXT NOT NULL,
    approved_by TEXT NOT NULL,
    approved_at TEXT NOT NULL,
    PRIMARY KEY (case_id, draft_version),
    FOREIGN KEY (case_id, draft_version, payload_sha256)
      REFERENCES workflow_drafts(case_id, version, payload_sha256)
);
CREATE TABLE IF NOT EXISTS workflow_submission_bindings (
    case_id TEXT NOT NULL,
    draft_version INTEGER NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    PRIMARY KEY (case_id, draft_version),
    FOREIGN KEY (case_id, draft_version) REFERENCES workflow_drafts(case_id, version)
);
CREATE TABLE IF NOT EXISTS workflow_performed_services (
    case_id TEXT PRIMARY KEY NOT NULL REFERENCES workflow_cases(case_id),
    record_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workflow_claim_bindings (
    case_id TEXT PRIMARY KEY NOT NULL REFERENCES workflow_cases(case_id),
    claim_sha256 TEXT NOT NULL,
    claim_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workflow_events (
    case_id TEXT NOT NULL REFERENCES workflow_cases(case_id),
    row_version INTEGER NOT NULL,
    event TEXT NOT NULL,
    previous_state TEXT,
    state TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    role TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    reason_code TEXT,
    recovery_outcome TEXT,
    draft_version INTEGER,
    PRIMARY KEY (case_id, row_version),
    FOREIGN KEY (case_id, draft_version) REFERENCES workflow_drafts(case_id, version)
);
CREATE TRIGGER IF NOT EXISTS workflow_drafts_no_update BEFORE UPDATE ON workflow_drafts
BEGIN SELECT RAISE(ABORT, 'draft versions are immutable'); END;
CREATE TRIGGER IF NOT EXISTS workflow_drafts_no_delete BEFORE DELETE ON workflow_drafts
BEGIN SELECT RAISE(ABORT, 'draft versions are immutable'); END;
CREATE TRIGGER IF NOT EXISTS workflow_approvals_no_update BEFORE UPDATE ON workflow_approvals
BEGIN SELECT RAISE(ABORT, 'approval records are immutable'); END;
CREATE TRIGGER IF NOT EXISTS workflow_approvals_no_delete BEFORE DELETE ON workflow_approvals
BEGIN SELECT RAISE(ABORT, 'approval records are immutable'); END;
CREATE TRIGGER IF NOT EXISTS workflow_events_no_update BEFORE UPDATE ON workflow_events
BEGIN SELECT RAISE(ABORT, 'lifecycle events are append only'); END;
CREATE TRIGGER IF NOT EXISTS workflow_events_no_delete BEFORE DELETE ON workflow_events
BEGIN SELECT RAISE(ABORT, 'lifecycle events are append only'); END;
CREATE TRIGGER IF NOT EXISTS workflow_actual_service_no_update
BEFORE UPDATE ON workflow_performed_services
BEGIN SELECT RAISE(ABORT, 'actual-service records are immutable'); END;
CREATE TRIGGER IF NOT EXISTS workflow_actual_service_no_delete
BEFORE DELETE ON workflow_performed_services
BEGIN SELECT RAISE(ABORT, 'actual-service records are immutable'); END;
CREATE TRIGGER IF NOT EXISTS workflow_submission_key_no_update
BEFORE UPDATE ON workflow_submission_bindings
BEGIN SELECT RAISE(ABORT, 'submission keys are immutable'); END;
CREATE TRIGGER IF NOT EXISTS workflow_submission_key_no_delete
BEFORE DELETE ON workflow_submission_bindings
BEGIN SELECT RAISE(ABORT, 'submission keys are immutable'); END;
"""


class WorkflowStore:
    def __init__(
        self,
        database: Path,
        *,
        separate_approver: bool = True,
        event_sink: EventSink | None = None,
    ) -> None:
        self.database = database
        self.separate_approver = separate_approver
        self.event_sink = event_sink
        self.table = load_workflow_table()
        with closing(self._connect()) as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(SCHEMA)
            columns = connection.execute("PRAGMA table_info(workflow_drafts)")
            fields = {row["name"] for row in columns}
            if "payload_json" not in fields:
                connection.execute("ALTER TABLE workflow_drafts ADD COLUMN payload_json TEXT")

    def _connect(self) -> Connection:
        connection = connect(self.database, timeout=5)
        connection.row_factory = Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @staticmethod
    def _read(connection: Connection, case_id: str) -> WorkflowSnapshot:
        row = connection.execute(
            "SELECT * FROM workflow_cases WHERE case_id = ?", (case_id,)
        ).fetchone()
        if row is None:
            raise CaseNotFound("case was not found")
        return WorkflowSnapshot.model_validate(dict(row))

    def get(self, case_id: str) -> WorkflowSnapshot:
        with closing(self._connect()) as connection:
            return self._read(connection, case_id)

    def next_draft_version(self, case_id: str, expected_row_version: int) -> int:
        with closing(self._connect()) as connection:
            if self._read(connection, case_id).row_version != expected_row_version:
                raise WorkflowConflict("case row version changed")
            return self._next_draft(connection, case_id)

    @staticmethod
    def _next_draft(connection: Connection, case_id: str) -> int:
        last = connection.execute(
            "SELECT COALESCE(MAX(version), 0) FROM workflow_drafts WHERE case_id = ?",
            (case_id,),
        ).fetchone()
        return int(last[0]) + 1

    def draft_payload(self, case_id: str, version: int) -> DraftPayload:
        with closing(self._connect()) as connection:
            row = connection.execute(
                """
                SELECT payload_json, payload_sha256 FROM workflow_drafts
                WHERE case_id = ? AND version = ?
                """,
                (case_id, version),
            ).fetchone()
            if row is None or row["payload_json"] is None:
                raise WorkflowConflict("the draft has no stored canonical payload")
            payload = DraftPayload.model_validate_json(row["payload_json"])
            if (
                payload.basis.case_id != case_id
                or payload.version != version
                or payload_sha256(payload) != row["payload_sha256"]
            ):
                raise WorkflowConflict("stored draft identity or digest changed")
            return payload

    def submission_key(self, case_id: str, version: int) -> str | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                """
                SELECT idempotency_key FROM workflow_submission_bindings
                WHERE case_id = ? AND draft_version = ?
                """,
                (case_id, version),
            ).fetchone()
            return str(row[0]) if row else None

    def actual_service(self, case_id: str) -> ActualService:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT record_json FROM workflow_performed_services WHERE case_id = ?",
                (case_id,),
            ).fetchone()
            if row is None:
                raise IllegalTransition("there is no actual-service record for the case")
            return ActualService.model_validate_json(row[0])

    def claim_payload(self, case_id: str) -> ClaimDraft:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT claim_sha256, claim_json FROM workflow_claim_bindings WHERE case_id = ?",
                (case_id,),
            ).fetchone()
            if row is None:
                raise IllegalTransition("the case has no reconciled claim")
            claim = ClaimDraft.model_validate_json(row["claim_json"])
            if claim.case_id != case_id or payload_sha256(claim) != row["claim_sha256"]:
                raise WorkflowConflict("stored claim identity or digest changed")
            return claim

    def create(self, case_id: str, actor: Actor) -> WorkflowSnapshot:
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            return self.create_in_transaction(connection, case_id, actor)

    def create_in_transaction(
        self,
        connection: Connection,
        case_id: str,
        actor: Actor,
    ) -> WorkflowSnapshot:
        if not connection.in_transaction or actor.role != "specialist":
            raise IllegalTransition("case creation requires a specialist and a transaction")
        initial = WorkflowSnapshot(
            case_id=case_id,
            state=self.table.initial_state,
            row_version=1,
            suspended_from=None,
            draft_version=None,
        )
        now = datetime.now(UTC).isoformat()
        try:
            connection.execute(
                "INSERT INTO workflow_cases (case_id, state, row_version) VALUES (?, ?, ?)",
                (case_id, initial.state, initial.row_version),
            )
        except IntegrityError as error:
            raise WorkflowConflict("case identity already exists") from error
        self._record(connection, initial, None, "case_created", actor, now, None, None)
        return initial

    def advance(self, case_id: str, command: WorkflowCommand) -> WorkflowSnapshot:
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            return self.advance_in_transaction(connection, case_id, command)

    def advance_in_transaction(
        self,
        connection: Connection,
        case_id: str,
        command: WorkflowCommand,
    ) -> WorkflowSnapshot:
        if not connection.in_transaction:
            raise IllegalTransition("advancing a case requires an active transaction")
        current = self._read(connection, case_id)
        if current.row_version != command.expected_row_version:
            raise WorkflowConflict("case row version changed")
        edge, suspended_from = self.table.transition(current, command)
        now = datetime.now(UTC).isoformat()
        draft_version = self._bind_draft(connection, current, command, edge.draft, now)
        payload_bound = current.draft_version is not None and self._has_bound_payload(
            connection, case_id, current.draft_version
        )
        if command.actual_service is not None:
            if not edge.record_actual_service or command.actual_service.case_id != case_id:
                raise IllegalTransition("actual service is unavailable for this event or case")
            connection.execute(
                "INSERT INTO workflow_performed_services VALUES (?, ?)",
                (case_id, command.actual_service.model_dump_json()),
            )
        elif edge.record_actual_service and payload_bound:
            raise IllegalTransition("record the actual service before claim reconciliation")
        self._bind_claim(connection, current, command, edge.claim, payload_bound)
        updated = WorkflowSnapshot(
            case_id=case_id,
            state=edge.target,
            row_version=current.row_version + 1,
            suspended_from=suspended_from,
            draft_version=draft_version,
        )
        cursor = connection.execute(
            """
            UPDATE workflow_cases
            SET state = ?, row_version = ?, suspended_from = ?, draft_version = ?
            WHERE case_id = ? AND row_version = ?
            """,
            (
                updated.state,
                updated.row_version,
                updated.suspended_from,
                updated.draft_version,
                case_id,
                current.row_version,
            ),
        )
        if cursor.rowcount != 1:
            raise WorkflowConflict("case row version changed")
        self._record(
            connection,
            updated,
            current.state,
            command.event,
            command.actor,
            now,
            command.reason_code,
            command.recovery_outcome,
        )
        return updated

    def _bind_draft(
        self,
        connection: Connection,
        current: WorkflowSnapshot,
        command: WorkflowCommand,
        action: DraftAction | None,
        now: str,
    ) -> int | None:
        version, digest = command.draft_version, command.payload_sha256
        case_id = current.case_id
        if command.draft_payload is not None and action != "prepare":
            raise IllegalTransition("a payload can only be bound on draft preparation")
        if command.submission_key is not None and action != "check_approval":
            raise IllegalTransition("a receipt key belongs to a submission event")
        if action in (None, "discard"):
            if digest is not None or version is not None:
                raise IllegalTransition("unexpected draft binding for this event")
            return current.draft_version if action is None else None
        if digest is None:
            raise IllegalTransition("a draft payload hash is required")
        if action == "prepare":
            if version is not None:
                raise IllegalTransition("new draft versions are assigned by the server")
            numbered = self._next_draft(connection, case_id)
            payload = command.draft_payload
            if payload and (
                payload.version != numbered
                or payload.basis.case_id != case_id
                or payload_sha256(payload) != digest
            ):
                raise WorkflowConflict("draft payload differs from the assigned case or version")
            connection.execute(
                """
                INSERT INTO workflow_drafts
                (case_id, version, payload_sha256, prepared_by, created_at, payload_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    case_id,
                    numbered,
                    digest,
                    command.actor.actor_id,
                    now,
                    canonical_json(payload) if payload else None,
                ),
            )
            return numbered

        if current.draft_version is None or version != current.draft_version:
            raise WorkflowConflict("active draft version changed")
        draft = connection.execute(
            "SELECT * FROM workflow_drafts WHERE case_id = ? AND version = ?",
            (case_id, version),
        ).fetchone()
        if draft is None or draft["payload_sha256"] != digest:
            raise WorkflowConflict("active draft payload hash changed")
        if action == "approve":
            if self.separate_approver and draft["prepared_by"] == command.actor.actor_id:
                raise IllegalTransition("the draft requires a distinct approver")
            connection.execute(
                "INSERT INTO workflow_approvals VALUES (?, ?, ?, ?, ?)",
                (case_id, version, digest, command.actor.actor_id, now),
            )
        else:
            approval = connection.execute(
                """
                SELECT 1 FROM workflow_approvals
                WHERE case_id = ? AND draft_version = ? AND payload_sha256 = ?
                """,
                (case_id, version, digest),
            ).fetchone()
            if approval is None:
                raise IllegalTransition("the active draft lacks a matching approval")
            if draft["payload_json"] is not None and command.submission_key is None:
                raise IllegalTransition("the submission requires a durable receipt key")
            if command.submission_key is not None:
                self._bind_submission(connection, case_id, version, command.submission_key)
        return version

    @staticmethod
    def _has_bound_payload(connection: Connection, case_id: str, version: int) -> bool:
        return (
            connection.execute(
                """
            SELECT 1 FROM workflow_drafts
            WHERE case_id = ? AND version = ? AND payload_json IS NOT NULL
            """,
                (case_id, version),
            ).fetchone()
            is not None
        )

    @staticmethod
    def _bind_submission(connection: Connection, case_id: str, version: int, key: str) -> None:
        row = connection.execute(
            """
            SELECT case_id, draft_version, idempotency_key FROM workflow_submission_bindings
            WHERE idempotency_key = ? OR (case_id = ? AND draft_version = ?)
            """,
            (key, case_id, version),
        ).fetchall()
        if row:
            if len(row) != 1 or tuple(row[0]) != (case_id, version, key):
                raise WorkflowConflict("submission is bound to another receipt key")
            return
        connection.execute(
            "INSERT INTO workflow_submission_bindings VALUES (?, ?, ?)",
            (case_id, version, key),
        )

    @staticmethod
    def _bind_claim(
        connection: Connection,
        snapshot: WorkflowSnapshot,
        command: WorkflowCommand,
        action: Literal["bind", "verify"] | None,
        payload_bound: bool,
    ) -> None:
        claim = command.claim_draft
        if action is None:
            if claim is not None:
                raise IllegalTransition("claim details are unavailable for this transition")
            return
        if claim is None:
            if payload_bound:
                raise IllegalTransition("the transition requires a reconciled claim payload")
            return
        if claim.case_id != snapshot.case_id:
            raise IllegalTransition("claim belongs to a different episode")
        digest = payload_sha256(claim)
        if action == "bind":
            connection.execute(
                """
                INSERT INTO workflow_claim_bindings VALUES (?, ?, ?)
                ON CONFLICT (case_id) DO UPDATE SET
                    claim_sha256 = excluded.claim_sha256,
                    claim_json = excluded.claim_json
                """,
                (claim.case_id, digest, canonical_json(claim)),
            )
            return
        row = connection.execute(
            "SELECT claim_sha256 FROM workflow_claim_bindings WHERE case_id = ?", (claim.case_id,)
        ).fetchone()
        if row is None or row[0] != digest:
            raise WorkflowConflict("claim differs from the reconciled version")

    def _record(
        self,
        connection: Connection,
        snapshot: WorkflowSnapshot,
        previous: str | None,
        event: str,
        actor: Actor,
        occurred_at: str,
        reason: str | None,
        recovery_outcome: str | None,
    ) -> None:
        connection.execute(
            "INSERT INTO workflow_events VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                snapshot.case_id,
                snapshot.row_version,
                event,
                previous,
                snapshot.state,
                actor.actor_id,
                actor.role,
                occurred_at,
                reason,
                recovery_outcome,
                snapshot.draft_version,
            ),
        )

        if self.event_sink is not None:
            self.event_sink(connection, snapshot, event, actor)
