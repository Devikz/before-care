"""Serve source-labeled public statistics and scoped local metadata."""

import json
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException

from before_care.analytics.atlas import DATASETS, PublicAggregate, load_public_aggregate
from before_care.api.audit import AuditEvent
from before_care.api.cases import QueueRow
from before_care.api.permissions import permit
from before_care.api.sessions import Session
from before_care.api.workbench import Workbench
from before_care.contracts import Contract, Identifier
from before_care.policy_contracts import PolicyBundle

ROOT = Path(__file__).resolve().parents[3]


class OperationTotals(Contract):
    synthetic: bool
    case_count: int
    adjudicated_cases: int
    states: dict[str, int]


class PolicyInfo(Contract):
    bundle_id: Identifier
    version: str
    effective_from: date
    effective_to_exclusive: date | None
    active: bool


def _info(bundle: PolicyBundle, active: bool = True) -> PolicyInfo:
    return PolicyInfo(
        bundle_id=f"{bundle.family_id}-{bundle.version}",
        version=bundle.version,
        effective_from=bundle.effective_from,
        effective_to_exclusive=bundle.effective_to_exclusive,
        active=active,
    )


def add_overview_routes(
    app: FastAPI,
    prefix: str,
    work: Workbench,
    session_dep: Callable[..., Session],
    write_dep: Callable[..., Session],
) -> None:
    @app.get(prefix + "/patients")
    def patients(active: Annotated[Session, Depends(session_dep)]) -> tuple[str, ...]:
        permit(active.actor, "patient_timeline")
        return tuple(sorted({row.patient_id for row in work.cases.queue(active.actor, limit=50)}))

    @app.get(prefix + "/patients/{patient_id}/timeline")
    def timeline(
        patient_id: Identifier, active: Annotated[Session, Depends(session_dep)]
    ) -> tuple[QueueRow, ...]:
        permit(active.actor, "patient_timeline")
        rows = tuple(
            row for row in work.cases.queue(active.actor, limit=50) if row.patient_id == patient_id
        )
        if not rows:
            raise HTTPException(404, "Patient timeline unavailable")
        return rows

    @app.get(prefix + "/cases/{case_id}/events")
    def events(
        case_id: Identifier, active: Annotated[Session, Depends(session_dep)]
    ) -> tuple[AuditEvent, ...]:
        work.cases.require(active.actor, case_id, "case_read")
        with work.cases.connect() as db:
            rows = db.execute(
                "SELECT metadata FROM local_audit WHERE json_extract(metadata, '$.object_id') = ? "
                "ORDER BY sequence DESC LIMIT 100",
                (case_id,),
            ).fetchall()
        return tuple(AuditEvent.model_validate_json(row["metadata"]) for row in rows)

    @app.get(prefix + "/policies")
    def policies(active: Annotated[Session, Depends(session_dep)]) -> tuple[PolicyInfo, ...]:
        if active.actor.role == "administrator":
            return tuple(_info(bundle, enabled) for bundle, enabled in work.policies.registered())
        return tuple(_info(bundle) for bundle in work.policies.active())

    @app.post(prefix + "/admin/policy-bundles/{bundle_id}/activate")
    def activate(
        bundle_id: Identifier, active: Annotated[Session, Depends(write_dep)]
    ) -> PolicyInfo:
        permit(active.actor, "administer")
        return _info(work.policies.activate(bundle_id, active.actor))

    @app.post(prefix + "/admin/policy-bundles/{bundle_id}/deactivate")
    def deactivate(
        bundle_id: Identifier, active: Annotated[Session, Depends(write_dep)]
    ) -> PolicyInfo:
        permit(active.actor, "administer")
        return _info(work.policies.deactivate(bundle_id, active.actor), False)

    @app.get(prefix + "/analytics/public")
    def public(active: Annotated[Session, Depends(session_dep)]) -> tuple[PublicAggregate, ...]:
        permit(active.actor, "aggregates")
        return tuple(load_public_aggregate(path) for path in DATASETS.values())

    @app.get(prefix + "/analytics/simulation")
    def simulation(active: Annotated[Session, Depends(session_dep)]) -> OperationTotals:
        permit(active.actor, "aggregates")
        with work.cases.connect() as db:
            states = {row["state"]: row["n"] for row in db.execute(
                "SELECT state, count(*) n FROM workflow_cases GROUP BY state ORDER BY state"
            )}
        return OperationTotals(
            synthetic=True, case_count=sum(states.values()),
            adjudicated_cases=states.get("ADJUDICATED", 0) + states.get("CLOSED", 0),
            states=states,
        )

    @app.get(prefix + "/evaluation")
    def evaluation(active: Annotated[Session, Depends(session_dep)]) -> dict[str, object]:
        permit(active.actor, "aggregates")
        summary: dict[str, object] = json.loads(
            (ROOT / "evaluation/extraction-summary.json").read_bytes()
        )
        return summary

    @app.get(prefix + "/audit")
    def audit(active: Annotated[Session, Depends(session_dep)]) -> dict[str, object]:
        if active.actor.role != "administrator":
            permit(active.actor, "case_read")
        with work.cases.connect() as db:
            if active.actor.role == "administrator":
                entries = db.execute(
                    "SELECT metadata FROM local_audit WHERE "
                    "json_type(metadata, '$.object_id') = 'null' "
                    "OR json_extract(metadata, '$.kind') IN ('policy_activation','case_assignment',"
                    "'account_created','account_role_changed','account_status_changed',"
                    "'account_provisioned','workspace_settings') "
                    "ORDER BY sequence DESC LIMIT 100"
                ).fetchall()
            else:
                entries = db.execute(
                    "SELECT metadata FROM local_audit JOIN local_case_assignment "
                    "ON case_id=json_extract(metadata,'$.object_id') WHERE actor_id=? "
                    "AND (? != 'reviewer' OR EXISTS (SELECT 1 FROM workflow_drafts d "
                    "WHERE d.case_id=local_case_assignment.case_id)) "
                    "ORDER BY sequence DESC LIMIT 100",
                    (active.actor.actor_id, active.actor.role),
                ).fetchall()
        return {"events": [AuditEvent.model_validate_json(entry["metadata"]) for entry in entries]}
