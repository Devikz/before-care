import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier

import pytest
from pydantic import ValidationError

from before_care.lifecycle import (
    TABLE_PATH,
    Actor,
    IllegalTransition,
    WorkflowCommand,
    WorkflowConflict,
    WorkflowSnapshot,
    WorkflowTable,
)
from before_care.storage.workflow import WorkflowStore

CASE = "BC-SYN-001"
PREPARER = Actor(actor_id="SPECIALIST-A", role="specialist")
APPROVER = Actor(actor_id="SPECIALIST-B", role="specialist")
SERVICE = Actor(actor_id="MOCK-PAYER", role="system")
FINANCE = Actor(actor_id="FINANCE-A", role="finance")
DIGEST = "a" * 64


@pytest.fixture
def workflow(tmp_path: Path) -> WorkflowStore:
    store = WorkflowStore(tmp_path / "workflow.sqlite")
    store.create(CASE, PREPARER)
    return store


def move(
    workflow: WorkflowStore, event: str, *, actor: Actor = PREPARER, **values: object
) -> WorkflowSnapshot:
    command = WorkflowCommand.model_validate({
        "event": event, "actor": actor,
        "expected_row_version": workflow.get(CASE).row_version,
        **values,
    })
    return workflow.advance(CASE, command)


def stage_draft(workflow: WorkflowStore, digest: str = DIGEST) -> WorkflowSnapshot:
    for event in ("resolve", "review_evidence"):
        move(workflow, event)
    return move(workflow, "prepare_draft", payload_sha256=digest)


def submit(workflow: WorkflowStore) -> None:
    case = stage_draft(workflow)
    binding = {"draft_version": case.draft_version, "payload_sha256": DIGEST}
    move(workflow, "approve", actor=APPROVER, **binding)
    move(workflow, "start_submission", **binding)


def test_initial_event_and_duplicate_creation(workflow: WorkflowStore) -> None:
    assert workflow.get(CASE).state == "DRAFTING"
    with pytest.raises(WorkflowConflict):
        workflow.create(CASE, PREPARER)
    with closing(sqlite3.connect(workflow.database)) as connection:
        assert connection.execute("SELECT event FROM workflow_events").fetchall() == [
            ("case_created",)
        ]


@pytest.mark.parametrize("event", ["approve", "start_submission", "payer_approve", "submit_claim"])
def test_rejects_skipped_states_without_mutation(workflow: WorkflowStore, event: str) -> None:
    with pytest.raises(IllegalTransition):
        move(workflow, event)
    assert workflow.get(CASE).row_version == 1


def test_approver_separation_and_exact_hash_version(workflow: WorkflowStore) -> None:
    ready = stage_draft(workflow)
    with pytest.raises(IllegalTransition, match="distinct approver"):
        move(workflow, "approve", draft_version=1, payload_sha256=DIGEST)
    moved_role = Actor(actor_id=PREPARER.actor_id, role="reviewer")
    with pytest.raises(IllegalTransition, match="distinct approver"):
        move(workflow, "approve", actor=moved_role, draft_version=1, payload_sha256=DIGEST)
    with pytest.raises(WorkflowConflict, match="payload hash"):
        move(workflow, "approve", actor=APPROVER, draft_version=1, payload_sha256="b" * 64)
    with pytest.raises(WorkflowConflict, match="version"):
        move(workflow, "approve", actor=APPROVER, draft_version=2, payload_sha256=DIGEST)
    assert workflow.get(CASE) == ready
    move(workflow, "approve", actor=APPROVER, draft_version=1, payload_sha256=DIGEST)
    with pytest.raises(IllegalTransition, match="payload hash is required"):
        move(workflow, "start_submission")
    assert move(workflow, "start_submission", draft_version=1, payload_sha256=DIGEST).state == (
        "SUBMITTING"
    )


def test_revision_invalidates_approval_and_preserves_history(workflow: WorkflowStore) -> None:
    stage_draft(workflow)
    move(workflow, "approve", actor=APPROVER, draft_version=1, payload_sha256=DIGEST)
    assert move(workflow, "revise").draft_version is None
    changed = stage_draft(workflow, "b" * 64)
    assert changed.draft_version == 2
    with pytest.raises(IllegalTransition):
        move(workflow, "start_submission", draft_version=2, payload_sha256="b" * 64)
    with pytest.raises(WorkflowConflict):
        move(workflow, "approve", actor=APPROVER, draft_version=1, payload_sha256=DIGEST)
    with closing(sqlite3.connect(workflow.database)) as connection:
        drafts = connection.execute("SELECT version FROM workflow_drafts ORDER BY version")
        assert drafts.fetchall() == [(1,), (2,)]
        assert connection.execute("SELECT draft_version FROM workflow_approvals").fetchall() == [
            (1,)
        ]


def test_completed_flow_preserves_terminal_state(workflow: WorkflowStore) -> None:
    submit(workflow)
    commands = (
        ("record_submission", SERVICE), ("payer_approve", SERVICE), ("schedule", PREPARER),
        ("record_service", PREPARER), ("reconcile_claim", PREPARER), ("submit_claim", PREPARER),
        ("adjudicate_claim", SERVICE), ("close", PREPARER),
    )
    for event, actor in commands:
        move(workflow, event, actor=actor)
    assert workflow.get(CASE).state == "CLOSED"
    with pytest.raises(IllegalTransition, match="terminal"):
        move(workflow, "fail_safe", reason_code="incident")


