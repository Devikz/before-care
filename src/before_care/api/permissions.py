"""Enterprise permissions shared by route and transaction boundaries."""

import sqlite3
from collections.abc import Mapping
from typing import Literal

from fastapi import HTTPException

from before_care.lifecycle import Actor, Role

type UserRole = Literal[
    "specialist", "clinician", "reviewer", "finance", "management", "administrator"
]
type Capability = Literal[
    "case_read", "source_read", "case_prepare", "confirm_evidence", "approve_draft",
    "manual_review", "case_finance", "case_export", "patient_timeline", "billing",
    "aggregates", "administer",
]

PERMISSIONS: Mapping[UserRole, frozenset[Capability]] = {
    "specialist": frozenset({
        "case_read", "source_read", "case_prepare", "manual_review", "case_finance",
        "case_export", "patient_timeline", "aggregates",
    }),
    "clinician": frozenset({
        "case_read", "source_read", "confirm_evidence", "manual_review", "patient_timeline",
        "aggregates",
    }),
    "reviewer": frozenset({"case_read", "approve_draft", "aggregates"}),
    "finance": frozenset({"billing", "case_finance", "aggregates"}),
    "management": frozenset({"aggregates"}),
    "administrator": frozenset({"administer", "aggregates"}),
}

CASE_ROLES = frozenset({"specialist", "clinician", "reviewer", "finance"})

WORKFLOW_PERMISSIONS: Mapping[str, Capability] = {
    "case_created": "case_prepare", "resolve": "case_prepare", "revise": "case_prepare",
    "review_evidence": "confirm_evidence", "prepare_draft": "case_prepare",
    "approve": "approve_draft", "return_draft": "approve_draft",
    "start_submission": "case_prepare", "schedule": "case_prepare",
    "record_service": "case_prepare",
    "revise_pended": "case_prepare", "revise_denied": "case_prepare",
    "request_reconsideration": "case_prepare", "manual_review": "manual_review",
    "resume_review": "manual_review", "reconcile_claim": "billing", "submit_claim": "billing",
}


def allows(role: Role, capability: Capability) -> bool:
    return role != "system" and capability in PERMISSIONS.get(role, ())


def permit(actor: Actor, capability: Capability) -> None:
    if not allows(actor.role, capability):
        raise HTTPException(403, "This role has no access to that operation")


def require_current(db: sqlite3.Connection, actor: Actor, case_id: str | None = None) -> None:
    account = db.execute(
        "SELECT 1 FROM local_user WHERE actor_id = ? AND role = ? AND active = 1",
        (actor.actor_id, actor.role),
    ).fetchone()
    if account is None:
        raise HTTPException(403, "The account permission changed")
    if case_id is not None and db.execute(
        "SELECT 1 FROM local_case_assignment WHERE case_id = ? AND actor_id = ?",
        (case_id, actor.actor_id),
    ).fetchone() is None:
        raise HTTPException(404, "Case unavailable")