def test_pend_reopens_with_new_version_and_duplicate_is_blocked(workflow: WorkflowStore) -> None:
    submit(workflow)
    with pytest.raises(IllegalTransition):
        move(workflow, "record_submission", actor=FINANCE)
    move(workflow, "record_submission", actor=SERVICE)
    with pytest.raises(IllegalTransition):
        move(workflow, "record_submission", actor=SERVICE)
    move(workflow, "payer_pend", actor=SERVICE)
    revised = move(workflow, "revise_pended")
    assert revised.state == "DRAFTING"
    assert revised.draft_version is None
    assert stage_draft(workflow, "c" * 64).draft_version == 2


@pytest.mark.parametrize("outcome,target", [
    ("confirmed_submitted", "SUBMITTED"),
    ("confirmed_unsubmitted", "HUMAN_APPROVED"),
])
def test_in_flight_recovery_requires_explicit_reconciliation(
    workflow: WorkflowStore, outcome: str, target: str
) -> None:
    submit(workflow)
    failed = move(workflow, "fail_safe", actor=SERVICE, reason_code="receipt_unknown")
    assert failed.state == "FAILED_SAFE"
    assert failed.suspended_from == "SUBMITTING"
    resumed_store = WorkflowStore(workflow.database)
    with pytest.raises(IllegalTransition, match="receipt outcome"):
        move(resumed_store, "reconcile_failure", reason_code="receipt_checked")
    with pytest.raises(IllegalTransition):
        move(resumed_store, "resume_review", reason_code="receipt_checked")
    recovered = move(
        resumed_store, "reconcile_failure", reason_code="receipt_checked", recovery_outcome=outcome
    )
    assert recovered.state == target
    assert recovered.suspended_from is None


def test_manual_review_resumes_only_recorded_state_and_role(workflow: WorkflowStore) -> None:
    move(workflow, "resolve")
    with pytest.raises(IllegalTransition, match="requires a reason"):
        move(workflow, "manual_review")
    waiting = move(workflow, "manual_review", reason_code="coverage_unknown")
    assert waiting.suspended_from == "REQUIREMENTS_RESOLVED"
    with pytest.raises(IllegalTransition, match="authorized"):
        move(workflow, "resume_review", actor=FINANCE, reason_code="coverage_resolved")
    assert move(workflow, "resume_review", reason_code="coverage_resolved").state == (
        "REQUIREMENTS_RESOLVED"
    )


def test_two_writers_on_same_version_produce_one_event(workflow: WorkflowStore) -> None:
    barrier = Barrier(2)
    row = workflow.get(CASE).row_version

    def attempt() -> str:
        barrier.wait(timeout=5)
        try:
            workflow.advance(
                CASE, WorkflowCommand(event="resolve", expected_row_version=row, actor=PREPARER)
            )
        except WorkflowConflict:
            return "conflict"
        return "success"

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = [workers.submit(attempt) for _ in range(2)]
        assert {future.result() for future in results} == {"success", "conflict"}
    assert workflow.get(CASE).row_version == row + 1
    with closing(sqlite3.connect(workflow.database)) as connection:
        assert connection.execute("SELECT count(*) FROM workflow_events").fetchone() == (2,)


def test_event_write_failure_rolls_back_state_and_new_draft(workflow: WorkflowStore) -> None:
    move(workflow, "resolve")
    before = move(workflow, "review_evidence")
    with closing(sqlite3.connect(workflow.database)) as connection:
        connection.executescript("""
            CREATE TRIGGER reject_test_event BEFORE INSERT ON workflow_events
            WHEN NEW.event = 'prepare_draft'
            BEGIN SELECT RAISE(ABORT, 'test event write failure'); END;
        """)
    with pytest.raises(sqlite3.IntegrityError, match="test event write failure"):
        move(workflow, "prepare_draft", payload_sha256=DIGEST)
    assert workflow.get(CASE) == before
    with closing(sqlite3.connect(workflow.database)) as connection:
        assert connection.execute("SELECT count(*) FROM workflow_drafts").fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM workflow_events").fetchone() == (3,)


def test_lifecycle_rows_are_immutable(workflow: WorkflowStore) -> None:
    stage_draft(workflow)
    move(workflow, "approve", actor=APPROVER, draft_version=1, payload_sha256=DIGEST)
    with closing(sqlite3.connect(workflow.database)) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append only"):
            connection.execute("DELETE FROM workflow_events")
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            connection.execute("UPDATE workflow_drafts SET prepared_by = 'TEST'")
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            connection.execute("DELETE FROM workflow_approvals")


def test_invalid_transition_table_target_is_rejected() -> None:
    raw = json.loads(TABLE_PATH.read_text())
    raw["states"]["DRAFTING"]["resolve"]["target"] = "UNKNOWN"
    with pytest.raises(ValidationError, match="unknown target"):
        WorkflowTable.model_validate(raw)


def test_denial_reconsideration_is_distinct_from_resubmission(workflow: WorkflowStore) -> None:
    submit(workflow)
    move(workflow, "record_submission", actor=SERVICE)
    denied = move(workflow, "payer_deny", actor=SERVICE)
    assert denied.state == "DENIED"
    reconsidering = move(workflow, "request_reconsideration")
    assert reconsidering.draft_version == denied.draft_version
    with pytest.raises(IllegalTransition):
        move(workflow, "revise_denied")
    assert move(workflow, "reconsideration_deny", actor=SERVICE).state == "DENIED_FINAL"


def test_approver_separation_can_be_configured(workflow: WorkflowStore) -> None:
    configured = WorkflowStore(workflow.database, separate_approver=False)
    ready = stage_draft(configured)
    assert move(
        configured, "approve", draft_version=ready.draft_version, payload_sha256=DIGEST
    ).state == "HUMAN_APPROVED"
